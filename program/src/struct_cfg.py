# -*- coding: utf-8 -*-
"""角色设定结构化编辑（记忆书状态 + 公共读写；提示词/世界书在 struct_prompt / struct_world）。

用户 2026-12-17 要求：把「靠自己手写文件才能接上的软连接」变成程序里的硬格式，
在设置 → OPTION 3 里用弹窗按固定字段编辑。这里管记忆书状态与公共读写/校验，
界面在 ui/sp-edit.js。

存哪（都在当前角色文件夹里，随角色包走）：
    prompt/base.txt, style.txt, persona_ic/cc/coda.txt   提示词分层
    memory/stages.json                                   当前状态/阶段定义
    memory/standing.json                                 fixed（固定设定），关系摘要仍由 standing.py 写
    worldbook/worldbook.json                             世界书条目

memory/stages.json 格式：
    {"version": 1, "stages": [
        {"name": "还没敞开", "event": "告白", "desc": "……", "style": "……"}
    ]}
· 顺序就是状态顺序（1..N）；程序用它做阶段判定（persona_stage）和当前阶段提示词（persona_ctx）。
· 有 stages.json 时，旧的 prompt/stageN.txt 不再生效（首次打开编辑器时会从 stageN 自动带入）。
"""
import json
import os
import re
import time

import characters

VERSION = 1
MAX_STAGES = 12
MAX_STAGE_NAME = 32
MAX_STAGE_EVENT = 60
MAX_STAGE_DESC = 4000
MAX_STAGE_STYLE = 4000
MAX_FIXED = 20000
DEFAULT_EVENTS = ("相识", "关系升温", "告白", "结婚/同居")
DEFAULT_NAMES = ("初识", "关系升温", "确认关系", "婚后/同居")


# ------------------------------------------------------------------ 基础

def char_dir():
    try:
        return characters.active_dir() or ""
    except Exception:
        return ""


def _path(*parts):
    d = char_dir()
    return os.path.join(d, *parts) if d else ""


def prompt_dir():
    return _path("prompt")


def memory_dir():
    return _path("memory")


def stages_path():
    return _path("memory", "stages.json")


def standing_path():
    return _path("memory", "standing.json")


def worldbook_path():
    return _path("worldbook", "worldbook.json")


def _read_text(path, limit=None):
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            s = f.read().strip()
        return s[:limit] if limit and len(s) > limit else s
    except Exception:
        return ""


def _write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write((text or "").rstrip() + "\n" if text else "")
    os.replace(tmp, path)


def _write_or_remove(path, text):
    if (text or "").strip():
        _write_text(path, text)
    elif os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            raw = f.read()
    except Exception:
        return None
    try:
        return json.loads(raw)
    except Exception:
        # 世界书手工编辑很容易在末尾多一行：先吃第一个完整 JSON 值（persona_ctx 同规则）
        try:
            return json.JSONDecoder().raw_decode(raw.lstrip())[0]
        except Exception:
            return None


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _clean_stage(s):
    if not isinstance(s, dict):
        return {"name": "", "event": "", "desc": "", "style": ""}
    return {
        "name": str(s.get("name") or "").strip(),
        "event": str(s.get("event") or "").strip(),
        "desc": str(s.get("desc") or "").strip(),
        "style": str(s.get("style") or "").strip(),
    }


# ------------------------------------------------------------------ 状态 / 阶段

def load_stages():
    """只读 memory/stages.json（有就返回规范化的列表，没有/坏了返回 None）。

    旧数据（没有 stages.json）不在这里合成，由 legacy_stages() 给编辑器预填；
    这样程序只在用户保存过结构化状态后才切换阶段机制。
    """
    p = stages_path()
    if not p or not os.path.isfile(p):
        return None
    d = _read_json(p)
    if not isinstance(d, dict) or not isinstance(d.get("stages"), list) or not d["stages"]:
        return None
    out = []
    for s in d["stages"]:
        if not isinstance(s, dict):
            return None
        c = _clean_stage(s)
        if not c["name"] and not c["event"] and not c["desc"] and not c["style"]:
            return None
        out.append(c)
    return out or None


def _legacy_stage_name(text, i):
    first = (text or "").splitlines()[0] if text else ""
    m = re.search(r"【[^】]*阶段[：:]\s*([^】]+)】", first)
    if m and m.group(1).strip():
        return m.group(1).strip()[:MAX_STAGE_NAME]
    return DEFAULT_NAMES[i] if i < len(DEFAULT_NAMES) else ("状态 %d" % (i + 1))


def _legacy_stage_desc(text):
    """旧 stageN.txt 首行是标题，拆出来当 name；正文当 desc。"""
    lines = (text or "").splitlines()
    if lines and re.match(r"^【[^】]*阶段[：:].*】\s*$", lines[0].strip()):
        lines = lines[1:]
    return "\n".join(lines).strip()


def legacy_stages():
    """没有 stages.json 时，给编辑器一个预填稿：固定 4 个阶段，stageN.txt 的
    标题写进 name、正文写进 desc；没有 stageN 的文件就用默认名字/事件。"""
    pd = prompt_dir()
    present = {}
    if pd and os.path.isdir(pd):
        for fn in os.listdir(pd):
            m = re.match(r"^stage(\d+)\.txt$", fn)
            if m:
                present[int(m.group(1))] = _read_text(os.path.join(pd, fn))
    n = max(4, max(present.keys()) if present else 4)
    n = min(n, MAX_STAGES)
    out = []
    for i in range(n):
        text = present.get(i + 1, "")
        name = _legacy_stage_name(text, i) if text else (DEFAULT_NAMES[i] if i < len(DEFAULT_NAMES) else ("状态 %d" % (i + 1)))
        ev = DEFAULT_EVENTS[i] if i < len(DEFAULT_EVENTS) else "状态变化"
        out.append({"name": name, "event": ev, "desc": _legacy_stage_desc(text), "style": ""})
    return out


def stage_prompt(stage):
    """当前状态拼进人设的那段（persona_ctx 用）。"""
    s = _clean_stage(stage)
    name = s["name"] or "未命名状态"
    parts = ["【现在的关系状态：%s】" % name]
    if s["desc"]:
        parts.append(s["desc"])
    if s["style"]:
        parts.append("【这一阶段的台词风格】\n" + s["style"])
    return "\n\n".join(parts)


# ------------------------------------------------------------------ 记忆书

def _standing_raw():
    p = standing_path()
    if not p or not os.path.isfile(p):
        return {}
    d = _read_json(p)
    return d if isinstance(d, dict) else {}


def _fixed_from_disk():
    d = _standing_raw()
    fixed = str(d.get("fixed") or "").strip()
    if fixed:
        return fixed
    try:
        import char_res
        p = char_res.memory_path()
        # 注意：不能用 char_res.memory_text()，它按注入上限截到 1500 字；
        # 编辑器必须看到全文，否则原样保存会把老 txt 的后半段吃掉。
        return _read_text(p) if p else ""
    except Exception:
        return ""


def memory_draft():
    standing = _standing_raw()
    stages = load_stages()
    source = "stages"
    if stages is None:
        stages = legacy_stages()
        source = "legacy"
    try:
        import persona_stage
        cur = int((persona_stage.debug_state() or {}).get("stage") or 1)
    except Exception:
        cur = 1
    return {
        "fixed": _fixed_from_disk(),
        "stages": stages,
        "has_stages": load_stages() is not None,
        "stages_source": source,
        "summary": str(standing.get("relation_summary") or ""),
        "current_stage": cur,
        "legacy_stage_files": sorted(
            int(m.group(1)) for m in (re.match(r"^stage(\d+)\.txt$", fn)
                                      for fn in (os.listdir(prompt_dir()) if os.path.isdir(prompt_dir()) else []))
            if m),
    }


def validate_stages(arr):
    if not isinstance(arr, list) or not arr:
        return None, "至少要有一个状态"
    if len(arr) > MAX_STAGES:
        return None, "状态最多 %d 个" % MAX_STAGES
    out, seen = [], set()
    for i, s in enumerate(arr, 1):
        c = _clean_stage(s)
        if not c["name"]:
            return None, "阶段 %d 缺少状态名" % i
        if not c["event"]:
            return None, "阶段 %d 缺少判定事件" % i
        if len(c["name"]) > MAX_STAGE_NAME:
            return None, "阶段 %d 的状态名太长（上限 %d 字）" % (i, MAX_STAGE_NAME)
        if len(c["event"]) > MAX_STAGE_EVENT:
            return None, "阶段 %d 的判定事件太长（上限 %d 字）" % (i, MAX_STAGE_EVENT)
        if len(c["desc"]) > MAX_STAGE_DESC:
            return None, "阶段 %d 的大致描述太长（上限 %d 字）" % (i, MAX_STAGE_DESC)
        if len(c["style"]) > MAX_STAGE_STYLE:
            return None, "阶段 %d 的台词风格太长（上限 %d 字）" % (i, MAX_STAGE_STYLE)
        if c["name"] in seen:
            return None, "状态名重复：%s" % c["name"]
        seen.add(c["name"])
        out.append(c)
    return out, ""


def save_memory(data):
    if not isinstance(data, dict):
        return {"ok": False, "error": "数据格式不对"}
    fixed = str(data.get("fixed") or "").strip()
    if len(fixed) > MAX_FIXED:
        return {"ok": False, "error": "固定设定太长（上限 %d 字）" % MAX_FIXED}
    stages, err = validate_stages(data.get("stages"))
    if err:
        return {"ok": False, "error": err}
    if not char_dir():
        return {"ok": False, "error": "还没有当前角色"}
    # 1) 状态定义（阶段名/判定事件/描述/台词风格）
    _write_json(stages_path(), {"version": VERSION, "stages": stages})
    # 2) 固定设定写进 standing.json；关系摘要/阶段/更新时间是程序数据，原样保留
    p = standing_path()
    old = _standing_raw()
    if os.path.isfile(p) and not old:
        try:
            import shutil
            shutil.copyfile(p, p + ".damaged-" + time.strftime("%Y%m%d-%H%M%S"))
        except Exception:
            pass
    new = dict(old) if old else {
        "version": 1, "relation_summary": "", "stage": 0,
        "updated_at": "", "source_msgs": 0,
    }
    new["fixed"] = fixed
    _write_json(p, new)
    # 3) 老格式 memory/*.txt 也同步一份，避免「查看文件」看到旧内容；
    #    但它和 standing.fixed 本来不一致时（老数据里 txt 可能多几段）先另存备份，别静默丢字
    try:
        import char_res
        txt = char_res.memory_path()
        if txt and os.path.isfile(txt):
            old_txt = _read_text(txt)
            old_fixed = str(old.get("fixed") or "").strip()
            if old_txt and old_fixed and old_txt != old_fixed:
                bak = txt + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
                if not os.path.exists(bak):
                    _write_text(bak, old_txt)
            _write_text(txt, fixed)
    except Exception:
        pass
    return {"ok": True, "kind": "memory", "stages": len(stages)}
