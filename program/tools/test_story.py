# -*- coding: utf-8 -*-
"""导入剧本（P0）自测：不联网、只用**临时目录里编的假剧本**（跑法：python tools/test_story.py）。

为什么用假剧本：真剧本是解包资源里的付费内容，不能进仓库，也不能在测试里抄。
这里造一份结构一样的 `_or.txt` / `_mix.txt`，验的是解析规则：
  · 人名 → 台词；没名字的 → 旁白（narr）
  · `\\k\\n` 分段、`<R…>` 注音、`<W10>` 逐字标记要清掉
  · 中译按顺序对齐；`ja` 只给有语音模型的名字（和纱/雪菜）→ 只有这些句子会合成语音
  · 春希（玩家）的行 role=user
  · 生成在数据根 `<data>/story/<id>.json`，list/load 能读；id 做安全过滤
"""
import io
import json
import os
import shutil
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.dirname(HERE)

# 先把数据根 / 剧本源指到临时目录，再 import（story_play 在 import 时读两个目录）
TMP = tempfile.mkdtemp(prefix="wa2_story_test_")
SRC = os.path.join(TMP, "scripts")
os.makedirs(SRC, exist_ok=True)
os.environ["WA2_DATA"] = TMP
os.environ["WA2_STORY_SRC"] = SRC
sys.path.insert(0, os.path.join(PROGRAM, "src"))

import story_play  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:240]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


# 造一份假剧本：结构照真剧本（逗号 token 流，cp932；用日文假台词，避免编码问题）
# 注意：真剧本的 token 之间**没有换行**（逗号分隔），所以这里也用 "" 拼
OR = ",".join([
    ",B990000.tga,,bak,店員,「<R春|はる>だよ、<W10>よろしく」\\k\\n「今日は晴れ」",
    "かずさ,「……そう」\\k\\nみんな、静かになった。",
    "雪菜,「えっと、わたしも」",
    "「…」",
    "春希,「そろそろ行こう」",
]) + ","
io.open(os.path.join(SRC, "9001_or.txt"), "w", encoding="cp932", newline="").write(OR)

MIX = "\n".join([
    "原文：店員", "译文：店员", "",
    "原文：「春だよ、よろしく」", "译文：「我是春日，请多关照」", "",
    "原文：「今日は晴れ」", "译文：「今天晴天」", "",
    "原文：かずさ", "译文：かずさ", "",
    "原文：「……そう」", "译文：「……是吗」", "",
    "原文：みんな、静かになった。", "译文：大家安静了下来。", "",
    "原文：雪菜", "译文：雪菜", "",
    "原文：「えっと、わたしも」", "译文：「那个，我也」", "",
    "原文：春希", "译文：春希", "",
    "原文：「そろそろ行こう」", "译文：「差不多该走了」", "",
])
io.open(os.path.join(SRC, "9001_mix.txt"), "w", encoding="utf-8-sig", newline="").write(MIX)


def main():
    print("[解析 + 生成]")
    r = story_play.build("9001")
    check("生成成功", r.get("messages", 0) > 0, r)
    p = os.path.join(story_play.STORY_DIR, "9001.json")
    check("文件写到 <data>/story/9001.json", os.path.isfile(p), p)
    doc = json.load(io.open(p, encoding="utf-8"))
    msgs = doc["messages"]

    def find(pred):
        for m in msgs:
            if pred(m):
                return m
        return None

    # 1) 春希（玩家）→ role=user
    u = find(lambda m: m.get("speaker") == "春希")
    check("春希的行是 role=user", u is not None and u.get("role") == "user", u)
    # 2) かずさ 的台词 → assistant + 和纱；ja 只给有语音模型的名字
    k = find(lambda m: m.get("speaker") == "和纱")
    check("かずさ 行识别为 和纱", k is not None, k)
    check("和纱行 cid=和纱（有语音）", k and k.get("cid") == "和纱", k)
    check("和纱行保留 ja（会合成语音）", k and bool(k.get("ja")), k)
    check("CID_MAP 覆盖新角色（小春/千晶/麻理）",
          all(n in story_play.CID_MAP for n in ("小春", "千晶", "麻理")),
          story_play.CID_MAP)
    # 3) 未登记角色：有名字、没 cid、不合成语音、原文留在 orig
    c = find(lambda m: m.get("speaker") == "店員")
    check("未登记角色 cid 为空", c is not None and c.get("cid") == "", c)
    check("未登记角色 ja 留空（不合成语音）", c is not None and c.get("ja") == "", c)
    check("未登记角色保留原文 orig", c is not None and bool(c.get("orig")), c)
    # 4) 中译对齐
    check("中译按顺序对齐", k and "是吗" in (k.get("zh") or ""), k)
    # 5) \k\n 分段：同一条文案拆成两句
    quotes = [m for m in msgs if m.get("role") == "assistant" and m.get("speaker") == "店員"]
    check("\\k\\n 把同一条拆成两句", len(quotes) == 2, [m.get("orig") for m in quotes])
    # 6) 标记清理
    check("注音 <R春|はる> → 春", quotes and "春だよ" in quotes[0].get("orig", ""), quotes[:1])
    check("逐字标签 <W10> 清掉", quotes and "<W10>" not in quotes[0].get("orig", ""), quotes[:1])
    # 7) 旁白
    n = [m for m in msgs if m.get("narr")]
    check("无名字的段 = 旁白 narr", len(n) >= 1 and n[0].get("role") == "assistant", n[:2])
    check("旁白用中译", n and "安静" in (n[0].get("zh") or ""), n[:1])
    # 8) 显示文本必须扁平：对话框按「每行 20 字」分页、翻页光标按字号算位置，
    #    带硬换行会一页变 4 行溢出 + 光标错位（2026-12-02 用户截图报的）
    hard = [m for m in msgs if "\n" in (m.get("content") or "") or "\n" in (m.get("zh") or "")]
    check("显示文本不含硬换行（分页/光标才对）", not hard, hard[:1])

    print("[列表 / 读取 / 安全]")
    lst = story_play.list_stories()
    check("list 里有 9001", any(x["id"] == "9001" for x in lst), lst)
    d = story_play.load_story("9001")
    check("load ok", d.get("ok") is True and len(d.get("messages") or []) == len(msgs), d.get("ok"))
    bad = story_play.load_story("不存在")
    check("不存在的 id → ok=false", bad.get("ok") is False, bad)
    trav = story_play.load_story("../9001")
    check("路径穿越 id 不会逃出 story 目录",
          trav.get("ok") is False or trav.get("id") == "9001", trav.get("id"))

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), " / ".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)
