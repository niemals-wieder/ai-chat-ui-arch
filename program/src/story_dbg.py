# -*- coding: utf-8 -*-
"""电子小说「逐句匹配」调试数据：story_dbg/<story>.json

每条剧本一个特殊存档槽（按 story_play.list_stories() 顺序，第 1 篇 = 100，依次递减），
里面存：当前进度（第几句）、逐句覆盖（立绘 / 语音参考音频 / 名字标注 / 旁白）、是否已固定。

覆盖只在回放时合并（story_dbg.apply_to_messages），**不改 story/<id>.json**；
「固定」= 这一篇标记完成、锁定编辑（可解锁）。
"""
import io
import json
import os
import time

import story_play

SLOT_BASE = 100
FIELDS = ("sprites", "clearScene", "ref", "speaker", "cid", "noName")


def _root():
    import datadir
    return datadir.root()


def _dir():
    d = os.path.join(_root(), "story_dbg")
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    return d


def _path(sid):
    safe = "".join(c for c in str(sid) if c.isalnum() or c in "-_")[:40] or "x"
    return os.path.join(_dir(), safe + ".json")

def load(sid):
    try:
        with io.open(_path(sid), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            d.setdefault("lines", {})
            return d
    except Exception:
        pass
    return {"story": str(sid), "line": 0, "lines": {}, "finalized": False, "updated": 0}


def save(sid, st):
    p = _path(sid)
    st["story"] = str(sid)
    st["updated"] = int(time.time())
    tmp = p + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, p)
    return st


def slot_map():
    """{story_id: slot}：第 1 篇=100，第 2 篇=99 …（按 list_stories 顺序）"""
    out = {}
    for i, s in enumerate(story_play.list_stories()):
        out[str(s.get("id"))] = SLOT_BASE - i
    return out


def list_state():
    sm = slot_map()
    out = []
    for s in story_play.list_stories():
        sid = str(s.get("id"))
        st = load(sid)
        out.append({"story": sid, "slot": sm.get(sid), "lines": s.get("lines") or 0,
                    "voice_lines": s.get("voice_lines") or 0,
                    "line": int(st.get("line") or 0),
                    "edited": len(st.get("lines") or {}),
                    "finalized": bool(st.get("finalized"))})
    return out


def update(sid, line, patch, force=False):
    st = load(sid)
    if st.get("finalized") and not force:
        return {"ok": False, "error": "finalized"}
    try:
        line = int(line)
    except Exception:
        return {"ok": False, "error": "bad line"}
    lines = st.get("lines") or {}
    rec = lines.get(str(line)) or {}
    for k in FIELDS:
        if k in patch:
            rec[k] = patch[k]
    rec["at"] = int(time.time())
    lines[str(line)] = rec
    st["lines"] = lines
    save(sid, st)
    return {"ok": True, "line": line, "edited": len(lines)}


def progress(sid, line):
    st = load(sid)
    try:
        st["line"] = int(line)
    except Exception:
        return {"ok": False}
    save(sid, st)
    return {"ok": True, "line": st["line"]}


def save_fixed_audio(sid, line, data):
    """把合成好的语音固定到某篇剧本的某一句：写 assets/story/voice/<sid>/<line>.wav，
    并在 story/<sid>.json 的该句写 audio 路径，之后回放不再走 TTS。"""
    sid = "".join(c for c in str(sid or "") if c.isalnum() or c in "-_")[:32]
    if not sid:
        return {"ok": False, "error": "缺少剧本 id"}
    try:
        line = int(line)
    except Exception:
        return {"ok": False, "error": "bad line"}
    if not data or len(data) < 44 or data[:4] != b"RIFF":
        return {"ok": False, "error": "不是有效的 WAV 语音"}
    st = load(sid)
    if st.get("finalized"):
        return {"ok": False, "error": "这篇已固定，先解锁再改"}
    sp = os.path.join(story_play.STORY_DIR, sid + ".json")
    if not os.path.isfile(sp):
        return {"ok": False, "error": "剧本不存在：%s" % sid}
    try:
        doc = json.load(io.open(sp, encoding="utf-8"))
        msgs = doc.get("messages") or []
        if line < 0 or line >= len(msgs) or not isinstance(msgs[line], dict):
            return {"ok": False, "error": "句子不存在"}
        rel = "assets/story/voice/%s/%04d.wav" % (sid, line)
        dst = os.path.join(_assets_dir(), "story", "voice", sid, "%04d.wav" % line)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, dst)
        msgs[line]["audio"] = rel
        doc["messages"] = msgs
        stmp = sp + ".tmp"
        with io.open(stmp, "w", encoding="utf-8", newline="") as f:
            json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(stmp, sp)
        return {"ok": True, "line": line, "audio": rel, "bytes": len(data)}
    except Exception as e:
        return {"ok": False, "error": "保存固定语音失败：%s" % e}


def finalize(sid, on=True):
    st = load(sid)
    st["finalized"] = bool(on)
    st["finalized_at"] = int(time.time()) if on else None
    save(sid, st)
    return {"ok": True, "finalized": st["finalized"]}


def apply_to_messages(sid, messages):
    """把 story_dbg 的逐句覆盖合并进 messages（内存里；不改原剧本）。"""
    st = load(sid)
    lines = st.get("lines") or {}
    if not lines:
        return 0
    n = 0
    for k, rec in lines.items():
        try:
            i = int(k)
            m = messages[i]
        except Exception:
            continue
        if not isinstance(m, dict):
            continue
        if "sprites" in rec:
            fx = m.setdefault("fx", {})
            multi = len(fx.get("cast") or []) >= 2
            if not rec["sprites"] and multi and not rec.get("clearScene"):
                pass          # 多人场景里旧版空覆盖忽略，沿用主图（和前端 mergeInto 同语义）
            else:
                fx["sprites"] = rec["sprites"]
                if rec.get("clearScene") and not rec["sprites"]:
                    fx["clearScene"] = True
                else:
                    fx.pop("clearScene", None)
        if "ref" in rec:
            m["dbg_ref"] = rec["ref"]
        if "speaker" in rec:
            m["speaker"] = rec["speaker"]
        if "cid" in rec:
            m["cid"] = rec["cid"]
        if "noName" in rec:
            m["noName"] = bool(rec["noName"])
        n += 1
    return n


# ---------------------------------------------------------------- 立绘 / 参考音频
def _assets_dir():
    d = os.environ.get("WA2_ASSETS_DIR") or ""
    if d and os.path.isdir(d):
        return os.path.abspath(d)
    import datadir
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [
        os.path.join(_root(), "assets"),
        os.path.join(os.path.dirname(here), "res", "assets"),   # program/res/assets（源码运行）
        os.path.join(datadir.program_dir(), "res", "assets"),
    ]
    for c in cands:
        if os.path.isdir(os.path.join(c, "story", "sprite")):
            return os.path.abspath(c)
    return os.path.abspath(cands[-1])


def sprite_files():
    """解包立绘池：assets/story/sprite/*.webp（返回相对 assets 的路径）"""
    d = os.path.join(_assets_dir(), "story", "sprite")
    try:
        return sorted(["assets/story/sprite/" + f for f in os.listdir(d) if f.lower().endswith(".webp")])
    except Exception:
        return []


def sprite_dims():
    """立绘原始尺寸：预览 webp 是缩过的，播放器摆位要的是 1280x720 引擎坐标。"""
    p = os.path.join(_assets_dir(), "story", "sprite_dims.json")
    try:
        with io.open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _char_dir(char=""):
    import characters
    try:
        chars = characters.list_characters() or []
    except Exception:
        chars = []
    names = []
    act = ""
    for c in chars:
        nm = (c.get("name") or c.get("id")) if isinstance(c, dict) else str(c)
        if nm:
            names.append(str(nm))
        if isinstance(c, dict) and c.get("active"):
            act = str(c.get("id") or c.get("name") or "")
    # 明确指定了角色时就用它：哪怕这个角色没有 voice 目录，也返回空列表，
    # 不要退回到当前角色（否则匹配小春台词时列表里全是和纱的参考音频）。
    if char:
        return str(char), os.path.join(_root(), "characters", str(char))
    name = act or (names[0] if names else "和纱")
    return name, os.path.join(_root(), "characters", name)


def ref_groups(char=""):
    """参考音频：characters/<角色>/voice/<情绪>/<文件>.wav（带同名 .txt 的排前面）"""
    name, cd = _char_dir(char)
    out = []
    vd = os.path.join(cd, "voice")
    try:
        raw_groups = os.listdir(vd)
    except Exception:
        return name, []
    # 默认用「正常说话」的情绪（calm/soft…）排前面：一打开面板先看到常用参考
    groups = sorted(raw_groups, key=lambda g: (0 if g in ("calm", "soft", "neutral") else 1, g))
    for g in groups:
        gp = os.path.join(vd, g)
        if not os.path.isdir(gp):
            continue
        files = []
        try:
            for fn in sorted(os.listdir(gp)):
                if not fn.lower().endswith(".wav"):
                    continue
                txt = os.path.join(gp, fn[:-4] + ".txt")
                prompt = ""
                if os.path.isfile(txt):
                    try:
                        prompt = io.open(txt, encoding="utf-8", errors="ignore").read().strip()
                    except Exception:
                        prompt = ""
                files.append({"g": g, "f": fn, "has_txt": bool(prompt), "text": prompt[:120]})
        except Exception:
            continue
        if files:
            files.sort(key=lambda x: (not x["has_txt"], x["f"]))
            out.append({"group": g, "files": files})
    return name, out


def resolve_ref(ref, char=""):
    """'情绪/文件名.wav' → (wav 绝对路径, prompt 文本)；不合法返回 ('','')"""
    if not ref:
        return "", ""
    _, cd = _char_dir(char)
    parts = [p for p in str(ref).replace("\\", "/").split("/") if p and p not in (".", "..")]
    if len(parts) != 2:
        return "", ""
    p = os.path.abspath(os.path.join(cd, "voice", parts[0], parts[1]))
    base = os.path.abspath(os.path.join(cd, "voice"))
    if not p.startswith(base + os.sep) or not p.lower().endswith(".wav") or not os.path.isfile(p):
        return "", ""
    prompt = ""
    txt = p[:-4] + ".txt"
    if os.path.isfile(txt):
        try:
            prompt = io.open(txt, encoding="utf-8", errors="ignore").read().strip()
        except Exception:
            prompt = ""
    return p, prompt
