# -*- coding: utf-8 -*-
"""回想检索自测（2026-11-29，用户要求「内置的关键字搜索」）。

验的是：
  1. 只搜「回想界面显示出来的正式内容」：她的中文译文（zh）/ 玩家原话；
     **不搜**日语原文（ja）、`<>` 标签、动作/情绪等演出元数据；
  2. 能在历史里定位到关键词所在的消息（返回下标，注入文本里带 [条号]）；
  3. 只在折叠区 [0, hi) 里找、能按字数裁剪、单条消息截断、命中不到就空；
  4. 索引增量维护（历史只增不减），重复查询结果稳定、换存档自动重建。

跑法：
    cd program
    build_env/venv/Scripts/python.exe tools/test_recall.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import recall  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name + (("  " + str(extra)[:200]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


MSGS = [
    {"role": "user", "content": "（余下的布料我包覆着内裤里的皮筋一起做成了两个皮筋）"},
    {"role": "user", "content": "（把皮筋戴在她手上）"},
    {"role": "assistant", "content": "「……これ、つけて、外に、出るのか」",
     "zh": "「……戴这个，要出门吗」"},
    {"role": "assistant", "content": "<KAGURA_HESOYO>夜明け前の部屋は寒かった</KAGURA_HESOYO>",
     "zh": "<KAGURA_HESOYO>天亮前的房间很冷</KAGURA_HESOYO>"},
    {"role": "assistant", "content": "<emotion>害羞</emotion><action>（低头）</action>",
     "zh": "<emotion>害羞</emotion><action>（低头）</action>"},
    {"role": "user", "content": "今天天气不错"},
]

# 1) 回想正文：优先中文译文、日语不进正文
t2 = recall.display_text(MSGS[2])
check("她的话取中文译文", t2 == "……戴这个，要出门吗", repr(t2))
check("日语原文不混进正文", "これ" not in t2 and "つけて" not in t2, repr(t2))
# 2) 自创标签：去标签、留正文
t3 = recall.display_text(MSGS[3])
check("自创标签去掉、正文保留", t3 == "天亮前的房间很冷", repr(t3))
# 3) 演出元数据整块不进正文
t4 = recall.display_text(MSGS[4])
check("情绪/动作元数据不进正文", t4 == "", repr(t4))
# 4) 玩家原话 + 去首尾括号
t0 = recall.display_text(MSGS[0])
check("玩家原话保留", "皮筋" in t0, repr(t0))
check("首尾括号去掉", recall.display_text({"role": "user", "content": "（把皮筋戴在她手上）"})
      == "把皮筋戴在她手上", recall.display_text({"role": "user", "content": "（把皮筋戴在她手上）"}))
# 5) 定位：命中关键词并返回消息下标
recall.reset()
txt, nseg, pos = recall.search(MSGS, "你手腕上的皮筋呢", k=2, hi=len(MSGS))
check("命中「皮筋」并注入", "皮筋" in txt and nseg >= 1, (txt, nseg, pos))
check("命中位置是消息下标", pos and all(isinstance(i, int) and 0 <= i < len(MSGS) for i in pos), pos)
check("注入文本带条号和角色", "[0] 玩家" in txt or "[1] 玩家" in txt, txt[:80])
# 6) 只搜正式内容：日语 / 标签里的词搜不到
check("日语原文搜不到", recall.search(MSGS, "夜明け前", k=2)[1] == 0,
      recall.search(MSGS, "夜明け前", k=2)[0])
check("自创标签名搜不到", recall.search(MSGS, "KAGURA HESOYO", k=2)[1] == 0)
check("动作/情绪元数据搜不到", recall.search(MSGS, "害羞 低头", k=2)[1] == 0)
# 7) 没命中 / 没意义的关键词
check("无关问题不注入", recall.search(MSGS, "zzz qqq 12345")[1] == 0)
check("空 query 不注入", recall.search(MSGS, "")[1] == 0)
# 7b) 2026-11-29 修：短句查询不能被「至少命中 2 个词」过滤掉
#     用户实测问「我亲手做的皮筋呢」时只翻到一句没头没尾的，模型仍然否认。
recall.reset()
_ts, _ns, _ps = recall.search(MSGS, "我亲手做的皮筋呢", k=3, hi=len(MSGS))
check("用户实际问法能翻回多条", 0 in _ps and 1 in _ps, _ps)
recall.reset()
_tb, _nb, _pb = recall.search(MSGS, "皮筋呢", k=3, hi=len(MSGS))
check("短句「皮筋呢」也能翻回多条", 0 in _pb and 1 in _pb, _pb)
# 半虚词（做的/我亲/的皮）不该把无关对话带进来
NOISE = MSGS + [{"role": "user", "content": "那种事我也会做的"}]
recall.reset()
_tn, _nn, _pn = recall.search(NOISE, "我亲手做的皮筋呢", k=3, hi=len(NOISE))
check("半虚词不会把无关对话带进来", 6 not in _pn, _pn)
# 8) hi 只在折叠区里找
recall.reset()
txt_hi, n_hi, pos_hi = recall.search(MSGS, "皮筋", k=2, hi=1)
check("hi 之后的原文不翻", "[1] 玩家" not in txt_hi and n_hi >= 1, (txt_hi, n_hi))
# 9) 增量索引：追加消息后能搜到新的
msgs2 = list(MSGS) + [{"role": "user", "content": "（她摸了摸手腕上的皮筋）"}]
recall.ensure(msgs2, len(MSGS))
txt2, n2, pos2 = recall.search(msgs2, "皮筋", k=2, hi=len(msgs2))
check("增量索引能搜到新消息", any(i >= len(MSGS) for i in pos2) and "[6] 玩家" in txt2,
      (pos2, txt2[-120:]))
check("重复查询位置稳定", recall.search(msgs2, "皮筋", k=2, hi=len(msgs2))[2] == pos2)
# 10) 裁剪与截断
recall.reset()
short_txt, _n, _p = recall.search(MSGS, "皮筋", k=2, max_chars=30)
check("总字数受 max_chars 限制", len(short_txt) <= 120, len(short_txt))
recall.reset()
long_msgs = [{"role": "user", "content": "皮筋" + "啊" * 600}]
ltxt, _n, _p = recall.search(long_msgs, "皮筋", k=1)
check("单条消息截断到 220 字", "…" in ltxt and len(ltxt) < 400, len(ltxt))
# 11) 换存档（历史变短）自动重建索引
recall.reset()
recall.ensure(msgs2, len(msgs2))
recall.reset()
recall.ensure([{"role": "user", "content": "新存档第一句"}], 1)
check("换存档后索引重建", recall.search([{"role": "user", "content": "新存档第一句"}],
                                   "新存档", k=1, hi=1)[1] == 1)

print("\n—— 回想检索：%d 项，失败 %d" % (23, len(FAILS)))
if FAILS:
    sys.exit(1)
print("全部通过")
