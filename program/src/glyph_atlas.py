# -*- coding: utf-8 -*-
"""逐字字模图集：把「每个字一个 32×32 格子」预生成成一张 PNG + 一份索引。

为什么：现在 /api/text 是「整段文字 → 一张 PNG」，缓存 key 是整段文字，
新句子永远是新图；并且启动会清 text_cache，所以每次打开回想都要重烤。
这里把**字**固定成图集（约 5000 字、几 MB），前端 `wt-glyphs.js` 按固定网格
（每字步进 28px、半角 16px、行高 32px）自己拼，新剧情只有**没见过的字**才回退
到 /api/text 现烤（或重建图集）。

产物（本地数据，不入库）：
    <数据根>/cache/glyphs/atlas.png    透明底白字+2px 黑描边，每格 32×32，64 列
    <数据根>/cache/glyphs/index.json   {version, cell, cols, chars:[按格子顺序], ...}

字体/描边参数变了就改 VERSION 或字体会自动换（font_sig 比对），启动时后台重建。
"""
import json
import os
import re
import threading
import time

import datadir

VERSION = 2          # v2：按运行时 assets 找补丁字模（subfont.tga），不再全用雅黑
CELL = 32          # FONT_OCCUPATION：28 + 2*2
COLS = 64
MAX_CHARS = 5000   # 图集上限；超了就按语料里的出现频率留最常见的
FULL_ADVANCE = 28  # 全角步进（sub_render.FONT_ADVANCE）
TIGHT_ADVANCE = 16 # 半角紧凑步进（sub_render.TIGHT_ADVANCE）
STROKE = 2

_LOCK = threading.Lock()
_INFO = {"state": "idle", "count": 0, "built_at": 0, "error": "",
         "patch_coverage": 0, "assets": ""}

# 必须有的字符（标点/符号/假名/ASCII），不管语料里有没有
_MUST = (
    "".join(chr(c) for c in range(0x20, 0x7F)) +
    "".join(chr(c) for c in range(0x3041, 0x3100)) +
    "".join(chr(c) for c in range(0x2010, 0x205F)) +   # 引号/破折号/省略号等通用标点
    "".join(chr(c) for c in range(0x3000, 0x3040)) +   # 、。々「」等 CJK 标点
    "，。！？…、；：「」『』（）()【】[]《》〈〉—-－~～・·：；？！%&*+=/\\@#$\"'`^_|"
    "→←↑↓●○◆◇■□△▽★☆♪♡♥♪～"
)


def _dir():
    return os.path.join(datadir.sub("cache"), "glyphs")


def atlas_path():
    return os.path.join(_dir(), "atlas.png")


def index_path():
    return os.path.join(_dir(), "index.json")


def _font_sig():
    try:
        import sub_render as SR
        st = os.stat(SR.STRICT_FONT)
        return "%s|%d|%d" % (os.path.basename(SR.STRICT_FONT), st.st_size, int(st.st_mtime))
    except Exception:
        return ""


# ---------------------------------------------------------------- 字符集
def _add_text(freq, text):
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff" or ch.isascii():
            if ch in "\r\n\t":
                continue
            freq[ch] = freq.get(ch, 0) + 1


def _scan_story_index(freq):
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "story_index.json.gz")
    try:
        import gzip
        with gzip.open(p, "rt", encoding="utf-8") as f:
            data = json.load(f)
        for block in data:
            _add_text(freq, block.get("text") or "")
            _add_text(freq, block.get("src") or "")
    except Exception:
        # 没有索引（公开仓库不带）也不影响，靠存档和 UI
        pass


def _scan_data_files(freq):
    root = os.path.join(datadir.root(), "characters")
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            p = os.path.join(dirpath, fn)
            try:
                if fn.endswith(".json") and ("sessions" in dirpath or fn in
                                             ("worldbook.json", "model.json", "performance.json")):
                    d = json.load(open(p, encoding="utf-8"))
                    msgs = d.get("messages") if isinstance(d, dict) else None
                    if msgs:
                        for m in msgs:
                            if isinstance(m, dict):
                                _add_text(freq, m.get("zh") or "")
                                _add_text(freq, m.get("content") or "")
                                _add_text(freq, m.get("ja") or "")
                                _add_text(freq, m.get("act") or "")
                    else:
                        _add_text(freq, json.dumps(d, ensure_ascii=False))
                elif fn.endswith((".txt", ".md")) and os.path.getsize(p) < 2 * 1024 * 1024:
                    _add_text(freq, open(p, encoding="utf-8", errors="ignore").read())
            except Exception:
                continue


def _scan_ui(freq):
    """开发机上有前端源码：把界面里写死的中文也收进来（打包版没有，忽略即可）"""
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
    try:
        for fn in os.listdir(d):
            if not fn.endswith((".js", ".html", ".css")):
                continue
            p = os.path.join(d, fn)
            if os.path.getsize(p) > 2 * 1024 * 1024:
                continue
            txt = open(p, encoding="utf-8", errors="ignore").read()
            for m in re.findall(r"[\u4e00-\u9fff]+", txt):
                _add_text(freq, m)
    except Exception:
        pass


def charset():
    """按「必须字 + 语料里的字（按出现频率）」选出图集字符集；上限 MAX_CHARS。"""
    freq = {}
    for ch in _MUST:
        freq[ch] = max(freq.get(ch, 0), 1)
    _scan_story_index(freq)
    _scan_data_files(freq)
    _scan_ui(freq)
    # 必须字先固定，其余按频率从高到低填到上限
    must = []
    seen = set()
    for ch in _MUST:
        if ch not in seen:
            seen.add(ch)
            must.append(ch)
    rest = sorted((ch for ch in freq if ch not in seen), key=lambda c: (-freq[c], c))
    out = must + rest[:max(0, MAX_CHARS - len(must))]
    return out, freq


# ---------------------------------------------------------------- 补丁字模来源
def _asset_dirs():
    """按优先级找运行时的 assets 目录（里面有 subfont.tga 的那一份）。

    关键坑：`sub_render.ASSETS` 是「sub_render.py 所在目录/assets」。
    程序运行时 main.py 在 `program/build_env`，那里有 assets/subfont.tga（891 字，原版字形）；
    但离线生成工具从 `program/src` 导入，src 下没有 assets → 会全用微软雅黑，字体变方正。
    所以图集必须显式按**运行时数据根**去找 assets，而不是信模块自己的 BASE。
    """
    cands = [
        os.path.join(datadir.root(), "assets"),                    # dev: program/build_env/assets
        os.path.join(datadir.program_dir(), "assets"),             # 打包版程序目录
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build_env", "assets"),
    ]
    out, seen = [], set()
    for d in cands:
        d = os.path.normpath(d)
        k = os.path.normcase(d)
        if k in seen:
            continue
        seen.add(k)
        if os.path.isfile(os.path.join(d, "subfont.tga")):
            out.append(d)
    return out


def _prepare_patch():
    """让 sub_render 从运行时的 assets 重新加载补丁字模，返回 (目录, 覆盖字数, 签名)。"""
    import sub_render as SR
    for d in _asset_dirs():
        try:
            SR.ASSETS = d
            SR._ATLASES = None
            SR._CHARMAP = None
            SR._load_atlas()
            cov = SR.atlas_coverage()
            if cov <= 0:
                continue
            sig = "%d|%d|%d|%d|%d" % (
                cov,
                os.path.getsize(os.path.join(d, "subfont.tga")),
                int(os.path.getmtime(os.path.join(d, "subfont.tga"))),
                os.path.getsize(os.path.join(d, "subfont_charset.json")),
                int(os.path.getmtime(os.path.join(d, "subfont_charset.json"))))
            return d, cov, sig
        except Exception:
            continue
    # 一个都没有：按纯雅黑生成（老行为），签名记 0
    SR._ATLASES = None
    SR._CHARMAP = None
    return "", 0, "0||"


def _cell_for(ch, font, atlas_hit):
    from PIL import Image, ImageDraw
    import sub_render as SR
    if atlas_hit:
        try:
            src, ci = atlas_hit
            atlases = SR._ATLASES or []
            atlas, cols = atlases[src]
            return SR._cell(ci, cols, atlas)
        except Exception:
            pass
    cell = Image.new("RGBA", (CELL, CELL), (0, 0, 0, 0))
    d = ImageDraw.Draw(cell)
    d.text((SR.STRICT_DX, SR.STRICT_DY), ch, SR.FILL_COLOR, font,
           stroke_width=STROKE, stroke_fill=SR.STROKE_COLOR)
    return cell


def _charset_sig():
    """字符集的廉价签名：只看「语料文件的 路径/大小/mtime」和 ui 文件。
    存档里新出现的生僻字要触发图集重建，否则那些字没有格子、只能回退 /api/text
    （2026-12-05：只按字体签名缓存 → 新剧情里的生僻字一直缺）。"""
    import hashlib
    h = hashlib.sha1()

    def _add(s):
        h.update(s.encode("utf-8", "replace") + b";")

    try:
        root = os.path.join(datadir.root(), "characters")
        for dirpath, _dirs, files in os.walk(root):
            if "__pycache__" in dirpath:
                continue
            for fn in sorted(files):
                if not fn.endswith((".json", ".txt", ".md")):
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    if os.path.getsize(p) > 2 * 1024 * 1024:
                        continue
                    st = os.stat(p)
                except OSError:
                    continue
                _add("%s|%d|%d" % (os.path.relpath(p, root), st.st_size, int(st.st_mtime)))
    except Exception:
        pass
    try:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
        for fn in sorted(os.listdir(d)):
            if fn.endswith((".js", ".html", ".css")):
                try:
                    st = os.stat(os.path.join(d, fn))
                except OSError:
                    continue
                _add("ui/%s|%d|%d" % (fn, st.st_size, int(st.st_mtime)))
    except Exception:
        pass
    return h.hexdigest()[:16]


def build(force=False):
    """生成图集 + 索引；已存在且版本/字体/补丁字模签名一致就直接复用。"""
    with _LOCK:
        try:
            want = {"version": VERSION, "font_sig": _font_sig(),
                    "charset_sig": _charset_sig()}
            assets, patch_cov, patch_sig = _prepare_patch()
            want["patch_sig"] = patch_sig
            want["patch_coverage"] = patch_cov
            if not force and os.path.isfile(index_path()) and os.path.isfile(atlas_path()):
                try:
                    old = json.load(open(index_path(), encoding="utf-8"))
                    if (old.get("version") == want["version"] and
                            old.get("font_sig") == want["font_sig"] and
                            old.get("patch_sig") == want["patch_sig"] and
                            old.get("charset_sig") == want["charset_sig"]):
                        _INFO.update(state="ready", count=old.get("count", 0),
                                     built_at=old.get("built_at", 0), error="",
                                     patch_coverage=old.get("patch_coverage", 0),
                                     assets=os.path.basename(assets) if assets else "")
                        return _INFO
                except Exception:
                    pass

            t0 = time.time()
            from PIL import Image, ImageDraw, ImageFont  # noqa: F401
            import sub_render as SR
            hit_map = dict(SR._CHARMAP or {})
            try:
                font = ImageFont.truetype(SR.STRICT_FONT, SR.STRICT_SIZE)
            except Exception:
                font = ImageFont.load_default()

            chars, _freq = charset()
            n = len(chars)
            rows = (n + COLS - 1) // COLS
            atlas = Image.new("RGBA", (COLS * CELL, rows * CELL), (0, 0, 0, 0))
            for i, ch in enumerate(chars):
                cell = _cell_for(ch, font, hit_map.get(ch))
                atlas.alpha_composite(cell, ((i % COLS) * CELL, (i // COLS) * CELL))

            d = _dir()
            os.makedirs(d, exist_ok=True)
            tmp = atlas_path() + ".tmp"
            atlas.save(tmp, "PNG")
            os.replace(tmp, atlas_path())
            idx = {
                "version": VERSION,
                "cell": CELL,
                "cols": COLS,
                "count": n,
                "full_advance": FULL_ADVANCE,
                "tight_advance": TIGHT_ADVANCE,
                "stroke": STROKE,
                "font_sig": want["font_sig"],
                "charset_sig": want["charset_sig"],
                "patch_coverage": patch_cov,
                "patch_sig": patch_sig,
                "assets": os.path.basename(assets) if assets else "",
                "built_at": int(time.time()),
                "chars": chars,
            }
            tmp2 = index_path() + ".tmp"
            with open(tmp2, "w", encoding="utf-8") as f:
                json.dump(idx, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp2, index_path())
            _INFO.update(state="ready", count=n, built_at=idx["built_at"], error="",
                         patch_coverage=patch_cov,
                         assets=os.path.basename(assets) if assets else "")
            try:
                import applog
                applog.log("字模图集：%d 字 / %.1f MB / %.1fs（补丁字模 %d 字，assets=%s）"
                           % (n, os.path.getsize(atlas_path()) / 1048576.0, time.time() - t0,
                              patch_cov, assets or "-"), "GLYPH")
            except Exception:
                pass
            return _INFO
        except Exception as e:
            _INFO.update(state="error", error=str(e))
            try:
                import applog
                applog.log("字模图集生成失败：%s" % e, "GLYPH")
            except Exception:
                pass
            return _INFO


def ensure_async():
    """启动时后台检查/重建（字体换了要重建）；不阻塞开窗。"""
    def _run():
        try:
            build(False)
        except Exception:
            pass
    t = threading.Thread(target=_run, name="glyph-atlas", daemon=True)
    t.start()
    return t


def status():
    return dict(_INFO)


def read_atlas_bytes():
    try:
        with open(atlas_path(), "rb") as f:
            return f.read()
    except Exception:
        return b""


def read_index_bytes():
    try:
        with open(index_path(), "rb") as f:
            return f.read()
    except Exception:
        return b""
