# -*- coding: utf-8 -*-
"""字模图集自测：索引/图集/字符覆盖/体积。

    cd program
    .\\build_env\\venv\\Scripts\\python.exe tools\\test_glyph_atlas.py

图集不存在时会构建一次（约几秒），然后校验：
  1. 构建状态 ready
  2. 索引 count == chars 长度，字符不重复
  3. 图集 PNG 尺寸 = 64 列 × 32px，行数按 count 算
  4. ASCII / 假名 / 常用字 / 标点都在
  5. 当前存档里的字覆盖率 ≥ 99.9%
  6. 图集体积 < 10 MB（5000 字上限的量级）
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import glyph_atlas as GA  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:220]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def save_chars():
    """当前角色所有存档里出现过的字（用来验覆盖率）"""
    chars = set()
    try:
        import datadir
        root = os.path.join(datadir.root(), "characters")
        for dirpath, _d, files in os.walk(root):
            if "sessions" not in dirpath:
                continue
            for fn in files:
                if not fn.endswith(".json"):
                    continue
                try:
                    d = json.load(open(os.path.join(dirpath, fn), encoding="utf-8"))
                except Exception:
                    continue
                for m in d.get("messages") or []:
                    if not isinstance(m, dict):
                        continue
                    for k in ("zh", "content", "ja", "act"):
                        chars.update(m.get(k) or "")
    except Exception as e:
        print("  （读存档失败，跳过覆盖率：%s）" % e)
    return set(c for c in chars if c and not c.isspace())


def main():
    info = GA.build(False)
    check("图集构建成功", info.get("state") == "ready", info)
    idx_path, atlas_path = GA.index_path(), GA.atlas_path()
    check("索引文件在", os.path.isfile(idx_path), idx_path)
    check("图集文件在", os.path.isfile(atlas_path), atlas_path)
    if not (os.path.isfile(idx_path) and os.path.isfile(atlas_path)):
        print("失败：文件不存在"); return 1

    idx = json.load(open(idx_path, encoding="utf-8"))
    chars = idx.get("chars") or []
    n = int(idx.get("count") or 0)
    check("count == chars 长度", n == len(chars), (n, len(chars)))
    check("字符不重复", len(set(chars)) == len(chars), len(chars) - len(set(chars)))
    check("字符数在 2000~5000", 2000 <= n <= 5000, n)
    check("格子 32px / 64 列", idx.get("cell") == 32 and idx.get("cols") == 64, idx.get("cell"))

    from PIL import Image
    with Image.open(atlas_path) as im:
        w, h = im.size
    rows = (n + 63) // 64
    check("图集尺寸 = 64*32 × ceil(n/64)*32", w == 64 * 32 and h == rows * 32, (w, h, rows))

    have = set(chars)
    must = "AaZz09的是一我，。！？「」あアイウ"
    missing_must = [c for c in must if c not in have]
    check("ASCII / 常用字 / 假名 / 标点都在", not missing_must, missing_must)

    sc = save_chars()
    if sc:
        miss = [c for c in sc if c not in have]
        cov = 1.0 - len(miss) / max(1, len(sc))
        check("存档用字覆盖 ≥ 99.9%%（缺 %d 个）" % len(miss), cov >= 0.999, "%.4f" % cov)
        if miss:
            print("     缺字样例:", "".join(miss[:30]))

    mb = os.path.getsize(atlas_path) / 1048576.0
    check("图集 < 10 MB", mb < 10, "%.1f MB" % mb)
    check("索引 < 200 KB", os.path.getsize(idx_path) < 200 * 1024,
          os.path.getsize(idx_path))

    # ---- 字形来源：必须用运行时 assets 里的补丁字模（subfont.tga），不是纯雅黑 ----
    check("索引带补丁字模签名（version>=2）",
          int(idx.get("version") or 0) >= 2 and "patch_sig" in idx,
          (idx.get("version"), "patch_sig" in idx))
    assets, patch_cov, _sig = GA._prepare_patch()
    check("索引 patch_coverage 与当前运行时 assets 一致",
          int(idx.get("patch_coverage") or 0) == patch_cov,
          (idx.get("patch_coverage"), patch_cov))
    if patch_cov > 0:
        import sub_render as SR
        import json as _json
        from PIL import Image as _Image, ImageChops as _IC
        atlas_img = _Image.open(atlas_path).convert("RGBA")
        pick = "和" if "和" in have else next(iter(SR._CHARMAP))
        i = chars.index(pick)
        cell = atlas_img.crop(((i % 64) * 32, (i // 64) * 32,
                               (i % 64) * 32 + 32, (i // 64) * 32 + 32))
        src, ci = SR._CHARMAP[pick]
        aimg, cols = SR._ATLASES[src]
        patch_cell = SR._cell(ci, cols, aimg)
        a_diff = max(_IC.difference(cell.split()[3], patch_cell.split()[3]).getdata())
        # 完全透明像素的 RGB 无意义（alpha 合成后会清零），只比可见像素的 RGB
        rgb = _IC.difference(cell.convert("RGB"), patch_cell.convert("RGB")).convert("L")
        pa = patch_cell.split()[3]
        vis = max((rgb.getpixel((x, y)) for y in range(32) for x in range(32)
                   if pa.getpixel((x, y)) > 0), default=0)
        check("图集格子来自补丁字模（alpha/RGB 逐像素一致）",
              a_diff == 0 and vis == 0, (pick, a_diff, vis))
    else:
        check("（没有找到 assets/subfont.tga，字形来源检查跳过）", True)

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
