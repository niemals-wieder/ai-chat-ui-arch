# -*- coding: utf-8 -*-
"""把解包剧本导入成「固定式隐藏存档」（P0 试点）。

用法：
    python tools/story_import.py 4006            # 导入一部
    python tools/story_import.py 4006 4004 6002  # 导入多部
    python tools/story_import.py --list          # 看已导入的

剧本源目录：环境变量 `WA2_STORY_SRC`（默认 <repo>/other/dev/game_pak/gh/scripts）。
生成物在数据根 `<data>/story/<id>.json`（本机数据，不入库）。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PROGRAM, "src"))

import story_play  # noqa: E402


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--list":
        for it in story_play.list_stories():
            print("  %-8s %4d 句（有语音 %d）" % (it["id"], it["lines"], it["voice_lines"]))
        return 0
    print("剧本源：%s" % story_play.SRC_DIR)
    print("导出到：%s" % story_play.STORY_DIR)
    for sid in argv:
        try:
            r = story_play.build(sid)
        except Exception as e:
            print("  %-8s 失败：%s: %s" % (sid, type(e).__name__, e))
            continue
        print("  %-8s %4d 句（中译 %d 句 / 有语音 %d 句）"
              % (sid, r["messages"], r["with_zh"], r["voice_lines"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
