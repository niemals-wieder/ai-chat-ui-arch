# -*- coding: utf-8 -*-
"""电子小说逐句情绪标注：给要配音的台词行（带 ja/cid）按上下文标 emo。

为什么需要：剧本回放数据 `story/<id>.json` 里每条 message 原来都是 `emo="calm"`，
播放器重演时把 emo 原样带给 /api/tts → TTS 永远拿 calm 参考音频，整部作品听起来
「没有感情、没有抑扬顿挫」。这里用纯本地、确定性的规则按上下文重新标一遍：
本句中文/日文、说话人（和纱/雪菜语气不同）、前后各 1~2 句（旁白场景底色、
下一句是否打断）、标点、关键词，并对同一说话人的连续短句做「情绪粘性」。

约束：
  · 标签必须是后端 tts_client 认识的（calm/soft/毒舌/撒娇/哭腔/调侃吐槽/问句/
    沉重/紧张/激动/委屈巴巴/自怨自艾/故作轻松）；
  · 雪菜只有 calm/soft/哭腔/撒娇/毒舌/调侃吐槽/问句 这 7 个参考目录，标到她
    没有目录的情绪会随机借参考、反而更平 —— 所以按 cid 限制词表，缺的情绪
    就近映射（沉重/自怨自艾/委屈巴巴→哭腔，紧张→问句或 soft，激动→毒舌/调侃吐槽）；
  · 旁白 / 没有配音的行保持 calm（只有配音行会用到 emo）；
  · 同输入同输出，不用随机、不联网。

用法（在 program/ 下）：
    python tools/story_emotion.py                 # 处理数据根下 story/*.json（原地写回）
    python tools/story_emotion.py --dry-run       # 只统计不写文件
    python tools/story_emotion.py --report        # 处理并打印每部作品的情绪分布
    python tools/story_emotion.py --sample 20     # 处理并打印 20 条抽样（含上下文）
    python tools/story_emotion.py 5000 5100       # 只处理指定作品
    python tools/story_emotion.py --dir <目录>    # 指定 story 目录（默认 <数据根>/story）
"""
import argparse
import io
import json
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import datadir  # noqa: E402

STORY_DIR = datadir.sub("story")

DEFAULT_EMOTION = "calm"

# 和纱 voice/ 目录齐全；顺序也用于平票时的取舍（靠前优先）
ALL_EMOTIONS = ("calm", "soft", "问句", "哭腔", "沉重", "紧张", "激动",
                "毒舌", "调侃吐槽", "撒娇", "委屈巴巴", "自怨自艾", "故作轻松")
ALLOWED = {
    "和纱": ALL_EMOTIONS,
    "雪菜": ("calm", "soft", "哭腔", "撒娇", "毒舌", "调侃吐槽", "问句"),
}
UNKNOWN_ALLOWED = ALLOWED["雪菜"]          # 不认识的 cid：用两个角色都有的安全词表
# 说话人先验：只加一点点，用来避免「没有明显证据就一律 calm」
SPEAKER_PRIOR = {
    "和纱": {"毒舌": 0.2, "调侃吐槽": 0.12},
    "雪菜": {"soft": 0.12, "哭腔": 0.1},
}

# 关键词 → (情绪, 权重)。同一句命中多个只叠加，最后取分最高；权重是手工调出来的：
# 单字/高频词轻一点，明确的态度词重一点。
KEYWORDS = {
    # ---- 毒舌：和纱的嘴硬、嫌弃、不耐烦
    "真烦": ("毒舌", 1.2), "烦人": ("毒舌", 1.1), "很烦": ("毒舌", 1.0),
    "烦": ("毒舌", 0.45), "讨厌": ("毒舌", 1.0), "笨蛋": ("毒舌", 1.2),
    "白痴": ("毒舌", 1.2), "蠢": ("毒舌", 0.9), "恶心": ("毒舌", 1.0),
    "无聊": ("毒舌", 0.6), "啰嗦": ("毒舌", 0.8), "吵死": ("毒舌", 1.1),
    "吵": ("毒舌", 0.4), "闭嘴": ("毒舌", 1.3), "住口": ("毒舌", 1.1),
    "住手": ("毒舌", 0.9), "不要碰": ("毒舌", 1.2), "别碰": ("毒舌", 1.1),
    "滚": ("毒舌", 1.2), "够了": ("毒舌", 1.0), "少来": ("毒舌", 1.0),
    "开什么玩笑": ("毒舌", 1.2), "别开玩笑": ("毒舌", 1.0),
    "厚脸皮": ("毒舌", 1.2), "真烂": ("毒舌", 1.2), "差劲": ("毒舌", 1.2),
    "火大": ("毒舌", 1.1), "气死": ("毒舌", 1.1), "混蛋": ("毒舌", 1.3),
    "绝对不行": ("毒舌", 1.0), "什么态度": ("毒舌", 1.0), "不允许": ("毒舌", 0.8),
    "不像话": ("毒舌", 0.9), "胡闹": ("毒舌", 0.8), "不许": ("毒舌", 0.8),
    "废话": ("毒舌", 0.8), "你以为": ("毒舌", 0.6), "一点都不懂": ("毒舌", 0.9),
    "你懂什么": ("毒舌", 0.9), "说了多少次": ("毒舌", 0.7),
    "家伙": ("毒舌", 0.5), "什么嘛": ("毒舌", 0.7), "用不着": ("毒舌", 0.8),
    "管我": ("毒舌", 0.8), "多管闲事": ("毒舌", 1.0), "受不了": ("毒舌", 0.8),
    "没兴趣": ("毒舌", 0.7), "不在乎": ("毒舌", 0.5), "凭什么": ("毒舌", 0.8),
    "傻瓜": ("毒舌", 1.0), "傻子": ("毒舌", 1.0), "够傻": ("毒舌", 0.8),
    "不要靠近": ("毒舌", 0.9), "别靠近": ("毒舌", 0.9), "走开": ("毒舌", 0.9),
    "别管我": ("毒舌", 0.9), "别理我": ("毒舌", 0.8), "不要管我": ("毒舌", 0.9),
    "うるさい": ("毒舌", 1.2), "ばか": ("毒舌", 1.2), "バカ": ("毒舌", 1.2),
    "やめ": ("毒舌", 0.6),
    # ---- 调侃吐槽：打趣、嘴仗、吐槽
    "呵呵": ("调侃吐槽", 1.2), "哈哈": ("调侃吐槽", 0.9), "啊哈哈": ("调侃吐槽", 1.2),
    "嘿嘿": ("调侃吐槽", 1.0), "哈？": ("调侃吐槽", 1.0), "哼": ("调侃吐槽", 0.7),
    "才不是": ("调侃吐槽", 1.1), "才没有": ("调侃吐槽", 1.0),
    "别胡说": ("调侃吐槽", 0.9), "说什么呢": ("调侃吐槽", 0.9),
    "真是的": ("调侃吐槽", 0.8), "有什么关系": ("调侃吐槽", 0.9),
    "不也挺好": ("调侃吐槽", 0.9), "说起来": ("调侃吐槽", 0.5),
    "话说": ("调侃吐槽", 0.6), "亏你": ("调侃吐槽", 0.9), "哎呀": ("调侃吐槽", 0.6),
    "真拿你没办法": ("调侃吐槽", 1.0), "你也真是": ("调侃吐槽", 1.0),
    "倒是": ("调侃吐槽", 0.4), "也罢": ("调侃吐槽", 0.6), "吓我一跳": ("调侃吐槽", 0.7),
    "用词": ("调侃吐槽", 0.4), "派生物": ("调侃吐槽", 0.3),
    # ---- 撒娇：求人、黏人、闹小脾气
    "人家": ("撒娇", 1.1), "求求你": ("撒娇", 1.2), "拜托": ("撒娇", 0.5),
    "好不好": ("撒娇", 1.0), "一起": ("撒娇", 0.4), "陪我": ("撒娇", 0.9),
    "抱": ("撒娇", 0.6), "亲": ("撒娇", 0.5), "不要走": ("撒娇", 1.2),
    "别走": ("撒娇", 1.0), "好寂寞": ("撒娇", 1.2), "寂寞": ("撒娇", 0.8),
    "想见": ("撒娇", 0.7), "想听": ("撒娇", 0.5), "喜欢": ("撒娇", 0.5),
    "最爱": ("撒娇", 1.0), "等你": ("撒娇", 0.6), "别丢下": ("撒娇", 1.1),
    "不要丢下": ("撒娇", 1.2), "撒娇": ("撒娇", 1.4), "不理你": ("撒娇", 0.9),
    "不要这样": ("撒娇", 0.9), "不要啊": ("哭腔", 0.7),
    "再睡": ("撒娇", 0.6), "困": ("撒娇", 0.4), "喂喂": ("撒娇", 0.4),
    "呐": ("撒娇", 0.5), "嘛": ("撒娇", 0.25), "ね": ("撒娇", 0.3),
    # ---- 哭腔：难过、道歉、哭
    "对不起": ("哭腔", 1.1), "抱歉": ("哭腔", 0.8), "呜": ("哭腔", 1.3),
    "哭": ("哭腔", 1.0), "泪": ("哭腔", 0.9), "难受": ("哭腔", 0.9),
    "痛苦": ("哭腔", 1.0), "难过": ("哭腔", 1.0), "悲伤": ("哭腔", 1.2),
    "不安": ("哭腔", 0.7), "害怕": ("哭腔", 0.7), "原谅": ("哭腔", 0.9),
    "消失": ("哭腔", 0.7), "离开": ("哭腔", 0.6), "抛弃": ("哭腔", 1.0),
    "舍弃": ("哭腔", 1.0), "孤单": ("哭腔", 0.8), "舍不得": ("哭腔", 0.9),
    "不甘心": ("哭腔", 0.9), "太差劲": ("哭腔", 1.0), "可我": ("哭腔", 0.35),
    "ごめん": ("哭腔", 1.0), "泣": ("哭腔", 1.0),
    # ---- 自怨自艾：自我否定（和纱；雪菜会映射到哭腔）
    "我这种人": ("自怨自艾", 1.4), "这样的我": ("自怨自艾", 1.2),
    "都是我": ("自怨自艾", 1.1), "我的错": ("自怨自艾", 1.1),
    "是我把": ("自怨自艾", 0.8), "是我让": ("自怨自艾", 0.8),
    "没有我": ("自怨自艾", 0.7), "一个人": ("哭腔", 0.45),
    "不配": ("自怨自艾", 1.1), "没资格": ("自怨自艾", 1.0),
    "恨自己": ("自怨自艾", 1.3), "讨厌自己": ("自怨自艾", 1.3),
    "要是没有我": ("自怨自艾", 1.4), "我是废物": ("自怨自艾", 1.4),
    "没用": ("自怨自艾", 0.7), "骗子": ("自怨自艾", 0.8),
    "无法改变": ("自怨自艾", 0.8), "救不了": ("自怨自艾", 0.9),
    # ---- 沉重：生死、离别、疾病、命运
    "手术": ("沉重", 1.2), "骨髓": ("沉重", 1.2), "适性": ("沉重", 1.0),
    "病": ("沉重", 0.7), "检查": ("沉重", 0.4), "死": ("沉重", 0.8),
    "葬礼": ("沉重", 1.2), "遗": ("沉重", 0.6), "永别": ("沉重", 1.2),
    "一生": ("沉重", 0.9), "永远": ("沉重", 0.5), "命运": ("沉重", 0.9),
    "背叛": ("沉重", 0.9), "罪": ("沉重", 0.8), "赎": ("沉重", 0.8),
    "最后": ("沉重", 0.5), "再也": ("沉重", 0.8), "回不去": ("沉重", 1.0),
    "离别": ("沉重", 1.0), "决心": ("沉重", 0.5), "觉悟": ("沉重", 0.6),
    "负担": ("沉重", 0.6), "现实": ("沉重", 0.4), "人生": ("沉重", 0.4),
    "约定": ("沉重", 0.4), "母亲": ("沉重", 0.3), "妈妈": ("沉重", 0.2),
    # ---- 紧张：不安、慌张、屏息
    "紧张": ("紧张", 1.2), "颤抖": ("紧张", 1.1), "发抖": ("紧张", 1.1),
    "心跳": ("紧张", 0.8), "屏住": ("紧张", 1.0), "慌": ("紧张", 0.9),
    "恐惧": ("紧张", 1.0), "冷汗": ("紧张", 1.0), "发颤": ("紧张", 1.1),
    "怎么办": ("紧张", 0.8), "别过来": ("紧张", 0.9),
    # ---- 激动：喊、嚷、兴奋
    "别出声": ("激动", 1.2), "别向我搭话": ("激动", 1.2),
    "啊啊": ("激动", 0.8), "吵死了": ("激动", 1.0),
    "怎么可以": ("激动", 0.8), "怎么能": ("激动", 0.7),
    "太好了": ("激动", 0.7), "真的吗": ("激动", 0.5),
    # ---- 故作轻松：难过时硬撑
    "没事的": ("故作轻松", 1.0), "没关系": ("故作轻松", 0.8),
    "不要紧": ("故作轻松", 0.9), "还好": ("故作轻松", 0.5),
    "算了": ("故作轻松", 0.6), "没什么": ("故作轻松", 0.7),
    "不用担心": ("故作轻松", 0.9), "我会努力": ("故作轻松", 0.7),
    "我会加油": ("故作轻松", 0.7),
    # ---- soft：温和、关心、感谢
    "谢谢": ("soft", 0.9), "感谢": ("soft", 0.7), "早上好": ("soft", 0.5),
    "晚安": ("soft", 0.5), "辛苦": ("soft", 0.6), "温柔": ("soft", 0.8),
    "担心": ("soft", 0.6), "照顾": ("soft", 0.6), "欢迎": ("soft", 0.5),
    "努力": ("soft", 0.4), "加油": ("soft", 0.5), "喜欢你": ("soft", 0.8),
    "爱你": ("soft", 0.8), "好可爱": ("soft", 0.6), "别哭": ("soft", 1.2),
}
# 旁白/上下文底色词：给「场景气氛」加分（不是台词本身）
SCENE_HEAVY = ("死", "病", "哭", "泪", "颤", "沉重", "悲伤", "痛苦", "绝望",
               "孤独", "沉默", "寂静", "黑暗", "寒冷", "告别", "离开", "失去")
SCENE_LIGHT = ("笑", "开心", "热闹", "阳光", "温柔", "温暖", "轻松", "幸福", "晴朗")
SCENE_TENSE = ("紧张", "不安", "慌乱", "颤抖", "屏住", "心跳", "恐惧", "冲突")

_QUOTE_RE = re.compile(r"[「」『』\"'“”]")


def _has_voice(m):
    """只有带 ja + cid 的行才会被播放器拿去合成语音。"""
    return bool(m.get("ja")) and bool(m.get("cid"))


def _plain(m):
    """取这一句用于判断的文本（中文优先，兜底原文），去掉引号/换行。"""
    t = m.get("zh") or m.get("content") or m.get("ja") or ""
    return _QUOTE_RE.sub("", (t or "").replace("\n", "")).strip()


def _ja(m):
    return _QUOTE_RE.sub("", (m.get("ja") or "").replace("\n", "")).strip()


def _speaker(m):
    return (m.get("cid") or m.get("speaker") or "").strip()


def _scene_tone(text):
    """旁白底色：返回 (沉重, 轻松, 紧张) 三个 0~1 的强度，取命中词占比。"""
    def hit(words):
        n = sum(1 for w in words if w in text)
        return min(1.0, n / 2.0)
    return hit(SCENE_HEAVY), hit(SCENE_LIGHT), hit(SCENE_TENSE)


def _fallback(emo, text, q):
    """雪菜没有的参考目录 → 就近映射（不让 TTS 随机借音色）。"""
    if emo in ("沉重", "自怨自艾", "委屈巴巴"):
        return "哭腔"
    if emo == "紧张":
        if q:
            return "问句"
        if any(w in text for w in ("哭", "泪", "对不起", "害怕", "不安")):
            return "哭腔"
        return "soft"
    if emo == "激动":
        # 哭喊/呜咽 → 哭腔；吵架式激动 → 毒舌；热闹打趣 → 调侃吐槽（雪菜都有目录）
        if any(w in text for w in ("呜", "哭", "泪", "不要走", "别走")):
            return "哭腔"
        if any(w in text for w in ("烦", "讨厌", "闭嘴", "别", "住手", "吵",
                                   "不行", "态度", "给我", "不许", "凭什么")):
            return "毒舌"
        return "调侃吐槽"
    if emo == "故作轻松":
        return "soft"
    return "calm"


def _raw_scores(text, ja, prev_msgs, next_msgs):
    """一句台词的各情绪原始分（还没按说话人词表收窄）。"""
    s = dict((e, 0.0) for e in ALL_EMOTIONS)
    s["calm"] = 0.55                       # 没有证据时的默认底色
    both = text + " " + ja
    # 关键词
    for word, (emo, w) in KEYWORDS.items():
        if word in both:
            s[emo] += w
    # 标点：问句（中文译文里 ？ 可靠；也有省略问号、用 吗 收尾的）
    q = bool(re.search(r"[？?]|吗", text))
    n_ex = text.count("！") + text.count("!")
    if q:
        s["问句"] += 1.8
        s["soft"] += 0.15
        if s["毒舌"] >= 0.85:
            s["问句"] *= 0.55          # 带脏话/骂人的反问句：是在骂人，不是在打听
    if "！？" in text or "？！" in text or "?!" in text or "!?" in text:
        # 惊呼 + 反问（「是你先消失的吧！？」）更像在喊，不是在提问
        s["问句"] *= 0.45
        s["激动"] += 1.0
        s["紧张"] += 0.5
    if n_ex:
        # 有感叹号：安静/丧的对白底色要压低，否则「沉重」会把喊话吃掉
        s["calm"] *= 0.45
        s["沉重"] *= 0.45
    if n_ex >= 2:
        s["激动"] += 1.4
    elif n_ex == 1:
        s["激动"] += 0.9 if len(text) <= 16 else 0.55
    if any(w in text for w in ("喜欢你", "最喜欢", "爱你", "我爱你")):
        # 表白句尾的「？」是上扬语气，不是提问
        s["问句"] *= 0.4
        s["撒娇"] += 1.1
        s["soft"] += 0.6
    if "…" in text or "..." in text:
        if len(text) <= 10:
            s["哭腔"] += 0.2
            s["沉重"] += 0.15
        if "为什么" in text:
            s["哭腔"] += 0.65
            s["自怨自艾"] += 0.3
    if "～" in text or "〜" in text:
        s["撒娇"] += 0.35
        if not n_ex:
            s["调侃吐槽"] += 0.2
    # 上下文：前 1~2 句旁白的场景底色、后一句是不是打断
    for pm in prev_msgs:
        if pm.get("narr"):
            heavy, light, tense = _scene_tone(_plain(pm))
            s["哭腔"] += 0.45 * heavy
            s["沉重"] += 0.45 * heavy
            s["自怨自艾"] += 0.2 * heavy
            s["soft"] += 0.3 * light
            s["调侃吐槽"] += 0.15 * light
            s["紧张"] += 0.45 * tense
    for nm in next_msgs:
        nt = _plain(nm) if nm else ""
        if any(w in nt for w in ("打断", "说到一半", "没说完", "停住", "咽下")):
            s["紧张"] += 0.4
    return s, q


def _pick(scores, allowed, text, q):
    """按说话人可用词表收窄，取分最高的标签（平票按词表顺序，确定性）。"""
    merged = dict((e, scores.get(e, 0.0)) for e in allowed)
    for e, v in scores.items():
        if e in merged or v <= 0:
            continue
        tgt = _fallback(e, text, q)
        if tgt in merged:
            merged[tgt] += v * 0.85
    best = allowed[0]
    for e in allowed:
        if merged[e] > merged[best] + 1e-9:
            best = e
    return best


def annotate_one(messages, i, last_by_spk):
    """标第 i 条（假定它是有配音的台词行），返回 (emo, 评分, 问句)。"""
    m = messages[i]
    spk = _speaker(m)
    allowed = ALLOWED.get(spk, UNKNOWN_ALLOWED)
    text, ja = _plain(m), _ja(m)
    prev = [messages[j] for j in range(max(0, i - 2), i)]
    nxt = [messages[j] for j in range(i + 1, min(len(messages), i + 3))]
    scores, q = _raw_scores(text, ja, prev, nxt)
    for emo, w in SPEAKER_PRIOR.get(spk, {}).items():
        scores[emo] = scores.get(emo, 0.0) + w
    # 情绪粘性：同一说话人上一句配音的情绪，短间隔内延续；短句再加重。
    # 「calm」不粘：它是默认底色，再粘就会把整段对话锁死在平静（用户报的「平」）。
    # 「问句」是一次性的：上一句在提问，不代表这句还在问，粘性要弱得多。
    last_idx, last_emo = last_by_spk.get(spk, (-99, ""))
    gap = i - last_idx
    if last_emo and last_emo != "calm":
        bonus = 1.0 if gap <= 2 else (0.6 if gap <= 4 else (0.3 if gap <= 8 else 0.0))
        if last_emo == "问句":
            bonus *= 0.25
        # 这句自己有强证据（骂人/哭/大喊）时，别被上一句的情绪带跑
        others = max(v for e, v in scores.items() if e != last_emo) if scores else 0.0
        if others >= 0.85:
            bonus *= 0.4
        if bonus:
            scores[last_emo] = scores.get(last_emo, 0.0) + bonus
            if gap <= 4 and len(text) <= 10 and last_emo != "问句":
                scores[last_emo] += 0.2
    emo = _pick(scores, allowed, text, q)
    return emo, scores, q


def annotate_messages(messages, default_emotion=DEFAULT_EMOTION):
    """就地给 messages 标注 emo：配音行按上下文标，旁白/无配音行保持 calm。

    纯函数风格的确定性标注（同输入同输出），返回被改动的条数。
    可以在 story_works.build_story 收齐 messages 之后统一调一次。
    """
    changed = 0
    last_by_spk = {}
    for i, m in enumerate(messages):
        if not _has_voice(m):
            if m.get("emo") != default_emotion:
                changed += 1
            m["emo"] = default_emotion
            continue
        emo, _scores, _q = annotate_one(messages, i, last_by_spk)
        if m.get("emo") != emo:
            changed += 1
        m["emo"] = emo
        last_by_spk[_speaker(m)] = (i, emo)
    return changed


# ----------------------------------------------------------------- 后处理现有数据
def _load(path):
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def _save(path, doc):
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def _voice_rows(msgs):
    return [m for m in msgs if _has_voice(m)]


def _dist(msgs):
    out = {}
    for m in _voice_rows(msgs):
        e = m.get("emo") or DEFAULT_EMOTION
        out[e] = out.get(e, 0) + 1
    return out


def _fmt_dist(dist, total):
    if not total:
        return "(无配音行)"
    items = sorted(dist.items(), key=lambda kv: (-kv[1], kv[0]))
    return "  ".join("%s %d(%.0f%%)" % (e, n, 100.0 * n / total) for e, n in items)


def _sample(rows, n):
    rng = random.Random(20261204)          # 固定种子：抽样可复现
    picked = rng.sample(rows, min(n, len(rows)))
    picked.sort(key=lambda r: (r[0], r[1]))  # 按作品/行号排，方便看
    for wid, idx, msgs in picked:
        m = msgs[idx]
        prev = next((msgs[j] for j in range(idx - 1, -1, -1) if _plain(msgs[j])), None)
        nxt = next((msgs[j] for j in range(idx + 1, len(msgs)) if _plain(msgs[j])), None)

        def line(mm):
            if not mm:
                return "(无)"
            tag = "[旁]" if mm.get("narr") else "[%s]" % (mm.get("speaker") or "?")
            return (tag + _plain(mm))[:60]
        print("[%s:%d] %s → %s" % (wid, idx, _speaker(m), m.get("emo")))
        print("   前：%s" % line(prev))
        print("   本：%s" % (m.get("zh") or "")[:70])
        print("   后：%s" % line(nxt))


def main():
    ap = argparse.ArgumentParser(description="剧本数据逐句情绪标注（emo）")
    ap.add_argument("ids", nargs="*", help="只处理这些作品（默认全部）")
    ap.add_argument("--dir", default=STORY_DIR, help="story 目录（默认 <数据根>/story）")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写回")
    ap.add_argument("--report", action="store_true", help="打印每部作品的情绪分布")
    ap.add_argument("--sample", type=int, default=0, help="打印 N 条随机抽样（含上下文）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    files = sorted(f for f in os.listdir(args.dir) if f.endswith(".json"))
    if args.ids:
        want = set(args.ids)
        files = [f for f in files if f[:-5] in want]
    if not files:
        print("没有可处理的剧本：%s" % args.dir, file=sys.stderr)
        return 2

    rows = []                 # 供抽样：(wid, idx, messages)
    total_changed = 0
    for f in files:
        wid = f[:-5]
        path = os.path.join(args.dir, f)
        doc = _load(path)
        msgs = doc.get("messages") or []
        before = _dist(msgs)
        changed = annotate_messages(msgs)
        total_changed += changed
        after = _dist(msgs)
        if not args.dry_run:
            _save(path, doc)
        for i, m in enumerate(msgs):
            if _has_voice(m):
                rows.append((wid, i, msgs))
        if args.report and not args.quiet:
            nv = len(_voice_rows(msgs))
            print("%s  总 %d 行 / 有声 %d 行  改动 %d" % (wid, len(msgs), nv, changed))
            print("   前：%s" % _fmt_dist(before, nv))
            print("   后：%s" % _fmt_dist(after, nv))
    if not args.quiet:
        print("\n共 %d 个文件，改动 %d 条%s" % (
            len(files), total_changed, "（dry-run，未写回）" if args.dry_run else "（已写回）"))
    if args.sample:
        print("\n===== 随机抽样 %d 条 =====" % args.sample)
        _sample(rows, args.sample)
    return 0


if __name__ == "__main__":
    sys.exit(main())
