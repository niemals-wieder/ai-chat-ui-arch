# -*- coding: utf-8 -*-
"""生成逐字字模图集（<数据根>/cache/glyphs/）。

    cd program
    python tools/build_glyph_atlas.py            # 需要时生成（版本/字体没变就复用）
    python tools/build_glyph_atlas.py --force    # 强制重建
    python tools/build_glyph_atlas.py --chars    # 只看字符集大小/前 80 个字
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import glyph_atlas as GA  # noqa: E402


def main():
    if "--chars" in sys.argv:
        chars, freq = GA.charset()
        print("字符集大小:", len(chars))
        print("前 80 个:", "".join(chars[:80]))
        print("必须字:", len(GA._MUST))
        return 0
    info = GA.build("--force" in sys.argv)
    print(json.dumps(info, ensure_ascii=False))
    print("图集:", GA.atlas_path(), "索引:", GA.index_path())
    print("补丁字模来源:", info.get("assets") or "(没找到 assets/subfont.tga，纯雅黑)",
          "覆盖", info.get("patch_coverage", 0), "字")
    for p in (GA.atlas_path(), GA.index_path()):
        if os.path.isfile(p):
            print("  %s  %.1f KB" % (os.path.basename(p), os.path.getsize(p) / 1024.0))
    return 0 if info.get("state") == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
