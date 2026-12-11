# -*- coding: utf-8 -*-
"""剧本说话人：解码名字 → 界面中文名 + 人工标注文件读取。

电子小说原文是散文、剧本里没有 W/WN 说话人指令，所以「这一句是谁说的」只能人工标注：
`_decoded/story_speakers/<id>.json` = {"work": id, "speakers": {"<行号>": "和纱", ...}}
（本机数据、不进仓库；story_works.py 生成剧本时套用）。
"""
import io
import json
import os

SPEAKER_DIR = os.environ.get("WA2_STORY_SPEAKERS") or ""

# 日文名字 → 我们界面用的中文名（WA2 的 32 个说话人里出现过的）
NAME_MAP = {
    "かずさ": "和纱", "和纱": "和纱", "雪菜": "雪菜", "春希": "春希",
    "雪菜の母": "雪菜母亲", "依緒": "依绪", "松岡": "松冈", "鈴木": "铃木",
    "飯塚": "饭塚", "孝宏": "孝宏", "美代子": "美代子", "曜子": "曜子",
    "千晶": "千晶", "麻理": "麻理", "小春": "小春", "朋": "朋", "武也": "武也",
    "デュプレ": "杜普雷", "ガイウス": "盖乌斯", "クレオン": "克雷翁",
    "レクトール": "雷克托", "ミルディン": "米尔丁", "ピル": "皮尔",
}
# 认识的人名（电子小说解码时偶尔会把「———」「晚安」这种文本行误当成名字，
# 有说话人标注的作品只信这些名字，其它当没名字）
KNOWN_SPEAKERS = set(NAME_MAP.values()) | {"雪菜母亲", "可南子", "菜都美", "早坂", "松川"}


def speaker_of(spk):
    """说话人显示名：统一成界面用的中文名（认不出的保留原名）"""
    spk = (spk or "").strip()
    return NAME_MAP.get(spk, spk)


def has_kana(s):
    """有假名才值得合成日语语音（纯汉字/中文的句子念出来是错的）"""
    for ch in s or "":
        if "\u3040" <= ch <= "\u30ff":
            return True
    return False


def load_speakers(wid, speaker_dir=None):
    """人工标注的说话人：{行号(str): 名字}。没有标注文件就返回空表。"""
    base = speaker_dir or SPEAKER_DIR
    if not base:
        return {}
    p = os.path.join(base, wid + ".json")
    if not os.path.isfile(p):
        return {}
    try:
        doc = json.load(io.open(p, encoding="utf-8"))
    except Exception:
        return {}
    return doc.get("speakers") or {}
