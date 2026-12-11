# -*- coding: utf-8 -*-
"""回想检索：按玩家这一句，从**存档原文**里翻出相关旧事，临时注入记忆。

为什么单独一层（2026-11-29，用户要求「内置的关键字搜索」）：
  · 记忆条目（memory.py）是压缩后的「印象」，反复压缩会丢细节 —— 实测「亲手做的
    皮筋」在 39 代卷宗里彻底蒸发；这里直接查**未压缩的存档原文**，命中就注入。
  · 只搜「回想界面显示出来的正式内容」：她的中文译文（zh）+ 玩家原话。
    **不搜**日语原文（ja）、`<>` 标签、动作/情绪标记 —— 那些是给语音/立绘/演出的
    元数据，拿来匹配既不准也容易误命中。
  · 索引增量维护（历史只增不减）：每轮只切新进来的 1~2 条，不重扫全量；
    换存档 / 历史变短 / 内容对不上就自动重建。

对外：
    display_text(msg)           → 回想里那一行的正文（纯文本，去掉标签/引号/日语）
    kw_tokens(text)             → 中文 2-gram + 英文单词（BM25-lite 分词，和 memory 共用）
    reset()                     → 清空索引（换存档 / 自测）
    ensure(msgs, hi)            → 建/补索引到 hi（只收 [0, hi)）
    search(msgs, query, ...)    → (注入文本, 段数, 命中位置列表)
    hits(msgs, query, ...)      → [(score, idx)]（调试 / 自测）
"""
import math
import re

import text_parse

# ---------------------------------------------------------------- 分词
# 中文按 2-gram、英文按单词；整句都是停用词的 2-gram 丢掉。
KW_STOP = set("的了是我你他她它在地和与就都也很还又而但如果不没要会能可以这个那个"
              "什么怎么为吗呢吧啊哦嗯嘛把被给让对从向于之其所以因为但是然后就是")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_EN_RE = re.compile(r"[a-zA-Z]{2,}")
_TAG_RE = re.compile(r"<[^>]{0,120}>")


def kw_tokens(text):
    """中文按 2-gram、英文按单词切；含虚词的 2-gram 丢掉。

    2026-11-29：以前只在「两个字都是虚词」时才丢（如「的了」），于是「做的」「我亲」
    「的皮」这种半虚词 2-gram 也会被当关键词 —— 实测用户问「我亲手做的皮筋呢」时，
    「……那种事，我也会做的。」这种无关对话靠「做的」混进检索结果。
    现在只要 2-gram 里有一个字是虚词/代词就丢掉；「皮筋」「手腕」「天气」这类
    实词 2-gram 不受影响。
    """
    t = str(text or "")
    out = []
    for m in _CJK_RE.finditer(t):
        s = m.group(0)
        if len(s) == 1:
            out.append(s)
            continue
        for i in range(len(s) - 1):
            bg = s[i:i + 2]
            if bg[0] in KW_STOP or bg[1] in KW_STOP:
                continue
            out.append(bg)
    for w in _EN_RE.findall(t):
        out.append(w.lower())
    return out


# ---------------------------------------------------------------- 回想正文
# 成对包裹：回想里程序自己加的「」/旁白括号，检索时不该算进关键词。
_WRAP_PAIRS = (("「", "」"), ("『", "』"), ("（", "）"), ("(", ")"),
               ("【", "】"), ("[", "]"), ("“", "”"), ("\"", "\""))
_WS_RE = re.compile(r"\s+")
# 演出元数据块：情绪/动作/场景/衣服/场面/思考 —— 这些显示在别的区域，不算「回想里的正文」。
_META_TAG = ("action", "emotion", "scene", "outfit", "thinking",
             "ja", "jp", "say", "you")
_META_RE = re.compile(r"<\s*(?:%s)\b[^>]{0,80}>.*?</\s*(?:%s)\s*>"
                      % ("|".join(_META_TAG), "|".join(_META_TAG)),
                      re.S | re.I)


def _strip_wrap(s):
    s = (s or "").strip()
    changed = True
    while changed and s:
        changed = False
        for a, b in _WRAP_PAIRS:
            if len(s) >= 2 and s.startswith(a) and s.endswith(b):
                s = s[len(a):-len(b)].strip()
                changed = True
    return s


def display_text(msg):
    """回想界面那一行的正文（只取正式内容）。

    · 她（assistant）：优先中文译文 `zh`，没有才回落 `content`（老存档 / 只有日语时的显示）；
    · 玩家（user）：`content`；
    · 先整块去掉演出元数据（`<action>`/`<emotion>`/`<scene>`/`<outfit>`/`<thinking>` 等），
      再清掉模型自创标签（`<KAGURA_HESOYO>…</KAGURA_HESOYO>` 去掉标签、保留正文），
      最后去掉首尾引号/括号、压掉多余空白。
    """
    m = msg or {}
    if (m.get("role") or "") == "assistant":
        s = m.get("zh") or m.get("content") or ""
    else:
        s = m.get("content") or ""
    s = _META_RE.sub("", str(s))                # 情绪/动作/场景等元数据整块不要
    s = text_parse.strip_unknown_tags(s)        # 自创标签：去掉标签、保留正文
    s = _TAG_RE.sub("", s)                      # 残留标签壳
    s = s.replace("\u3000", " ").strip()
    s = _strip_wrap(s)
    return _WS_RE.sub(" ", s).strip()


# ---------------------------------------------------------------- 增量索引
_IDX = {"n": 0, "tokens": [], "df": {}, "total": 0, "last": ""}
LINE_CHARS = 220          # 注入时单条消息最多这么多字


def reset():
    """清空索引（换存档 / 历史变短 / 自测）。"""
    _IDX.update({"n": 0, "tokens": [], "df": {}, "total": 0, "last": ""})


def _txt(msgs, i):
    try:
        return display_text(msgs[i])
    except Exception:
        return ""


def ensure(msgs, hi):
    """把 msgs[0:hi] 索引进内存；增量、幂等。"""
    hi = max(0, int(hi or 0))
    if hi < _IDX["n"]:
        reset()
    elif _IDX["n"] > 0 and _txt(msgs, _IDX["n"] - 1)[:32] != _IDX["last"]:
        reset()
    while _IDX["n"] < hi:
        toks = kw_tokens(_txt(msgs, _IDX["n"]))
        _IDX["tokens"].append(toks)
        _IDX["total"] += len(toks)
        for t in set(toks):
            _IDX["df"][t] = _IDX["df"].get(t, 0) + 1
        _IDX["n"] += 1
    if _IDX["n"] > 0:
        _IDX["last"] = _txt(msgs, _IDX["n"] - 1)[:32]
    return _IDX


def hits(msgs, query, k=2, hi=None):
    """按关键词打分，返回 [(score, idx)]（降序）。只在 [0, hi) 里找。

    过滤规则（2026-11-29 修，踩过两次）：
    · 以前要求「至少命中 2 个不同词」→ 用户问「我亲手做的皮筋呢」时，
      「（把皮筋戴在她手上）」只命中「皮筋」一个词就被丢掉，只剩一句没头没尾的旧原文；
    · 现在：命中**稀有词**（出现不超过全库 1% 的词，比如「皮筋」）就算；稀有词都没命中的，
      要命中 ≥2 个词且分数不低于头名一半；问句全是常用词且只命中一个 → 不注入。
    """
    msgs = msgs or []
    hi = len(msgs) if hi is None else min(len(msgs), max(0, int(hi)))
    qt = set(kw_tokens(query))
    if hi <= 0 or not qt:
        return []
    ensure(msgs, hi)
    n = _IDX["n"]
    if n <= 0:
        return []
    avg = (_IDX["total"] / float(n)) or 1.0
    df = _IDX["df"]
    idf = {t: math.log(1 + (n - df.get(t, 0) + 0.5) / (df.get(t, 0) + 0.5)) for t in qt}
    # 稀有词：出现在 ≤1%（至少 3 条）文档里的词，才配单独当「关键词」
    rare_cap = max(3, int(n * 0.01))
    rare = {t for t in qt if 0 < df.get(t, 0) <= rare_cap}
    k1, b = 1.2, 0.75
    scored = []
    for i in range(n):
        toks = _IDX["tokens"][i]
        tf = {}
        for t in toks:
            if t in qt:
                tf[t] = tf.get(t, 0) + 1
        if not tf:
            continue
        s = 0.0
        for t, f in tf.items():
            s += idf[t] * (f * (k1 + 1)) / (f + k1 * (1 - b + b * len(toks) / avg))
        if s > 0:
            scored.append((s, i, set(tf)))
    if not scored:
        return []
    scored.sort(key=lambda x: -x[0])
    best = scored[0][0]
    out = []
    for s, i, matched in scored:
        if rare:
            ok = bool(matched & rare) or (len(matched) >= 2 and s >= best * 0.5)
        else:
            # 全是常用词：要求命中 2 个词（问句只有 1 个词就说明信息量不够，不注入）
            ok = len(matched) >= 2
        if ok:
            out.append((s, i))
        if len(out) >= max(1, int(k or 1)):
            break
    return out


def search(msgs, query, k=2, hi=None, max_chars=900, window=1):
    """按关键词翻出相关原文；返回 (注入文本, 段数, 命中位置列表)。

    · 只在 [0, hi) 里找（hi = 最近原文窗口起点，避免和原文窗口重复）；
    · 每个命中带前后 window 条做上下文（相邻窗口自动合并）；
    · 单条消息按 LINE_CHARS 截断，总长受 max_chars 限制；
    · 命中不到就返回 ("", 0, [])。
    """
    msgs = msgs or []
    hi = len(msgs) if hi is None else min(len(msgs), max(0, int(hi)))
    got = hits(msgs, query, k=k, hi=hi)
    if not got:
        return "", 0, []
    n = _IDX["n"]
    picks = sorted({i for _s, i in got if 0 <= i < n})
    if not picks:
        return "", 0, []
    ranges, w = [], max(0, int(window or 0))
    for i in picks:
        a, b = max(0, i - w), min(n - 1, i + w)
        if ranges and a <= ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], b))
        else:
            ranges.append((a, b))
    limit = max(0, int(max_chars or 0))
    lines, used = [], 0
    for a, b in ranges:
        for j in range(a, b + 1):
            txt = _txt(msgs, j)
            if not txt:
                continue
            if len(txt) > LINE_CHARS:
                txt = txt[:LINE_CHARS] + "…"
            role = "玩家" if (msgs[j] or {}).get("role") == "user" else "和纱"
            line = "[%d] %s：%s" % (j, role, txt)
            if lines and used + len(line) > limit:
                break
            lines.append(line)
            used += len(line)
    if not lines:
        return "", 0, []
    head = ("【翻到的旧原文（按关键词翻出来的，不是这轮说的；"
            "用你自己的口气提，不要照抄）】")
    return head + "\n" + "\n".join(lines), len(ranges), picks
