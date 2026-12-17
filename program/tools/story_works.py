# -*- coding: utf-8 -*-
"""把解码出来的作品（逐句演出）接进 P0 剧本播放器。

做两件事：
  1. **素材**：把作品里用到的背景 / CG / 立绘 / BGM / SE 从解包目录转成网页格式，
     放进 `program/res/assets/story/`（本地素材，不入库）
  2. **剧本**：把 `_decoded/work_story/<id>.json` 转成 `<数据根>/story/<id>.json`
     （带逐句演出：bg / cg / sprites / bgm / se / novel），播放器按行应用

解包数据从哪来：
    WA2_WORK_SRC  默认 <repo>/other/dev/game_pak/_decoded/work_story
    WA2_GAME_PAK  默认 <repo>/other/dev/game_pak（out_bak / out_grp / out_char / out_bgm / out_se）

用法（在 program/ 下）：
    python tools/story_works.py                 # 转素材 + 生成剧本（增量）
    python tools/story_works.py --list          # 只看有哪些作品
    python tools/story_works.py --assets-only   # 只转素材
    python tools/story_works.py --stories-only  # 只生成剧本
    python tools/story_works.py --force         # 素材全部重转
    python tools/story_works.py 5000 5100       # 只处理指定作品

产物：
    res/assets/story/bg/<b号>.webp        背景（原图 1280x720 → webp）
    res/assets/story/cg/<v号>.webp        事件 CG（保留 alpha）
    res/assets/story/sprite/<角色号>.webp 立绘（保留 alpha）
    res/assets/story/bgm/bgm_<号>.ogg      BGM（拷原 OGG）
    res/assets/story/se/se_<号>.wav       音效（拷原 WAV）
    <数据根>/story/<id>.json              播放器用的剧本
    res/assets/story/index.json           素材清单（给自检 / 调试看）
"""
import argparse
import io
import json
import re
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import datadir  # noqa: E402
import story_bgm  # noqa: E402
import story_cast  # noqa: E402
import story_emotion  # noqa: E402
import story_media  # noqa: E402
import story_play  # noqa: E402
import story_speakers  # noqa: E402

REPO = os.path.dirname(ROOT)
WORK_SRC = os.environ.get("WA2_WORK_SRC") or os.path.join(
    REPO, "other", "dev", "game_pak", "_decoded", "work_story")
GAME_PAK = os.environ.get("WA2_GAME_PAK") or os.path.join(REPO, "other", "dev", "game_pak")
ASSETS = os.path.join(ROOT, "res", "assets", "story")
STORY_DIR = datadir.sub("story")
# 原游戏自带完整配音/演出、不搬进电子小说回放的额外篇章：
# 4000 = Mini AfterStory《幸せへと進む道》（含 4001~4009 场景）
# 6001 = Mini AfterStory《幸せへと戻る道》
# 4006/4020/4030/6101 = 同一批特典/追加剧情解码出的独立工作，一并排除
SKIP_WORKS = {"4000", "4006", "4020", "4030", "6001", "6101"}
# 电子小说说话人标注（人工读上下文标的，本机数据、不进仓库）：
#   _decoded/story_speakers/<id>.json = {"work": id, "speakers": {"<行号>": "和纱", ...}}
# 原文是散文、剧本里没有 W/WN 说话人指令，程序猜不出来，只能人工标。
story_speakers.SPEAKER_DIR = os.environ.get("WA2_STORY_SPEAKERS") or os.path.join(
    os.path.dirname(WORK_SRC), "story_speakers")

# 解包目录：类型 → (源目录, 文件名规则)
SRC_BG = os.path.join(GAME_PAK, "out_bak")
# 事件 CG 有两批：正片 grp.pak（out_grp）和 SC 的 gcn_real.pak（out_sc_grp）
SRC_CG_DIRS = [os.path.join(GAME_PAK, "out_grp"), os.path.join(GAME_PAK, "out_sc_grp")]
SRC_SPRITE = os.path.join(GAME_PAK, "out_char")
SRC_BGM = os.path.join(GAME_PAK, "out_bgm")
SRC_SE = os.path.join(GAME_PAK, "out_se")

# 菜单条目 → 作品根：**权威映射只有一份**，在 `src/ui/wt-story.js` 的 STORY_MAP
# （2026-12-03 按标题逐部核对过；以前这里按数字顺序硬配 n0..n8 = 5000/5100/… 是错的）。
# 本脚本只负责生成 `<data>/story/<id>.json`，不再维护第二份条目映射。

# 说话人 → 我们程序里的角色 id（只有这两个有语音模型）
CID_MAP = story_play.CID_MAP


def list_works():
    if not os.path.isdir(WORK_SRC):
        return []
    # Mini AfterStory / 追加剧情（4000、6001、6101 等）原游戏里本身有完整配音和演出，
    # 不搬进我们的电子小说回放；这里排除掉，避免下次重建又生成。
    return sorted(f[:-5] for f in os.listdir(WORK_SRC)
                  if f.endswith(".json") and f[:-5] not in SKIP_WORKS)


def load_work(wid):
    return json.load(io.open(os.path.join(WORK_SRC, wid + ".json"), encoding="utf-8"))


# ---------------------------------------------------------------- 素材
def _src_path(kind, name):
    if kind == "cg":
        for base in SRC_CG_DIRS:
            p = os.path.join(base, name)
            if os.path.isfile(p):
                return p
        return os.path.join(SRC_CG_DIRS[0], name)
    base = {"bg": SRC_BG, "sprite": SRC_SPRITE}[kind]
    return os.path.join(base, name)


def _se_file(idx):
    if idx is None or idx < 0 or idx > 1200:
        return None
    for cand in ("SE_%04d.WAV" % idx, "SE_%04d.ogg" % idx):
        p = os.path.join(SRC_SE, cand)
        if os.path.isfile(p):
            return p
    return None


def collect(works):
    """扫作品的逐行数据 → 需要哪些素材（SE 先不播，所以也不收）"""
    need = {"bg": set(), "cg": set(), "sprite": set(), "bgm": set()}
    for doc in works:
        for ln in doc["lines"]:
            bg = ln.get("bg") or {}
            if bg.get("file"):
                need["bg"].add(bg["file"].lower())
            cg = ln.get("cg") or {}
            if cg.get("file") and not str(cg.get("file")).startswith("assets/"):
                need["cg"].add(cg["file"].lower())
            for sp in ln.get("sprites") or []:
                if sp.get("file"):
                    need["sprite"].add(sp["file"].lower())
            if (ln.get("bgm") or {}).get("index") is not None:
                need["bgm"].add(ln["bgm"]["index"])
    return need


def build_assets(works, force, quiet=False):
    need = collect(works)
    out = {"bg": [], "cg": [], "sprite": [], "bgm": []}
    missing = []
    subs = []
    for name in sorted(need["bg"]):
        dst = os.path.join(ASSETS, "bg", name[:-4] + ".webp")
        wrote, note = story_media.convert_image(_src_path("bg", name), dst, False, force)
        if not wrote and note:
            missing.append(("bg", name, note))
        elif wrote:
            out["bg"].append(os.path.basename(dst))
    for name in sorted(need["cg"]):
        dst = os.path.join(ASSETS, "cg", name[:-4] + ".webp")
        wrote, note = story_media.convert_image(_src_path("cg", name), dst, True, force)
        if not wrote and note:
            missing.append(("cg", name, note))
        elif wrote:
            out["cg"].append(os.path.basename(dst))
    for name in sorted(need["sprite"]):
        dst = os.path.join(ASSETS, "sprite", name[:-4] + ".webp")
        src = _src_path("sprite", name)
        sub = ""
        if not os.path.isfile(src):
            src, sub = story_media.substitute_sprite(name, SRC_SPRITE)
            if sub:
                subs.append((name, sub))
        wrote, note = story_media.convert_image(src, dst, True, force)
        if not wrote and note:
            missing.append(("sprite", name, note))
        elif wrote:
            out["sprite"].append(os.path.basename(dst))
    # 电子小说的固定立绘（说话人 → 一张解包立绘；见 story_cast.py）
    for name in story_cast.all_cast_sprites(SRC_SPRITE):
        dst = os.path.join(ASSETS, "sprite", name[:-4] + ".webp")
        if name[:-4] + ".webp" in out["sprite"]:
            continue
        wrote, note = story_media.convert_image(os.path.join(SRC_SPRITE, name), dst, True, force)
        if not wrote and note:
            missing.append(("sprite", name, note))
        elif wrote:
            out["sprite"].append(os.path.basename(dst))
    for idx in sorted(need["bgm"]):
        files = story_bgm.bgm_files(SRC_BGM, idx)
        if not files:
            missing.append(("bgm", str(idx), "没有这个曲号"))
            continue
        if "plain" in files:
            pairs = [("bgm_%03d.ogg" % idx, files["plain"])]
        else:
            pairs = [("bgm_%03d_a.ogg" % idx, files["intro"]),
                     ("bgm_%03d_b.ogg" % idx, files["loop"])]
        for fn, src in pairs:
            dst = os.path.join(ASSETS, "bgm", fn)
            if force or not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst)
            out["bgm"].append(fn)
    # 清掉旧版本留下的「只拷了前奏当整首」的文件（同名曲号现在走 _a/_b）
    bgm_dir = os.path.join(ASSETS, "bgm")
    if os.path.isdir(bgm_dir) and need["bgm"]:
        want = set()
        for idx in need["bgm"]:
            files = story_bgm.bgm_files(SRC_BGM, idx)
            if "plain" in files:
                want.add("bgm_%03d.ogg" % idx)
            elif files:
                want.update(("bgm_%03d_a.ogg" % idx, "bgm_%03d_b.ogg" % idx))
        for fn in os.listdir(bgm_dir):
            if fn.startswith("bgm_") and fn.endswith(".ogg") and fn not in want:
                try:
                    os.remove(os.path.join(bgm_dir, fn))
                except OSError:
                    pass
    # 清单按目录实际内容统计（增量转换时 out 只记了"本次新写的"，不能当总数）
    for kind in out:
        d = os.path.join(ASSETS, kind)
        if os.path.isdir(d):
            out[kind] = sorted(f for f in os.listdir(d) if not f.startswith("."))
    index = {"version": 1, "works": [w["work"] for w in works], "files": out,
             "missing": [list(m) for m in missing],
             "substituted": [list(s) for s in subs]}
    with io.open(os.path.join(ASSETS, "index.json"), "w", encoding="utf-8", newline="") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)
    if not quiet:
        print("素材：背景 %d，CG %d，立绘 %d，BGM %d；缺 %d 项"
              % (len(out["bg"]), len(out["cg"]), len(out["sprite"]),
                 len(out["bgm"]), len(missing)))
        for kind, name, why in missing[:8]:
            print("  缺 %s %s（%s）" % (kind, name, why))
    return out, missing


# ---------------------------------------------------------------- 剧本
# 台词/旁白：文本数组里的原文以「或『开头才算人物说的话（电子小说原文没有脚本，
# 没有 W/WN 命令，只能按引号自动识别哪些行是台词）
QUOTE_HEADS = ("「", "『")


def fx_of(ln, prev, assets, next_bg=""):
    """这一行需要的演出字段（只给变化的部分）

    next_bg：这一行之后第一张真实背景（跳过 b000000~b000003 黑图）。
    黑图是换场淡出用的占位，不是场景本身；有后续真实背景时直接切过去，
    否则会一直卡在上一张（用户 2026-12-12 报「存档 100 那段一直停在蛋糕店」）。
    """
    fx = {}
    bg = (ln.get("bg") or {}).get("file")
    if bg:
        url = "assets/story/bg/" + bg.lower()[:-4] + ".webp"
        # b000000~b000003 = 引擎的「纯黑」占位图（四个时间变体全是全 0 黑图）。
        # 以前是「有上一张背景就保持」，结果换场前的黑屏一长就停在旧场景；
        # 现在优先用后面第一张真实背景，没有后续背景才退回保持上一张。
        _fn = url.rsplit("/", 1)[-1]
        if re.match(r"^b00000[0-9]\.webp$", _fn) and prev.get("bg"):
            if next_bg and prev.get("bg") != next_bg:
                url = next_bg
            else:
                url = ""
        if url and prev.get("bg") != url:
            fx["bg"] = url
    # 没有 bg 的行（换场景的第一句 / 缺图）**保持上一张背景**：
    # 以前这里会写 fx["bg"]=""，前端就变一整屏黑（用户 2026-12-03 报的「场景一片黑」）
    cg = (ln.get("cg") or {}).get("file")
    if cg and not str(cg).startswith("assets/"):
        cg = cg.lower()
        url = "assets/story/cg/" + cg[:-4] + ".webp"
        if prev.get("cg") != url:
            fx["cg"] = url
    elif prev.get("cg"):
        fx["cg"] = ""
    spr = []
    for sp in ln.get("sprites") or []:
        if not sp.get("file"):
            continue
        name = sp["file"].lower()
        w, h = story_media.image_size(os.path.join(ASSETS, "sprite", name[:-4] + ".webp"))
        spr.append({"f": "assets/story/sprite/" + name[:-4] + ".webp",
                    "x": int(sp.get("x") or 0), "l": int(sp.get("layer") or 0),
                    "a": int(sp.get("alpha") if sp.get("alpha") is not None else 255),
                    "w": w, "h": h})
    key = json.dumps(spr, sort_keys=True)
    if key != prev.get("spr"):
        fx["sprites"] = spr
    bgm = (ln.get("bgm") or {}).get("index")
    if bgm is not None:
        val = story_bgm.fx_value(SRC_BGM, bgm)
        if val is not None and story_bgm.fx_key(val) != prev.get("bgm"):
            fx["bgm"] = val
    elif prev.get("bgm"):
        fx["bgm"] = ""
    # 音效（SE）按用户要求先不播：原作 SE 里混着翻页/系统音，一句一个「啪啪」很吵。
    # 数据里还留着 se 事件，以后要做「只播非系统音效」再加。
    if ln.get("novel") and not prev.get("novel"):
        fx["novel"] = True
    return fx


def _apply_scene_cast(messages, msg_scene, msg_bg, cast):
    """电子小说：同一场景里 2-3 位对话者同时显示（用户 2026-12-17 要求）。

    场景 = 同一 scene + 同一张原始背景（黑屏/淡出占位也算换场，所以用它分组，
    不用渲染后的 fx.bg —— 后者会跳过黑屏把两个场景并在一起）；场景里说过台词、
    且 cast 里有立绘的角色都算在场，最多同时 3 位（超过时取离当前句最近的 3 位）。
    给这些行写 fx.cast（在场者，按出场顺序）/ fx.hl（当前高亮），并把 fx.sprites
    固定成高亮者的主图（匹配面板的逐句覆盖会替换它，其余在场者由前端补上、压暗）。
    只有 0~1 位对话者的场景保持原来的单张立绘逻辑不动。
    """
    if not messages or not cast:
        return
    by_file = {v["spr"]["f"]: k for k, v in cast.items()}
    picks = []                      # 旧单张逻辑当前显示的是谁（从 fx.sprites 反推）
    cur = ""
    for m in messages:
        fx = m.get("fx") or {}
        if "sprites" in fx:
            sp = fx.get("sprites") or []
            cur = by_file.get(sp[0].get("f"), "") if sp else ""
        picks.append(cur)
    keys = list(zip(msg_scene, msg_bg))      # (scene, 原始背景)
    i = 0
    n = len(messages)
    while i < n:
        j = i
        while j + 1 < n and keys[j + 1] == keys[i]:
            j += 1
        run = list(range(i, j + 1))
        spk = [(messages[k].get("speaker") or "") for k in run]
        names = []
        for nm in spk:
            if nm in cast and nm not in names:
                names.append(nm)
        if len(names) >= 2:
            at = {}
            for off, nm in enumerate(spk):
                if nm in names:
                    at.setdefault(nm, []).append(off)
            last_hl = ""
            for off, k in enumerate(run):
                m = messages[k]
                who = spk[off]
                if len(names) <= 3:
                    active = names
                else:
                    near = sorted(names, key=lambda nm: (min(abs(p - off) for p in at[nm]),
                                                          names.index(nm)))
                    active = sorted(near[:3], key=lambda nm: names.index(nm))
                pick = picks[k]
                if who in active:
                    hl = who
                elif pick in active:
                    hl = pick
                elif last_hl in active:
                    hl = last_hl
                else:
                    hl = active[0]
                last_hl = hl
                fx = m.setdefault("fx", {})
                fx["sprites"] = [cast[hl]["spr"]]
                fx["cast"] = list(active)
                fx["hl"] = hl
        i = j + 1
    # 离开多人场景时旧逻辑可能认为立绘没变而不写 sprites → 界面会停在上一次的多张立绘上；
    # 这里强制落回单张/清空。
    prev_multi = False
    for k, m in enumerate(messages):
        fx = m.get("fx") or {}
        multi = "cast" in fx
        if prev_multi and not multi and "sprites" not in fx:
            nm = picks[k]
            fx["sprites"] = [cast[nm]["spr"]] if nm in cast else []
            m["fx"] = fx
        prev_multi = multi


def build_story(wid, doc, assets):
    lines = doc["lines"]
    # 每行后面第一张真实背景（跳过硬编码的纯黑占位 b000000~b000003），
    # 用来在黑屏过渡时直接切到下一个场景，避免卡在旧背景。
    next_bg = [""] * len(lines)
    _nxt = ""
    for _i in range(len(lines) - 1, -1, -1):
        next_bg[_i] = _nxt
        _b = (lines[_i].get("bg") or {}).get("file")
        if _b:
            _fn = _b.lower()[:-4] + ".webp"
            if not re.match(r"^b00000[0-9]\.webp$", _fn):
                _nxt = "assets/story/bg/" + _fn
    manual_spk = story_speakers.load_speakers(wid)
    # 每个说话人固定一张解包立绘（电子小说没有立绘指令，按名字补）
    cast = {}
    for name, tga in story_cast.cast_sprites(wid, SRC_SPRITE).items():
        webp = os.path.join(ASSETS, "sprite", tga[:-4] + ".webp")
        w, h = story_media.image_size(webp)
        cast[name] = {"key": tga, "spr": {
            "f": "assets/story/sprite/" + tga[:-4] + ".webp",
            "x": 0, "l": 0, "a": 255, "w": w, "h": h}}
    messages = []
    msg_scene = []                  # 每条 message 的 scene（_apply_scene_cast 分组用）
    msg_bg = []                     # 每条 message 的原始背景（同上）
    # 原始背景序列（含黑屏占位；缺 bg 的行沿用上一张）—— 按它切场景
    raw_bg_line = [""] * len(lines)
    _rb = ""
    for _i, _ln in enumerate(lines):
        _b = (_ln.get("bg") or {}).get("file") or ""
        if _b:
            _rb = _b
        raw_bg_line[_i] = _rb
    prev = {}
    pending = {}
    # 提到角色时用的名字：界面用的中文名 + 日文名/全名变体（旁白里常写「雪菜」「かずさ」）
    _al = {nm: {nm} for nm in cast}
    for _ja, _zh in story_speakers.NAME_MAP.items():
        if _zh in _al:
            _al[_zh].add(_ja)
    if "和纱" in _al:
        _al["和纱"].update(["冬马和纱", "冬馬かずさ", "かずさ"])
    if "雪菜" in _al:
        _al["雪菜"].update(["小木曾雪菜", "小木曽雪菜"])
    alias_of = {k: tuple(v) for k, v in _al.items()}                      # 被跳过的行留下的演出（并到下一句）
    for li, ln in enumerate(lines):
        # 没有中文译文的行（补丁字符表乱码 / 翻译工程没覆盖的日文段）：整句跳过，
        # 演出并到下一句（否则那段背景/BGM 会丢）。2026-12-03 用户报「大段日文」就是这些行。
        if ln.get("drop") or not (ln.get("zh") or "").strip():
            dfx = fx_of(ln, prev, assets, next_bg[li])
            for _k in ("bg", "cg", "bgm", "novel"):
                if _k in dfx:
                    pending[_k] = dfx[_k]
            if "sprites" in dfx:
                pending["sprites"] = dfx["sprites"]
            prev = {
                "bg": dfx.get("bg", prev.get("bg")),
                "cg": dfx.get("cg", prev.get("cg")),
                "spr": json.dumps(dfx["sprites"], sort_keys=True) if "sprites" in dfx else prev.get("spr"),
                "bgm": story_bgm.fx_key(dfx["bgm"]) if "bgm" in dfx else prev.get("bgm"),
                "novel": dfx.get("novel", prev.get("novel")),
                "cast": prev.get("cast"),
                "cast_name": prev.get("cast_name"),
                "miss": prev.get("miss"),
            }
            continue
        zh = story_play._clean(ln.get("zh") or "")
        ja = story_play._clean(ln.get("ja") or "")
        shown = story_play._flat(zh or ja)
        jp = story_play._flat(ja)
        spk = story_speakers.speaker_of(ln.get("speaker"))
        cid = CID_MAP.get((ln.get("speaker") or "").strip(), "")
        # 有说话人标注的作品（电子小说）里，剧本解码出的「说话人」多半是误把文本行当名字，
        # 只信认识的名字；不认识的一律当没名字（下面用人工标注补）
        if manual_spk and spk and spk not in story_speakers.KNOWN_SPEAKERS:
            spk = ""
            cid = ""
        # 台词 / 旁白：按原文引号识别（电子小说的原文本没有脚本，只能这样判断；
        # 旁白行去掉引号显示，台词行保留「」）
        dialogue = jp.startswith(QUOTE_HEADS) or (not jp and shown.startswith(QUOTE_HEADS))
        msg = {"role": "assistant"}
        if not dialogue:
            msg["narr"] = True
            msg["content"] = shown
            msg["zh"] = shown
        else:
            if not spk:
                # 剧本里没给说话人时用人工标注（电子小说）；没有标注就留空不挂名字牌
                spk = manual_spk.get(str(li)) or ""
            if spk:
                msg["speaker"] = spk
                if cid:
                    msg["cid"] = cid
                    msg["ja"] = ja
                elif spk in story_cast.VOICE_MODELS and story_speakers.has_kana(ja):
                    # 有语音模型的名字（和纱/雪菜）：补 cid 让重演引擎合成语音
                    msg["cid"] = spk
                    msg["ja"] = ja
            else:
                # 台词但原作没给说话人（电子小说/内心独白）：显示「」，但不挂名字牌
                msg["noName"] = True
            msg["content"] = shown
            msg["zh"] = shown
            msg["orig"] = jp
        msg["emo"] = story_emotion.DEFAULT_EMOTION   # 占位；收齐后按上下文统一标注
        fx = fx_of(ln, prev, assets, next_bg[li])
        if pending:                   # 前面跳过行的演出叠加到这一句
            fx = dict(pending, **fx)
            pending = {}
        # 电子小说没有立绘指令：fx_of 的「清空立绘」不作数（立绘由说话人表决定）
        if manual_spk and "sprites" in fx and not ln.get("sprites"):
            fx.pop("sprites")
        # 电子小说立绘：只跟「这句是谁说的 / 这句提到谁」走；两者都没有就收起来。
        # 以前是「换人才换」，某个角色最后一句说完后她的立绘会一直挂着 —— 用户 2026-12-03 报。
        who = msg.get("speaker") or ""
        _txt = (shown or "") + " " + (jp or "")
        involved = []
        if who in cast:
            involved.append(who)
        for _nm in cast:
            if _nm in involved:
                continue
            for _a in alias_of.get(_nm, (_nm,)):
                if _a and _a in _txt:
                    involved.append(_nm)
                    break
        _cur = prev.get("cast_name") or ""
        # 旁白里的「她/他」是在继续写当前这个人（没有名字也没有别人说话）；别让立绘闪一下
        if not involved and _cur and not who and shown and ("她" in shown or "他" in shown):
            involved.append(_cur)
        if who in cast:
            pick = who
        elif _cur in involved:
            pick = _cur
        elif involved:
            pick = involved[0]
        else:
            pick = ""
        if pick:
            prev["miss"] = 0
            if cast[pick]["key"] != prev.get("cast"):
                fx["sprites"] = [cast[pick]["spr"]]
                prev["cast"] = cast[pick]["key"]
                prev["cast_name"] = pick
        elif prev.get("cast"):
            # 连续 2 句都没她的事才收立绘：一句过渡旁白就闪一下太难看；
            # 对话真结束了（下一句还没提到）就消失。
            prev["miss"] = (prev.get("miss") or 0) + 1
            if prev["miss"] >= 2:
                fx["sprites"] = []       # storyfx.applySprites([]) 会清空这一层
                prev["cast"] = None
                prev["cast_name"] = ""
                prev["miss"] = 0
        if fx:
            msg["fx"] = fx
        prev = {
            "bg": fx.get("bg", prev.get("bg")),
            "cg": fx.get("cg", prev.get("cg")),
            "spr": json.dumps(fx["sprites"], sort_keys=True) if "sprites" in fx else prev.get("spr"),
            "bgm": story_bgm.fx_key(fx["bgm"]) if "bgm" in fx else prev.get("bgm"),
            "novel": fx.get("novel", prev.get("novel")),
            "cast": prev.get("cast"),
            "cast_name": prev.get("cast_name"),
            "miss": prev.get("miss"),
        }
        messages.append(msg)
        msg_scene.append(str(ln.get("scene") or ""))
        msg_bg.append(raw_bg_line[li])
    if manual_spk:
        _apply_scene_cast(messages, msg_scene, msg_bg, cast)
    # 逐句情绪：配音行（有 ja/cid）按上下文标 emo，旁白保持 calm。
    # 不标的话 TTS 永远拿 calm 参考音频，整部作品听起来「没有感情」（用户报的问题根因）。
    story_emotion.annotate_messages(messages)
    doc_out = {
        "id": wid,
        "source": "story_works/" + wid,
        "meta": {
            "story_id": wid,
            # 存档槽右侧的类型标签用：电子小说 = novel，Voice Drama = vd
            "kind": "novel",
            "scenes": doc.get("scenes") or [],
            "lines": len(messages),
            "voice_lines": sum(1 for m in messages if m.get("ja")),
            "bg": "",
            "bgm": "",
            "outfit": "",
            # 电子小说多立绘：角色名 → 固定立绘（前端按 fx.cast 补上其他在场者时查这里）
            "cast": {_n: {"f": _v["spr"]["f"], "w": _v["spr"]["w"], "h": _v["spr"]["h"]}
                     for _n, _v in cast.items()},
        },
        "messages": messages,
    }
    os.makedirs(STORY_DIR, exist_ok=True)
    path = os.path.join(STORY_DIR, wid + ".json")
    # 重新生成剧本时，保留匹配面板已经固定好的逐句语音路径
    try:
        if os.path.isfile(path):
            old_doc = json.load(io.open(path, encoding="utf-8"))
            old_msgs = old_doc.get("messages") or []
            for i, m in enumerate(messages):
                if i < len(old_msgs) and isinstance(old_msgs[i], dict) and old_msgs[i].get("audio"):
                    m["audio"] = old_msgs[i]["audio"]
    except Exception:
        pass
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(doc_out, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    return {"id": wid, "path": path, "lines": len(messages),
            "voice_lines": doc_out["meta"]["voice_lines"], "scenes": doc_out["meta"]["scenes"]}


def main():
    ap = argparse.ArgumentParser(description="作品解码数据 → 播放器素材 + 剧本")
    ap.add_argument("ids", nargs="*", help="只处理这些作品根（默认全部）")
    ap.add_argument("--list", action="store_true", help="列出可用的作品")
    ap.add_argument("--assets-only", action="store_true")
    ap.add_argument("--stories-only", action="store_true")
    ap.add_argument("--force", action="store_true", help="素材全部重转")
    args = ap.parse_args()

    all_ids = list_works()
    if args.list:
        for wid in all_ids:
            doc = load_work(wid)
            print("%-6s 章节 %-24s 行 %5d" % (wid, " ".join(doc.get("scenes") or []),
                                             len(doc["lines"])))
        return 0
    ids = [i for i in args.ids if i] or all_ids
    if not ids:
        print("没有可处理的作品（解码目录：%s）" % WORK_SRC)
        return 2
    docs = [load_work(i) for i in ids]
    print("作品 %d 部，共 %d 行" % (len(docs), sum(len(d["lines"]) for d in docs)))
    assets = None
    if not args.stories_only:
        assets, _ = build_assets(docs, args.force)
    if not args.assets_only:
        total = 0
        for doc in docs:
            info = build_story(doc["work"], doc, assets)
            total += info["lines"]
            print("  %-6s %4d 行（有语音 %d）→ %s"
                  % (info["id"], info["lines"], info["voice_lines"],
                     os.path.relpath(info["path"], ROOT)))
        print("共写 %d 行剧本到 %s" % (total, STORY_DIR))
    return 0


if __name__ == "__main__":
    sys.exit(main())
