# -*- coding: utf-8 -*-
"""打包版（绿色版）首次启动的内容清理。

按打包/导出规则（见 program/tools/pack_assets.py、program/src/char_pack.py）
清理旧版本安装里残留的、不再随包分发的素材：语音参考目录、立绘套装、提示词段落。
只在打包版执行（`sys.frozen` 或 `WA2_PORTABLE=1`），本机开发环境不触发；
每个版本跑一次，写 `.pack_clean.json` 标记，幂等。
"""
import io
import json
import os
import re
import shutil
import sys
import time

# 私有素材判定：具体名单只在本机扩展包里（项目外 pack_private.py）；
# 公开仓库不带名单，clone 下来这些过滤规则为空集，不影响普通打包。
PRIVATE_VOICE_DIRS = set()
PRIVATE_PORTRAIT_MARKS = ()
PRIVATE_PROMPT_SECTIONS = ()
PRIVATE_PROMPT_KEYS = ()


def load_private_rules():
    """从项目外的本地扩展包读私有素材名单；没有扩展包就保持空集。"""
    global PRIVATE_VOICE_DIRS, PRIVATE_PORTRAIT_MARKS
    global PRIVATE_PROMPT_SECTIONS, PRIVATE_PROMPT_KEYS
    try:
        import extra_features
        m = extra_features.load("pack_private")
    except Exception:
        m = None
    if m is None:
        return False
    PRIVATE_VOICE_DIRS = set(getattr(m, "PRIVATE_VOICE_DIRS", ()) or ())
    PRIVATE_PORTRAIT_MARKS = tuple(getattr(m, "PRIVATE_PORTRAIT_MARKS", ()) or ())
    PRIVATE_PROMPT_SECTIONS = tuple(getattr(m, "PRIVATE_PROMPT_SECTIONS", ()) or ())
    PRIVATE_PROMPT_KEYS = tuple(getattr(m, "PRIVATE_PROMPT_KEYS", ()) or ())
    return True


load_private_rules()

MARKER = ".pack_clean.json"


def _log(msg):
    try:
        import applog
        applog.log(msg, "PACKCLN")
    except Exception:
        try:
            print("[PACKCLN] " + msg, flush=True)
        except Exception:
            pass


def _version():
    try:
        import version
        return str(version.VERSION)
    except Exception:
        return ""


def is_excluded_dir(rel):
    """角色内相对路径（/ 分隔）是不是 私有目录：voice 下的类别 / portrait 下的私有套装。"""
    parts = [p for p in str(rel or "").replace("\\", "/").split("/") if p]
    if not parts:
        return False
    name = parts[-1]
    parents = set(parts[:-1])
    if "voice" in parents and name in PRIVATE_VOICE_DIRS:
        return True
    if "portrait" in parents and any(m in name for m in PRIVATE_PORTRAIT_MARKS):
        return True
    return False


def _clean_prompt_text(text):
    """删掉 相关段落和露骨句；返回 (新文本, 删了几行)。"""
    lines = text.splitlines(True)
    out = []
    removed = 0
    skipping = False
    for line in lines:
        stripped = line.strip()
        if skipping:
            # 段落以「下一行是【新标题】」结束（标题行本身保留）
            if stripped.startswith("【"):
                skipping = False
            else:
                removed += 1
                continue
        if stripped.startswith("【") and any(s in stripped for s in PRIVATE_PROMPT_SECTIONS):
            skipping = True
            removed += 1
            continue
        if any(k in stripped for k in PRIVATE_PROMPT_KEYS):
            removed += 1
            continue
        out.append(line)
    return "".join(out), removed


# 给 char_pack / pack_assets 用的公开别名
clean_prompt_text = _clean_prompt_text


def _clean_prompt_dir(pdir, dry=False):
    changed = 0
    removed = 0
    if not os.path.isdir(pdir):
        return changed, removed
    for fn in sorted(os.listdir(pdir)):
        if not fn.endswith(".txt"):
            continue
        p = os.path.join(pdir, fn)
        try:
            text = io.open(p, encoding="utf-8").read()
        except Exception:
            continue
        new, n = _clean_prompt_text(text)
        if not n or new == text:
            continue
        removed += n
        changed += 1
        if dry:
            continue
        bak = p + ".sfw_bak"
        try:
            if not os.path.exists(bak):
                shutil.copy2(p, bak)
            io.open(p, "w", encoding="utf-8", newline="").write(new)
        except Exception as e:
            _log("清理提示词失败 %s：%s" % (p, e))
    return changed, removed


def clean_character(cdir, dry=False):
    """清理一个角色文件夹，返回统计。"""
    stat = {"voice_dirs": 0, "portrait_dirs": 0, "prompt_files": 0, "prompt_lines": 0}
    vdir = os.path.join(cdir, "voice")
    if os.path.isdir(vdir):
        for name in sorted(os.listdir(vdir)):
            p = os.path.join(vdir, name)
            if not os.path.isdir(p) or name not in PRIVATE_VOICE_DIRS:
                continue
            n = len([x for x in os.listdir(p) if x.lower().endswith((".wav", ".mp3", ".flac", ".ogg"))])
            stat["voice_dirs"] += 1
            if not dry:
                shutil.rmtree(p, ignore_errors=True)
            _log("删除语音参考目录 %s（%d 条）" % (os.path.join("voice", name), n))
    pdir = os.path.join(cdir, "portrait")
    if os.path.isdir(pdir):
        for name in sorted(os.listdir(pdir)):
            p = os.path.join(pdir, name)
            if not os.path.isdir(p) or not any(m in name for m in PRIVATE_PORTRAIT_MARKS):
                continue
            stat["portrait_dirs"] += 1
            if not dry:
                shutil.rmtree(p, ignore_errors=True)
            _log("删除立绘套装 %s" % os.path.join("portrait", name))
    changed, removed = _clean_prompt_dir(os.path.join(cdir, "prompt"), dry=dry)
    stat["prompt_files"] = changed
    stat["prompt_lines"] = removed
    if changed:
        _log("提示词清理：%s（%d 个文件，%d 行）" % (cdir, changed, removed))
    return stat


def clean_all(dry=False):
    """清理 characters/ 下所有角色。"""
    import characters
    total = {"chars": 0, "voice_dirs": 0, "portrait_dirs": 0, "prompt_files": 0, "prompt_lines": 0}
    try:
        names = sorted(os.listdir(characters.root()))
    except OSError:
        return total
    for cid in names:
        cdir = os.path.join(characters.root(), cid)
        if not os.path.isdir(cdir):
            continue
        try:
            st = clean_character(cdir, dry=dry)
        except Exception as e:
            _log("清理角色 %s 失败：%s" % (cid, e))
            continue
        if st["voice_dirs"] or st["portrait_dirs"] or st["prompt_files"]:
            total["chars"] += 1
        for k in ("voice_dirs", "portrait_dirs", "prompt_files", "prompt_lines"):
            total[k] += st[k]
    return total


def _is_packaged():
    if os.environ.get("WA2_PORTABLE") == "1":
        return True
    try:
        return bool(getattr(sys, "frozen", False))
    except Exception:
        return False


def _marker_path():
    try:
        import datadir
        return os.path.join(datadir.root(), MARKER)
    except Exception:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), MARKER)


def run_once(force=False):
    """打包版启动时调用：每个版本跑一次。返回统计；本机开发环境什么都不做。"""
    if not _is_packaged() and not force:
        return {}
    marker = _marker_path()
    ver = _version()
    try:
        if os.path.isfile(marker):
            with io.open(marker, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and str(d.get("version")) == ver:
                return {}
    except Exception:
        pass
    t0 = time.time()
    stat = clean_all()
    stat["version"] = ver
    stat["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        io.open(marker, "w", encoding="utf-8").write(
            json.dumps(stat, ensure_ascii=False, indent=1))
    except Exception:
        pass
    _log("私有内容清理完成 v%s：角色 %d 个 / 语音目录 %d / 立绘 %d / 提示词 %d 文件 %d 行（%.1fs）"
         % (ver, stat.get("chars", 0), stat.get("voice_dirs", 0), stat.get("portrait_dirs", 0),
            stat.get("prompt_files", 0), stat.get("prompt_lines", 0), time.time() - t0))
    return stat
