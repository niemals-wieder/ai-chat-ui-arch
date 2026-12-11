# -*- coding: utf-8 -*-
"""资源补丁导入自测（assetpack.py）：清单校验 / 路径安全 / 落盘映射 / 跳过相同 / 拖拽参数。"""
import io
import json
import os
import shutil
import sys
import tempfile
import zipfile

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
sys.path.insert(0, SRC)

import assetpack as AP  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:200]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def make_zip(path, entries, manifest=None):
    with zipfile.ZipFile(path, "w") as z:
        if manifest is not None:
            z.writestr(AP.MANIFEST, json.dumps(manifest, ensure_ascii=False))
        for name, data in entries.items():
            z.writestr(name, data)


def main():
    tmp = tempfile.mkdtemp(prefix="wa2_assetpack_")
    assets = os.path.join(tmp, "assets")
    story = os.path.join(tmp, "story")
    os.makedirs(assets, exist_ok=True)
    os.makedirs(story, exist_ok=True)
    good_manifest = {"kind": AP.KIND, "version": "2026-12-03.1", "name": "test"}

    # ---------- 1) 正常导入 ----------
    print("[1] 正常导入：assets/ 进素材目录、story/ 进数据根、menu/ 进 assets/menu")
    p1 = os.path.join(tmp, "ok.zip")
    make_zip(p1, {
        "assets/story/bg/b100400.webp": b"BG1",
        "assets/story/sprite/kaz002101.webp": b"SPR",
        "assets/menu/novel.png": b"PNG",
        "story/7300.json": b'{"x":1}',
        "安装说明.txt": b"hello",
    }, good_manifest)
    r = AP.import_pack(p1, assets, story)
    check("导入成功", r["ok"] is True, r)
    check("版本号读出来", r["version"] == "2026-12-03.1", r)
    check("写了 4 个文件（说明文本不算）", r["files"] == 4, r)
    check("背景落到 assets/story/bg",
          os.path.isfile(os.path.join(assets, "story", "bg", "b100400.webp")))
    check("立绘落到 assets/story/sprite",
          os.path.isfile(os.path.join(assets, "story", "sprite", "kaz002101.webp")))
    check("菜单图落到 assets/menu", os.path.isfile(os.path.join(assets, "menu", "novel.png")))
    check("剧本落到数据根 story/", os.path.isfile(os.path.join(story, "7300.json")))
    check("装了标记文件", os.path.isfile(os.path.join(assets, "story", ".assetpack.json")))

    # ---------- 2) 重复导入：相同大小跳过 ----------
    print("[2] 重复导入：大小相同就跳过，不重写")
    r = AP.import_pack(p1, assets, story)
    check("第二次导入成功", r["ok"] is True, r)
    check("全部跳过", r["files"] == 0 and r["skipped"] == 4, r)

    # ---------- 3) 路径安全 ----------
    print("[3] 路径安全：../ 越界 / 绝对路径 一律拒绝，且一个文件都不写")
    bad = os.path.join(tmp, "bad.zip")
    make_zip(bad, {"assets/../../evil.txt": b"x"}, good_manifest)
    r = AP.import_pack(bad, assets, story)
    check("越界包导入失败", r["ok"] is False, r)
    check("没有写出越界文件", not os.path.isfile(os.path.join(tmp, "evil.txt")))
    bad2 = os.path.join(tmp, "bad2.zip")
    make_zip(bad2, {"assets/story/bg/ok.webp": b"1", "assets/../../evil2.txt": b"x"}, good_manifest)
    r = AP.import_pack(bad2, assets, story)
    check("越界包整体失败（先校验后落盘）", r["ok"] is False, r)
    check("同包里的合法文件也没写", not os.path.isfile(os.path.join(assets, "story", "bg", "ok.webp")))

    # ---------- 4) 不是资源补丁 ----------
    print("[4] 不是资源补丁：给普通 zip 要报错")
    plain = os.path.join(tmp, "plain.zip")
    make_zip(plain, {"a.txt": b"1"})
    check("普通 zip 读清单为 None", AP.read_manifest(plain) is None)
    r = AP.import_pack(plain, assets, story)
    check("普通 zip 导入失败", r["ok"] is False, r)
    wrong = os.path.join(tmp, "wrong.zip")
    make_zip(wrong, {"a.txt": b"1"}, {"kind": "something-else"})
    r = AP.import_pack(wrong, assets, story)
    check("kind 不对失败", r["ok"] is False, r)

    # ---------- 5) 空包 / 没有可导入路径 ----------
    print("[5] 空包 / 只有不允许的路径")
    empty = os.path.join(tmp, "empty.zip")
    make_zip(empty, {"readme.txt": b"1"}, good_manifest)
    r = AP.import_pack(empty, assets, story)
    check("没有 assets/story/menu 时报错", r["ok"] is False, r)

    # ---------- 6) 拖拽参数识别 ----------
    print("[6] 启动参数识别（--asset-pack / 直接拖 zip）")
    check("--asset-pack 形式", AP.find_in_argv(["--asset-pack", p1]) == p1)
    check("直接拖 zip 形式", AP.find_in_argv([p1]) == p1)
    check("其它参数不误判", AP.find_in_argv(["--serve-only", "--port", "8791"]) == "")

    # ---------- 7) 非补丁文件：run_argv 不崩（弹窗用环境变量关掉） ----------
    print("[7] run_argv：非补丁文件只提示、不抛异常")
    os.environ["WA2_NO_DIALOG"] = "1"
    try:
        rr = AP.run_argv(assets, story, [plain])
        check("返回 not-pack", rr == "not-pack", rr)
        rr = AP.run_argv(assets, story, [p1.replace("ok.zip", "ok.zip")])
        check("补丁返回 ok", rr == "ok", rr)
        rr = AP.run_argv(assets, story, [])
        check("没参数返回空", rr == "", rr)
    finally:
        os.environ.pop("WA2_NO_DIALOG", None)

    shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), " / ".join(FAILS)))
        return 1
    print("全部通过（%d 项）" % (7 + 16))
    return 0


if __name__ == "__main__":
    sys.exit(main())
