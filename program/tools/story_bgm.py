# -*- coding: utf-8 -*-
"""BGM 文件的「前奏 + 循环段」规则（原作引擎怎么选文件）。

WA2 的 BGM 有两种形态：
  · `BGM_%03d.OGG`（整首）：直接循环整首；
  · `BGM_%03d_A.OGG`（前奏，只播一遍）+ `BGM_%03d_B.OGG`（循环段，一直循环）。
规则照 `WA2Android/repo/engine/stream_voice.cpp` 的 `music_playlist()`：
先找整首，没有就播 `_a` 当前奏、再循环 `_b`。

以前 `story_works.py` 只拷了 `_A`（几秒的前奏）当整首循环，所以听感是
「一段 BGM 播几秒又从头重新播」（用户 2026-12-03 报）。

对外：
    bgm_files(dir, idx) -> {"plain": path} | {"intro": path, "loop": path} | {}
    fx_value(dir, idx)  -> 剧本 JSON 里 fx.bgm 的值：字符串 / {"i","l"} / None
    fx_key(v)           -> 比较用 key（字典要稳定序列化）
"""
import json
import os


def bgm_files(bgm_dir, idx):
    plain = os.path.join(bgm_dir, "BGM_%03d.OGG" % idx)
    if os.path.isfile(plain):
        return {"plain": plain}
    intro = os.path.join(bgm_dir, "BGM_%03d_A.OGG" % idx)
    loop = os.path.join(bgm_dir, "BGM_%03d_B.OGG" % idx)
    if os.path.isfile(intro):
        # 个别曲子没有 _B：退化成「只循环前奏」，总比不出声好
        return {"intro": intro, "loop": loop if os.path.isfile(loop) else intro}
    return {}


def fx_value(bgm_dir, idx):
    files = bgm_files(bgm_dir, idx)
    if not files:
        return None
    if "plain" in files:
        return "assets/story/bgm/bgm_%03d.ogg" % idx
    return {"i": "assets/story/bgm/bgm_%03d_a.ogg" % idx,
            "l": "assets/story/bgm/bgm_%03d_b.ogg" % idx}


def fx_key(v):
    return "" if v is None else json.dumps(v, sort_keys=True)
