# -*- coding: utf-8 -*-
"""导入的剧本 → 「固定式隐藏存档」（P0）

用途：把本机解包出来的 SC 剧本（`gh/scripts/*_or.txt` + `*_mix.txt`）转成**我们的存档格式**，
存成 `<数据根>/story/<id>.json` —— 不进 `sessions/`、不出现在存档列表；前端点「电子小说 /
Voice Drama」条目时调 `/api/story/load?id=` 把 messages 交给剧情重演引擎从头放（只读回放，
不写 history、不自动存档）。

剧本从哪来：本机解包目录（`WA2_STORY_SRC` 可指过去，默认 `<repo>/other/dev/game_pak/gh/scripts`）。
**正文只在本机转换，不进仓库**（解包素材本来就在 其它本地目录）。

剧本 token 流（逗号分隔）：
    · 指令：`B990000.tga` / `sepia.AMP` / `bak` / `mv01` … → P0 忽略（演出还原是后一阶段）
    · 人名：后面紧跟「…」台词的短 token → 下一句的说话人
    · 文本：`\\k\\n` 分隔多段；段以「」开头 = 台词，否则旁白
中译来自 `_mix.txt` 的 `原文：/译文：` 成对行，按顺序和原文对齐。

对外：
    build(sid)           解析一个剧本 → 写 story/<sid>.json，返回摘要
    load_story(sid)      读 → {"ok", "id", "meta", "messages"}
    list_stories()       已导入的剧本列表
    SRC_DIR / STORY_DIR  两个目录
"""
import io
import json
import os
import re
import sys

import datadir

SRC_DIR = os.environ.get("WA2_STORY_SRC") or os.path.join(
    os.path.dirname(os.path.dirname(datadir.program_dir())),
    "other", "dev", "game_pak", "gh", "scripts")

STORY_DIR = datadir.sub("story")

# 名字 → 我们程序里的角色 id（有语音模型/立绘的角色都要登记，否则重演里没语音）
# 2026-12-08：以前只有和纱/雪菜，小春的故事（7100）导入得早、小春台词全被当成
# 「没有语音模型的名字」→ ja 留空 → 电子小说里小春一直没声音。
CID_MAP = {"かずさ": "和纱", "和纱": "和纱", "雪菜": "雪菜",
           "小春": "小春", "こはる": "小春",
           "千晶": "千晶", "ちあき": "千晶",
           "麻理": "麻理", "麻里": "麻理", "まり": "麻理"}
# 玩家（春希）的台词按玩家行显示（名字牌「你」），和剧情重演一致
PLAYER_NAMES = ("春希",)

_CMD_RE = re.compile(
    r"^([A-Za-z0-9_]+\.(tga|bmp|amp|AMP|ani|psh)|bak|sepia\.AMP|mv\d+|BGM[_\w]*|SE[_\w]*)$")
_RUBY_RE = re.compile(r"<R([^|>]+)\|[^>]*>")
_TAG_RE = re.compile(r"<[^>]{1,24}>")


def _clean(text):
    """清掉剧本标记：注音取汉字、逐字标签去掉、`\\k` 去掉、`\\n` 变真换行。"""
    s = str(text or "")
    s = _RUBY_RE.sub(r"\1", s)
    s = _TAG_RE.sub("", s)
    s = s.replace("\\k", "").replace("\\n", "\n").replace("\\t", " ")
    s = s.replace("\\", "")
    s = re.sub(r"[ \t\u3000]+\n", "\n", s)
    return s.strip()


def _is_cmd(tok):
    return bool(_CMD_RE.match(tok.strip()))


def _flat(text):
    """显示用：去掉硬换行 —— 我们的对话框按像素自己折行、分页和翻页光标都按
    「每行 20 字」算；剧本里的 `\\n` 是原作 3 行小框的换行，直接带进来会让
    一页变成 4 行以上（文字溢出对话框）、光标位置也算错（2026-12-02 用户实测）。"""
    return re.sub(r"[\s\r\n]*\n[\s\r\n]*", "", str(text or "")).strip()


def _read_or(sid):
    p = os.path.join(SRC_DIR, sid + "_or.txt")
    if not os.path.isfile(p):
        return None
    return io.open(p, "rb").read().decode("cp932", "replace")


def _read_mix(sid):
    """`_mix.txt` → [(原文, 译文)]；没有译文文件就返回 []。"""
    p = os.path.join(SRC_DIR, sid + "_mix.txt")
    if not os.path.isfile(p):
        return []
    lines = io.open(p, encoding="utf-8-sig").read().split("\n")
    out = []
    i = 0
    while i < len(lines):
        a = lines[i].strip()
        if a.startswith("原文：") and i + 1 < len(lines) and lines[i + 1].startswith("译文："):
            out.append((a[3:], lines[i + 1][3:]))
            i += 2
        else:
            i += 1
    return out


def _norm(s):
    s = _clean(s)
    s = s.replace("「", "").replace("」", "").replace("『", "").replace("』", "")
    s = re.sub(r"\s+", "", s)
    return s


def parse_script(sid):
    """→ [{"kind": "line"|"narr", "speaker": str, "ja": str}]（按剧本顺序）"""
    raw = _read_or(sid)
    if raw is None:
        raise FileNotFoundError("剧本不存在：%s" % os.path.join(SRC_DIR, sid + "_or.txt"))
    toks = [t.strip() for t in raw.replace("\x00", "").split(",")]
    items = []
    speaker = ""
    n = len(toks)
    i = 0
    while i < n:
        tok = toks[i]
        if not tok:
            i += 1
            continue
        if _is_cmd(tok):
            i += 1
            continue
        # 人名：下一个有效 token 以「开头
        j = i + 1
        while j < n and not toks[j]:
            j += 1
        if j < n and toks[j].startswith("「") and len(tok) <= 10 and "\n" not in tok:
            speaker = tok
            i = j
            continue
        # 文本：按 \k 分段
        for frag in re.split(r"\\k(?:\\n)?", tok):
            frag = frag.strip()
            if not frag:
                continue
            kind = "line" if frag.startswith(("「", "『")) else "narr"
            items.append({"kind": kind, "speaker": speaker if kind == "line" else "",
                          "ja": _clean(frag)})
            if kind == "narr":
                speaker = ""
        i += 1
    return items


def _apply_translations(items, pairs):
    """按顺序把中译对齐到原文条目上（对不上就留空，用原文兜底）。"""
    zh = {}
    pi = 0
    for idx, it in enumerate(items):
        needle = _norm(it["ja"])
        found = -1
        for k in range(pi, min(pi + 6, len(pairs))):
            if _norm(pairs[k][0]) == needle:
                found = k
                break
        if found >= 0:
            zh[idx] = _clean(pairs[found][1])
            pi = found + 1
    return zh


def _pick_bg(sid):
    """P0 没有逐句演出；给每个剧本配一个固定背景（素材里有的场景 id）。"""
    fixed = {
        "4006": "自己房间（晚上）",
    }
    if sid in fixed:
        return fixed[sid]
    return "自己房间（晚上）"


def _pick_bgm(sid):
    return "calm"


def build(sid):
    """解析 → 生成 story/<sid>.json。返回摘要 dict。"""
    items = parse_script(sid)
    pairs = _read_mix(sid)
    zh = _apply_translations(items, pairs)

    messages = []
    for idx, it in enumerate(items):
        ja = it["ja"]
        trans = zh.get(idx) or ""
        # 显示文本要扁平（我们自己的对话框折行/分页/光标都按「每行 20 字」算，硬换行会算错）
        shown = _flat(trans or ja)
        if it["kind"] == "narr":
            messages.append({"role": "assistant", "narr": True,
                             "content": shown, "zh": shown,
                             "orig": _flat(ja), "emo": "calm"})
            continue
        spk = it["speaker"] or ""
        cid = CID_MAP.get(spk, "")
        display = cid or spk
        line = {"role": "user" if spk in PLAYER_NAMES else "assistant",
                "speaker": display, "cid": cid,
                "content": shown, "zh": shown,
                # ja 只给「有语音模型的名字」：重演引擎看到 ja 才会合成语音
                "ja": ja if cid else "", "orig": _flat(ja), "emo": "calm"}
        messages.append(line)

    doc = {
        "id": sid,
        "source": os.path.basename(SRC_DIR) + "/" + sid,
        "meta": {
            "story_id": sid,
            "bg": _pick_bg(sid),
            "bgm": _pick_bgm(sid),
            "outfit": "",
            "lines": len(messages),
            "voice_lines": sum(1 for m in messages if m.get("ja")),
        },
        "messages": messages,
    }
    os.makedirs(STORY_DIR, exist_ok=True)
    path = os.path.join(STORY_DIR, sid + ".json")
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    return {"id": sid, "path": path, "messages": len(messages),
            "with_zh": len(zh), "voice_lines": doc["meta"]["voice_lines"]}


def load_story(sid):
    sid = "".join(c for c in str(sid or "") if c.isalnum() or c in "-_")[:32]
    if not sid:
        return {"ok": False, "error": "缺少剧本 id"}
    p = os.path.join(STORY_DIR, sid + ".json")
    if not os.path.isfile(p):
        return {"ok": False, "error": "剧本没导入：%s" % sid}
    doc = json.load(io.open(p, encoding="utf-8"))
    return {"ok": True, "id": sid, "meta": doc.get("meta") or {},
            "messages": doc.get("messages") or []}


def list_stories():
    if not os.path.isdir(STORY_DIR):
        return []
    out = []
    for fn in sorted(os.listdir(STORY_DIR)):
        if not fn.endswith(".json"):
            continue
        p = os.path.join(STORY_DIR, fn)
        try:
            doc = json.load(io.open(p, encoding="utf-8"))
        except Exception:
            continue
        out.append({"id": doc.get("id") or fn[:-5],
                    "lines": len(doc.get("messages") or []),
                    "voice_lines": (doc.get("meta") or {}).get("voice_lines", 0)})
    return out
