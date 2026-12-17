# -*- coding: utf-8 -*-
"""关系阶段：云端每 N 轮判断一次。

老行为（没有 memory/stages.json）：
    · 每 40 轮把最近一段发给云端，只回一个 1~4 的标签；只升不降，到 4 封顶
    · 本地关键词只认「结婚/同居」这类明确的 4；云端失败时兜底
新行为（用户用结构化编辑器保存了 memory/stages.json）：
    · 阶段数、状态名、判定事件、大致描述都来自用户；分类只回一个 1..N 的数字
    · 允许前进也允许后退（分手 / 离婚），不再使用写死的 1~4
    · 不使用本地「结婚=4」；判定事件交给模型按语境判断，避免提到词就乱跳
频率可用 WA2_STAGE_EVERY 环境变量改（默认 40 轮）。状态存在 cache/persona_stage.json。
"""
import json
import os
import re
import threading

import memory
import struct_cfg

STATE_FILE = os.path.join(memory.CACHE_DIR, "persona_stage.json")
EVERY = max(5, int(os.environ.get("WA2_STAGE_EVERY", "40") or 40))
SCAN_CHARS = 6000          # 发给云端的对话上限（从后往前截）
TAIL_ROUNDS = 40           # 每次最多带最近 40 轮

RUBRIC = """你只判断对话里两人关系的进展，只输出一个数字：
1 = 关系初期（双方还在试探，没有明确表示）
2 = 关系升温（有来有往，开始明显亲近）
3 = 关系确认（已经明确表明心意 / 确认关系）
4 = 婚后或同居
只输出 1、2、3、4 中的一个，不要解释，不要标点。"""

MARKERS_4 = ("结婚", "婚礼", "婚后", "同居", "老婆", "老公", "住在一起",
             "搬到", "戒指", "领证", "蜜月")

_LOG = None
_LLM = None
_BUSY = threading.Lock()
_LAST = {"thread": None}


def set_logger(fn):
    global _LOG
    _LOG = fn


def set_llm(fn):
    """注入一个 (system, user) -> 文本 的云端调用；main 启动时设置"""
    global _LLM
    _LLM = fn


def _log(msg):
    if _LOG:
        try:
            _LOG(msg)
        except Exception:
            pass


def _load():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return {
            "stage": int(d.get("stage") or 1),
            "seen": int(d.get("seen") or 0),
            "rounds": int(d.get("rounds") or 0),
            "last_round": int(d.get("last_round") or 0),
        }
    except Exception:
        return {"stage": 1, "seen": 0, "rounds": 0, "last_round": 0}


def _save(st):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f)
    except Exception:
        pass


def _rounds(messages):
    return sum(1 for m in (messages or []) if m.get("role") == "assistant")


def _transcript(messages):
    """最近 TAIL_ROUNDS 轮的文本，从后往前截到 SCAN_CHARS"""
    lines = []
    for m in (messages or [])[-(TAIL_ROUNDS * 2):]:
        role = "对方" if m.get("role") == "user" else "她"
        lines.append("%s：%s" % (role, (m.get("content") or "").strip()))
    text = "\n".join(lines)
    return text[-SCAN_CHARS:]


def detect_local(messages):
    """只认明确的 4（结婚/同居），其它阶段交给云端（仅老行为使用）"""
    text = "\n".join((m.get("content") or "") for m in (messages or [])[-80:])
    return 4 if any(k in text for k in MARKERS_4) else 0


def _parse_tag(text, maxn=4):
    m = re.search(r"\d+", text or "")
    if not m:
        return 0
    n = int(m.group(0))
    return n if 1 <= n <= maxn else 0


def _custom_stages():
    """用户保存过结构化状态（memory/stages.json）就返回定义列表，否则 None。"""
    try:
        st = struct_cfg.load_stages()
        return st if st else None
    except Exception:
        return None


def _rubric(stages):
    """按用户定义的状态生成分类提示词（只回一个数字）。"""
    lines = ["你只判断对话里两人关系现在处于哪个状态，只输出一个数字："]
    for i, s in enumerate(stages, 1):
        name = (s.get("name") or "").strip() or "未命名"
        ev = (s.get("event") or "").strip()
        desc = (s.get("desc") or "").strip().replace("\n", " ")
        line = "%d = %s" % (i, name)
        if ev:
            line += "（判定事件：%s）" % ev
        if desc:
            line += "：" + (desc[:100] + ("…" if len(desc) > 100 else ""))
        lines.append(line)
    lines.append("只输出 1、2、……、%d 中的一个，不要解释，不要标点。" % len(stages))
    lines.append("关系可能前进也可能后退（例如分手、离婚）；按最近对话里实际发生的事判断，"
                 "不要只因为提到某个词就切换。")
    return "\n".join(lines)


def _save_progress(st, messages):
    st.update(seen=len(messages), rounds=_rounds(messages),
              last_round=_rounds(messages))
    _save(st)


def _classify_custom(stages, messages):
    """用户自定义状态：任意方向（可前进可后退）。返回新状态编号。"""
    n = len(stages)
    st = _load()
    st["stage"] = max(1, min(int(st.get("stage") or 1), n))
    if not _LLM:
        _save_progress(st, messages)
        return st["stage"]
    try:
        out = _LLM(_rubric(stages), _transcript(messages))
        tag = _parse_tag(out, n)
    except Exception as e:
        _log("人设阶段：云端判断失败（保留 %d）: %s" % (st["stage"], e))
        _save_progress(st, messages)
        return st["stage"]
    if not tag:
        _save_progress(st, messages)
        return st["stage"]
    old = st["stage"]
    st.update(stage=tag, rounds=_rounds(messages), seen=len(messages),
              last_round=_rounds(messages))
    _save(st)
    if tag != old:
        _log("人设阶段：→ %d（%s）" % (tag, stages[tag - 1].get("name") or ""))
    return tag


def classify_now(messages):
    """同步跑一次分类（自测 / 后台线程用）"""
    custom = _custom_stages()
    if custom:
        return _classify_custom(custom, messages)
    st = _load()
    if st["stage"] >= 4:
        return 4
    local = detect_local(messages)
    if local >= 4:
        st.update(stage=4, rounds=_rounds(messages), seen=len(messages))
        _save(st)
        return 4
    if not _LLM:
        _save_progress(st, messages)
        return st["stage"]
    try:
        out = _LLM(RUBRIC, _transcript(messages))
        tag = _parse_tag(out)
    except Exception as e:
        _log("人设阶段：云端判断失败（保留 %d）: %s" % (st["stage"], e))
        _save_progress(st, messages)
        return st["stage"]
    if not tag:
        _save_progress(st, messages)
        return st["stage"]
    old = st["stage"]
    new = max(old, tag)
    st.update(stage=new, rounds=_rounds(messages), seen=len(messages),
              last_round=_rounds(messages))
    _save(st)
    if new != old:
        _log("人设阶段：→ %d" % new)
    return new


def _classify_async(messages):
    if not _BUSY.acquire(blocking=False):
        return
    try:
        classify_now(messages)
    finally:
        _BUSY.release()


def current(messages):
    """当前状态编号。老行为返回 1~4；有 stages.json 时返回 1..N。"""
    messages = messages or []
    custom = _custom_stages()
    if custom:
        n = len(custom)
        st = _load()
        st["stage"] = max(1, min(int(st.get("stage") or 1), n))
        rounds = _rounds(messages)
        if len(messages) < st["seen"]:          # 历史变短：新游戏 / 换档
            st = {"stage": 1, "seen": 0, "rounds": rounds, "last_round": 0}
            _save(st)
        due = rounds - st["last_round"] >= EVERY
        if due and not _BUSY.locked():
            t = threading.Thread(target=_classify_async, args=(list(messages),), daemon=True)
            _LAST["thread"] = t
            t.start()
        return int(st["stage"])
    st = _load()
    n = len(messages)
    rounds = _rounds(messages)
    if n < st["seen"]:                 # 历史变短：新游戏 / 换档
        st = {"stage": 1, "seen": 0, "rounds": rounds, "last_round": 0}
        _save(st)
    if st["stage"] >= 4:
        return 4
    # 明确的 4：不用等云端
    if detect_local(messages) >= 4:
        st.update(stage=4, seen=n, rounds=rounds)
        _save(st)
        return 4
    # 够轮数就后台判；第一次也按 40 轮来（读档时如果已经够 40 轮会立刻判）
    due = rounds - st["last_round"] >= EVERY
    if due and not _BUSY.locked():
        t = threading.Thread(target=_classify_async, args=(list(messages),), daemon=True)
        _LAST["thread"] = t
        t.start()
    return st["stage"]


def debug_state():
    """只读快照（调试面板 / 自测）：**不触发任何分类**，只读状态文件。"""
    st = _load()
    custom = _custom_stages()
    rounds_now = int(st.get("rounds") or 0)
    last = int(st.get("last_round") or 0)
    try:
        busy = _BUSY.locked()
    except Exception:
        busy = False
    stage = int(st.get("stage") or 1)
    out = {
        "stage": stage,
        "rounds": rounds_now,
        "last_round": last,
        "seen": int(st.get("seen") or 0),
        "every": EVERY,
        "due_in": max(0, EVERY - (rounds_now - last)),
        "busy": busy,
        "has_llm": bool(_LLM),
        "custom": bool(custom),
        "max_stage": len(custom) if custom else 4,
    }
    if custom:
        out["stage"] = max(1, min(stage, len(custom)))
        out["stage_name"] = custom[out["stage"] - 1].get("name") or ""
        out["stage_event"] = custom[out["stage"] - 1].get("event") or ""
    return out


def reset():
    """读档 / 新游戏：清掉状态，下一次按新历史重新判"""
    try:
        os.remove(STATE_FILE)
    except OSError:
        pass
