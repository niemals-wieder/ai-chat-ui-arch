# -*- coding: utf-8 -*-
"""电子小说 / SC 剧本的「固定立绘」与「语音模型」表。

电子小说原文没有说话人指令，也没有立绘指令（文字 + 固定背景）。现在说话人是人工
标注出来的（`_decoded/story_speakers/<id>.json`），这里按**作品年代 + 角色**给每个
说话人固定一张解包立绘（`out_char/<前缀><衣服号><变化号>.tga` → webp），不逐句换表情：

    · 同一部作品里，同一个角色永远用同一张立绘（用户说的「立绘固定」）；
    · 换作品才按剧情年代换衣服（高中篇 = 校服/冬装，CODA 篇 = 成年常服）。

立绘前缀 ↔ 角色（用 4000/6001/6101 的 WN 说话人 + 立绘同屏统计核对过）：
    kaz 和纱 · set 雪菜 · har 春希 · tak 武也 · ioo 依绪 · tom 朋 · you 曜子
    koh 小春 · izu 千晶 · mar 麻理 · miy 美代子 · mam 雪菜母亲
    开樱编辑部同事：mat 松冈 · ham 滨田 · suz 铃木 · kiz 木崎（7100 用）
衣服号取自解包 `sprite_index.tsv`（雪菜的衣服号可从角色包 portrait/index.json 直接对应）。

语音：和纱 / 雪菜 / 小春 有 GPT-SoVITS 语音模型，其它名字只显示名字牌、不合成语音
（`VOICE_MODELS`）。

对外：
    cast_sprites(wid, sprite_src) -> {名字: tga 文件名}
    VOICE_MODELS                 有语音模型的名字
    CAST                         作品 → {名字: (前缀, 衣服号)}
"""
import os

# 有 GPT-SoVITS 语音模型的名字（harness 里 characters/<名字>/model.json + voice/）
VOICE_MODELS = ("和纱", "雪菜", "小春")

# 一部作品里每个说话人固定一张立绘。衣服号按剧情年代挑：
#   5000 高一春夏~冬初、5300/5400/7300 高三秋、5200 高三冬 → 高中制服/冬装；
#   5100 大学篇 → CC 常服；7200 CODA（成年）→ 白色高领毛衣；7100 成年打工 → 围裙。
# 春希（主角/玩家）不配立绘（用户 2026-12-03 明确要求；解包里也只有一张成年西装，高中篇会穿帮）。
# 早坂/松川/菜都美/可南子 没有专属立绘（char.pak 里没有），用同校同性的配角立绘占位：
#   早坂 hon018（白高领校服风）、松川 sat018、可南子 aco001、菜都美 say001（都是附中女生制服）。
CAST = {
    "5000": {"和纱": ("kaz", "002"), "雪菜": ("set", "001"),
             "武也": ("tak", "001"), "曜子": ("you", "002"),
             "早坂": ("hon", "018"), "松川": ("sat", "018")},
    "5100": {"雪菜": ("set", "013"), "依绪": ("ioo", "013"), "武也": ("tak", "002"),
             "孝宏": ("oto", "001")},
    "5200": {"和纱": ("kaz", "004"), "雪菜": ("set", "004"),
             "依绪": ("ioo", "013"), "武也": ("tak", "001")},
    "5300": {"和纱": ("kaz", "002"), "雪菜": ("set", "002")},
    "5400": {"和纱": ("kaz", "002"), "雪菜": ("set", "001"), "依绪": ("ioo", "013")},
    "7000": {"雪菜": ("set", "001"), "朋": ("tom", "002"),
             "可南子": ("aco", "001"), "菜都美": ("say", "001")},
    # 7100 小春是成年打工装：用 002（匹配面板里逐句固定的也是 koh002*，别让同场景
    # 非说话者显示成 018 的另一套）
    "7100": {"小春": ("koh", "002"), "松冈": ("mat", "002"), "滨田": ("ham", "002"),
             "铃木": ("suz", "002"), "木崎": ("kiz", "002")},
    "7200": {"和纱": ("kaz", "013")},
    "7300": {"和纱": ("kaz", "002"), "雪菜": ("set", "001"), "武也": ("tak", "001")},
}


def _pick(sprite_src, prefix, code):
    """前缀+衣服号 → 解包里的第一张 tga（变化号最小的那张，当固定立绘）。"""
    pre = (prefix + code).lower()
    if not os.path.isdir(sprite_src):
        return ""
    cands = sorted(f for f in os.listdir(sprite_src)
                   if f.lower().startswith(pre) and f.lower().endswith(".tga"))
    return cands[0] if cands else ""


def cast_sprites(wid, sprite_src):
    """作品 → {说话人: tga 文件名}（只含解包里真有的立绘）。"""
    out = {}
    for name, (prefix, code) in (CAST.get(wid) or {}).items():
        fn = _pick(sprite_src, prefix, code)
        if fn:
            out[name] = fn
    return out


def all_cast_sprites(sprite_src):
    """所有作品用到的 tga 文件名（去重，给 build_assets 转 webp 用）。"""
    files = set()
    for wid in CAST:
        files.update(cast_sprites(wid, sprite_src).values())
    return sorted(files)
