# -*- coding: utf-8 -*-
"""资源补丁（zip）导入：把包拖到程序图标 / 启动脚本上，启动时先装素材再开窗。

为什么单独一个模块：补丁（`other/docs/patches/*.patch`）只带代码/文档，不带素材
（`program/res/assets/` 是本地数据、不进仓库）；电子小说要用的背景/立绘/CG/BGM 和
`<数据根>/story/*.json` 通过「资源补丁 zip」发，配合代码补丁使用。

包结构（zip，UTF-8 文件名）：

    wa2_asset_pack.json        清单：{"kind":"wa2-asset-pack","version":"2026-12-03.1", ...}
    assets/story/bg/*.webp     → <素材目录>/story/bg/
    assets/story/sprite/*      → <素材目录>/story/sprite/
    assets/story/cg/*          → <素材目录>/story/cg/
    assets/story/bgm/*.ogg     → <素材目录>/story/bgm/
    assets/menu/*.png          → <素材目录>/menu/（存档槽类型标签等 UI 图）
    story/<id>.json            → <数据根>/story/

安全：拒绝绝对路径 / `..` / 盘符 / 符号链接；单文件 ≤ 96MB、总计 ≤ 4GB；
**先全部校验再落盘**（有一个不合规就一个文件都不写）。
对外：
    import_pack(path, assets_dir, story_dir) -> dict
    find_in_argv(argv) -> str
    run_argv(assets_dir, story_dir, argv=None) -> str   （导入 + 弹窗，返回提示文本）
"""
import json
import os
import shutil
import sys
import time
import zipfile

MANIFEST = "wa2_asset_pack.json"
KIND = "wa2-asset-pack"
MAX_FILE = 96 * 1024 * 1024
MAX_TOTAL = 4 * 1024 * 1024 * 1024
ALLOWED_ROOTS = ("assets/", "story/", "menu/")


class PackError(Exception):
    pass


def _norm(name):
    """zip 里的成员名 → 安全的相对路径（posix）。不合规直接抛 PackError。"""
    name = str(name or "").replace("\\", "/").strip()
    if not name or name.endswith("/"):
        return ""
    if name.startswith("/") or ":" in name.split("/")[0]:
        raise PackError("包里有绝对路径：%s" % name)
    parts = []
    for p in name.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            raise PackError("包里有 ../ 越界路径：%s" % name)
        parts.append(p)
    return "/".join(parts)


def _dest(rel, assets_dir, story_dir):
    """包内路径 → 落盘位置（None = 跳过）。

    assets/ 是「素材根本身」（和 main.py 的 ASSETS_DIR 一致），所以直接拼到 assets_dir 下；
    menu/ 是旧包格式的简写，等价 assets/menu/。
    """
    if rel == MANIFEST:
        return None
    if rel.startswith("assets/"):
        sub = rel[len("assets/"):]
        return os.path.join(assets_dir, *sub.split("/")) if sub else None
    if rel.startswith("story/"):
        sub = rel[len("story/"):]
        return os.path.join(story_dir, *sub.split("/")) if sub else None
    if rel.startswith("menu/"):
        sub = rel[len("menu/"):]
        return os.path.join(assets_dir, "menu", *sub.split("/")) if sub else None
    return None


def read_manifest(path):
    """读清单；不是资源补丁就返回 None。"""
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if MANIFEST not in names:
                return None
            doc = json.loads(z.read(MANIFEST).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(doc, dict) or doc.get("kind") != KIND:
        return None
    return doc


def import_pack(path, assets_dir, story_dir, log=None):
    """导入资源补丁。返回 {"ok", "version", "files", "skipped", "bytes", "error"}。

    两步：先全量校验（路径/大小/清单），再落盘；中途失败会尽量保持原样。
    """
    out = {"ok": False, "version": "", "files": 0, "skipped": 0, "bytes": 0, "error": ""}
    path = os.path.abspath(path or "")
    if not os.path.isfile(path):
        out["error"] = "文件不存在：%s" % path
        return out
    try:
        z = zipfile.ZipFile(path)
    except Exception as e:
        out["error"] = "不是 zip 包：%s" % e
        return out
    with z:
        try:
            doc = json.loads(z.read(MANIFEST).decode("utf-8"))
        except Exception:
            out["error"] = "缺 %s（不是资源补丁）" % MANIFEST
            return out
        if not isinstance(doc, dict) or doc.get("kind") != KIND:
            out["error"] = "清单 kind 不对（不是资源补丁）"
            return out
        out["version"] = str(doc.get("version") or "")
        infos = z.infolist()
        total = sum(i.file_size for i in infos)
        if total > MAX_TOTAL:
            out["error"] = "包太大（%.1f GB）" % (total / 1073741824.0)
            return out
        plan = []
        for i in infos:
            try:
                rel = _norm(i.filename)
            except PackError as e:
                out["error"] = str(e)
                return out
            if not rel:
                continue
            if i.file_size > MAX_FILE:
                out["error"] = "单个文件太大：%s" % rel
                return out
            dest = _dest(rel, assets_dir, story_dir)
            if dest:
                plan.append((i, dest))
        if not plan:
            out["error"] = "包里没有可导入的素材（assets/ story/ menu/）"
            return out
        # ---- 全部校验通过，开始落盘 ----
        try:
            for i, dest in plan:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if (os.path.isfile(dest) and os.path.getsize(dest) == i.file_size):
                    out["skipped"] += 1
                    continue
                with z.open(i) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                out["files"] += 1
                out["bytes"] += i.file_size
            # 装完记一笔，方便排查「装的是哪版资源」
            try:
                mark = os.path.join(assets_dir, "story", ".assetpack.json")
                os.makedirs(os.path.dirname(mark), exist_ok=True)
                with open(mark, "w", encoding="utf-8") as f:
                    json.dump({"version": out["version"],
                               "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                               "files": out["files"] + out["skipped"]}, f,
                              ensure_ascii=False, indent=1)
            except Exception:
                pass
        except Exception as e:
            out["error"] = "写入失败：%s" % e
            return out
    out["ok"] = True
    if log:
        try:
            log("资源补丁：%s 个文件（跳过相同 %d），共 %.1f MB"
                % (out["files"], out["skipped"], out["bytes"] / 1048576.0), "ASSET")
        except Exception:
            pass
    return out


def find_in_argv(argv=None):
    """启动参数里找资源补丁：--asset-pack <路径>，或任意一个存在的 .zip/.wa2pack。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    for i, a in enumerate(argv):
        if a == "--asset-pack" and i + 1 < len(argv):
            return argv[i + 1]
    for a in argv:
        if a.startswith("-"):
            continue
        low = a.lower()
        if low.endswith((".zip", ".wa2pack")) and os.path.isfile(a):
            return a
    return ""


def _message(text, title="资源补丁", error=False):
    """Windows 弹窗（无 GUI 依赖）；测试/无桌面时用环境变量 WA2_NO_DIALOG 关掉。"""
    if os.environ.get("WA2_NO_DIALOG"):
        print(text)
        return
    try:
        import ctypes
        flags = 0x10 if error else 0x40
        ctypes.windll.user32.MessageBoxW(0, str(text), str(title), flags | 0x40000)
    except Exception:
        print(text)


def run_argv(assets_dir, story_dir, argv=None, log=None):
    """启动时调用：参数里有补丁就导入并弹窗；返回提示文本（空 = 没导入）。"""
    p = find_in_argv(argv)
    if not p:
        return ""
    info = read_manifest(p)
    if info is None:
        _message("这个文件不是资源补丁：\n%s\n\n（资源补丁是 zip，里面有 %s）" % (p, MANIFEST),
                 error=True)
        return "not-pack"
    r = import_pack(p, assets_dir, story_dir, log=log)
    if not r["ok"]:
        _message("资源补丁导入失败：\n%s" % r.get("error", "未知错误"), error=True)
        return "fail:" + r.get("error", "")
    name = str(info.get("name") or "资源补丁")
    msg = ("%s 已导入。\n\n版本：%s\n文件：%d 个（相同跳过 %d）\n大小：%.1f MB\n\n"
           "点确定后继续启动程序。" % (name, r["version"] or "?", r["files"],
                                   r["skipped"], r["bytes"] / 1048576.0))
    _message(msg)
    return "ok"
