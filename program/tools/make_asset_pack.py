# -*- coding: utf-8 -*-
"""打包「资源补丁」zip（配合代码补丁用）：把电子小说用到的素材 + 剧本数据打成一个包。

为什么有这个东西：`other/docs/patches/*.patch` 只带代码/文档，`program/res/assets/` 是本地素材、
不进仓库。资源补丁单独发，用户把它**拖到程序图标 /`启动程序.bat` 上**，启动时自动导入
（`program/src/assetpack.py`）。

包含：
    assets/story/bg/*.webp        电子小说背景
    assets/story/sprite/*.webp    电子小说立绘
    assets/story/cg/*.webp        事件 CG
    assets/story/bgm/*.ogg        BGM
    assets/story/voice/<id>/*.wav  匹配面板固定的逐句语音
    assets/menu/*.png             特别模式/存档类型标签用的 UI 字图（T0100 裁的）
    story/<id>.json               逐句剧本数据（<数据根>/story/ 那份）

用法：
    python tools/make_asset_pack.py                 # 用当前 version.json 打
    python tools/make_asset_pack.py --out X.zip     # 指定输出
    python tools/make_asset_pack.py --no-bgm        # 不打 BGM（体积小很多）
产物默认放 `release/patches/资源补丁_<版本>_<时间>.zip`（仓库根目录的 release，不在 program 下）。
"""
import argparse
import io
import json
import os
import sys
import time
import zipfile

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.dirname(HERE)
REPO = os.path.dirname(PROGRAM)
RES = os.path.join(PROGRAM, "res", "assets")
RELEASE = os.path.join(REPO, "release", "patches")

MANIFEST = "wa2_asset_pack.json"
KIND = "wa2-asset-pack"


def read_version():
    try:
        d = json.load(io.open(os.path.join(REPO, "version.json"), encoding="utf-8"))
        return str(d.get("version") or "0")
    except Exception:
        return "0"


def data_root():
    """和程序一致的数据根（dev = program/build_env；打包版另算）"""
    env = (os.environ.get("WA2_DATA") or "").strip()
    if env:
        return os.path.abspath(env)
    return os.path.join(PROGRAM, "build_env")


def add_dir(z, src_dir, arc_root, files, kinds=None):
    """把一个目录塞进 zip（保持相对结构），返回条目数。"""
    n = 0
    if not os.path.isdir(src_dir):
        return 0
    for dp, _dn, fs in os.walk(src_dir):
        for f in sorted(fs):
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, src_dir).replace("\\", "/")
            arc = arc_root + "/" + rel
            files[arc] = p
            n += 1
    return n


def build(out_path="", no_bgm=False):
    version = read_version()
    files = {}          # zip 内路径 → 本地路径

    for sub in ("bg", "sprite", "cg"):
        add_dir(None, os.path.join(RES, "story", sub), "assets/story/" + sub, files)
    if not no_bgm:
        add_dir(None, os.path.join(RES, "story", "bgm"), "assets/story/bgm", files)
    # 匹配面板固定下来的逐句语音（以后回放不再走 TTS，所以必须随资源补丁分发）
    add_dir(None, os.path.join(RES, "story", "voice"), "assets/story/voice", files)
    add_dir(None, os.path.join(RES, "menu"), "assets/menu", files)

    story_dir = os.path.join(data_root(), "story")
    story_n = 0
    if os.path.isdir(story_dir):
        for f in sorted(os.listdir(story_dir)):
            if f.endswith(".json"):
                files["story/" + f] = os.path.join(story_dir, f)
                story_n += 1

    if not files:
        print("没有素材可打：%s 和 %s 都是空的" % (RES, story_dir))
        return None

    if not out_path:
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
        os.makedirs(RELEASE, exist_ok=True)
        out_path = os.path.join(RELEASE, "资源补丁_%s_%s.zip" % (version, stamp))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    manifest = {
        "kind": KIND,
        "version": version,
        "name": "电子小说资源补丁",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "files": len(files),
        "note": "拖到程序图标 / 启动程序.bat 上即可导入；导入后电子小说才有背景/立绘/CG/BGM/剧本。",
    }
    total_raw = 0
    t0 = time.time()
    # webp/ogg/png 已经压缩过，用 store 免得多花时间；json 用 deflate
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        z.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
        for arc, p in sorted(files.items()):
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            total_raw += size
            comp = zipfile.ZIP_DEFLATED if arc.lower().endswith(".json") else zipfile.ZIP_STORED
            z.write(p, arc, compress_type=comp)
        # 拖拽说明（给不看文档的人）
        readme = ("把本 zip 文件直接用鼠标拖到程序图标（或 启动程序.bat）上松手：\n"
                  "程序会先导入资源补丁、弹窗提示，然后照常启动。\n\n"
                  "包含：电子小说背景 / 立绘 / 事件 CG / BGM / 逐句剧本数据。\n"
                  "版本：%s\n" % version)
        z.writestr("安装说明.txt", readme.encode("utf-8"))

    out_size = os.path.getsize(out_path)
    print("资源补丁：%s" % out_path)
    print("  版本 %s · %d 个文件（剧本 %d 部）" % (version, len(files), story_n))
    print("  原始 %.1f MB → zip %.1f MB，用时 %.1fs"
          % (total_raw / 1048576.0, out_size / 1048576.0, time.time() - t0))
    return out_path


def main(argv=None):
    ap = argparse.ArgumentParser(description="打包电子小说资源补丁（zip）")
    ap.add_argument("--out", default="", help="输出 zip 路径（默认 release/patches/资源补丁_<版本>_<时间>.zip）")
    ap.add_argument("--no-bgm", action="store_true", help="不打 BGM（体积小很多）")
    a = ap.parse_args(argv)
    return 0 if build(a.out, a.no_bgm) else 1


if __name__ == "__main__":
    sys.exit(main())
