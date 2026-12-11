# -*- coding: utf-8 -*-
"""记忆书关键词检索自测（2026-11-28）：按这一句话挑相关条目，不相关的别塞。

    cd program && .\\build_env\\venv\\Scripts\\python.exe tools\\test_memory_retrieve.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import memory  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name + (("  " + str(extra)[:200]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def E(text, kind="fact", a=0, b=0):
    return {"text": text, "kind": kind, "from": [a, b]}


ENTS = [
    E("和纱在音乐室里练钢琴，被你撞见后很不好意思", a=0, b=10),
    E("你给她买了一条银手链，她戴在左手腕上", a=10, b=20),
    E("两人在雨天共撑一把伞回家", a=20, b=30),
    E("她讨厌别人叫她笨狗，会炸毛", a=30, b=40),
    E("你们约好周末去海边看烟花", a=40, b=50),
    E("现在进行到：她在你房间里", kind="progress", a=50, b=50),
]

# 1) 关键词命中
sel = memory.retrieve_entries(ENTS, "还记得那条银手链吗", 3, keep_recent=1)
texts = " ".join(e["text"] for e in sel)
check("命中「银手链」条目", "银手链" in texts)
check("进度条目一定带上", any(e["kind"] == "progress" for e in sel))
check("不相关条目没全塞进来", len(sel) <= 4, [e["text"][:12] for e in sel])

# 2) 另一个关键词
sel2 = memory.retrieve_entries(ENTS, "海边 烟花 周末", 2, keep_recent=0)
check("命中「海边烟花」条目", any("烟花" in e["text"] for e in sel2))

# 3) 完全没命中 → 回退最近 k 条（不是空）
sel3 = memory.retrieve_entries(ENTS, "zzz qqq 12345", 2, keep_recent=0)
check("没命中时回退最近条目", len(sel3) == 2, [e["text"][:10] for e in sel3])

# 4) 时间顺序：注入时按原顺序
idx = {id(e): i for i, e in enumerate(ENTS)}
sel4 = memory.retrieve_entries(ENTS, "钢琴 海边 手链", 4, keep_recent=2)
check("结果按时间顺序", [idx[id(e)] for e in sel4] == sorted(idx[id(e)] for e in sel4))

# 5) k=0 时只剩进度/最近
sel5 = memory.retrieve_entries(ENTS, "钢琴", 0, keep_recent=1)
check("k=0 不注入检索结果，只留进度+最近", len(sel5) <= 2, [e["text"][:10] for e in sel5])

# 6) 分词：中文 2-gram / 英文单词
toks = memory.kw_tokens("银手链 bracelet 音乐室")
check("中文切成 2-gram", "银手" in toks or "手链" in toks, toks)
check("英文按单词", "bracelet" in toks, toks)
check("停用词成对丢掉", "的了" not in memory.kw_tokens("的了"), memory.kw_tokens("的了"))

# 7) 空输入不炸
check("空条目", memory.retrieve_entries([], "x") == [])
check("空 query 回退最近", len(memory.retrieve_entries(ENTS, "", 2, keep_recent=0)) == 2)

print("\n—— 记忆书检索：%d 项，失败 %d" % (12, len(FAILS)))
if FAILS:
    sys.exit(1)
print("全部通过")
