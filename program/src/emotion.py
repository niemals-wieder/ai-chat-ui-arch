# -*- coding: utf-8 -*-
"""情绪迟滞：别让立绘表情和参考音频**一句话一跳**。

为什么要有这个（用户 2026-11-22 反馈）：
    「上一句语音还是平静语气，下一句突然变成哭音，再下一句又变回平静」。
    根因是两层都是**逐句**判定、句与句之间没有连续性：
      · 模型每句自己写 `<emotion>`，写了就照用 —— 它不知道上一句是什么；
      · 没写标签时 `text_parse.infer_emotion` 也按这一句的字眼猜（一句「ばか」就判毒舌）。
    实测：和纱 `sessions/auto.json` 里 338 次相邻比较，**154 次情绪不同（45%）**，
    而且大量是 `撒娇 撒娇 撒娇 calm 撒娇` 这种单句离群。

    1. 同一个新情绪要**连续出现 2 次**才真的切 —— 单句离群压掉；
    2. 一直不重复也不许卡死：连续 3 句都不是基线 → 认了，切过去（MAX_HOLD）；
    3. 「问句」是句型不是心情：直接放行，**不改基线**（问一句不该把气氛重置）；
    4. 没线索（`source="default"` / 空）→ 沿用上一次的情绪，别回落 calm；
    5. `prev_hint`（前端带上来的「上一句情绪」）只在**还没有基线**时用来播种 ——
       读档 / 重启后第一句不会从 calm 从零开始。

对外：
    settle(emo, source="tag", prev_hint="") → 这一句实际用的情绪
    last()      → 当前基线（还没判定过是 ""）
    reset()     → 换角色 / 新游戏 / 读档时清空
    status()    → 日志 / 调试面板用
"""

EMO_DEFAULT = "calm"

PASS_THROUGH = ("问句",)     # 句型：放行但不参与基线
SWITCH_AFTER = 2             # 同一个新情绪连续几次才切
MAX_HOLD = 3                 # 连续几句都不是基线就认了（防卡死）

# 强情绪：从这些情绪回到 calm/soft 时立刻切，不再等 2~3 句
# （用户 2026-12-05 报「时不时莫名变怒音 / BGM 变冰之刃」：一句误判的紧张被迟滞一直沿用）
STRONG_EMOS = ("紧张", "激动", "哭腔", "沉重", "争执", "气喘吁吁")
MISS_DECAY = 2   # 连续几句模型没给情绪标签 → 回 calm（别让旧情绪卡死）

_STATE = {"last": "", "pend": "", "n": 0, "hold": 0, "miss": 0,
          "switched": 0, "kept": 0, "reset": 0}


def last():
    """当前生效的情绪基线（还没判定过是 ""）"""
    return _STATE["last"]


def status():
    return dict(_STATE)


def reset():
    """换角色 / 新游戏 / 读档时清空（下一句重新建立基线）"""
    _STATE.update(last="", pend="", n=0, hold=0, miss=0)
    _STATE["reset"] += 1
    return _STATE


def settle(emo, source="tag", prev_hint=""):
    """返回这一句**实际该用**的情绪（写进回复、选参考音频、挑立绘表情的都是它）。"""
    emo = (emo or "").strip()
    hint = (prev_hint or "").strip()

    # ---- 还没基线：用前端带上来的上一句情绪播种，否则用这一句 ----
    if not _STATE["last"]:
        seed = hint or emo or EMO_DEFAULT
        _STATE["last"] = seed
        _STATE["pend"], _STATE["n"], _STATE["hold"] = "", 0, 0
        if not emo or seed == emo:
            return _STATE["last"]

    # ---- 没线索：沿用上一次；但连续几轮都没有标签时回到 calm ----
    # （以前无限沿用：一句误判的「紧张」会一直卡着，参考音频像怒音、BGM 停在冰之刃）
    if not emo or source == "default":
        _STATE["miss"] += 1
        _STATE["pend"], _STATE["n"] = "", 0
        _STATE["kept"] += 1
        if _STATE["last"] in STRONG_EMOS and _STATE["miss"] >= MISS_DECAY:
            try:
                import applog
                applog.log("情绪迟滞：连续 %d 句没标签，强情绪 %s → %s"
                           % (_STATE["miss"], _STATE["last"], EMO_DEFAULT), "EMO")
            except Exception:
                pass
            _STATE["last"], _STATE["hold"], _STATE["miss"] = EMO_DEFAULT, 0, 0
        return _STATE["last"]

    # ---- 问句：放行，但不改基线 ----
    if emo in PASS_THROUGH:
        return emo

    _STATE["miss"] = 0

    # ---- 强情绪 → 温和情绪：立刻切（不用等连续 2 句；避免「怒音/冰之刃」拖好几轮） ----
    if emo in ("calm", "soft") and _STATE["last"] in STRONG_EMOS:
        try:
            import applog
            applog.log("情绪迟滞：强情绪 %s → %s，立即切回" % (_STATE["last"], emo), "EMO")
        except Exception:
            pass
        _STATE["last"] = emo
        _STATE["pend"], _STATE["n"], _STATE["hold"] = "", 0, 0
        _STATE["switched"] += 1
        return _STATE["last"]

    # ---- 和基线一样：确认，清掉候选计数 ----
    if emo == _STATE["last"]:
        _STATE["pend"], _STATE["n"], _STATE["hold"] = "", 0, 0
        return _STATE["last"]

    # ---- 不同：累计「连续几次是新的」+ 候选出现次数 ----
    _STATE["hold"] += 1
    if emo == _STATE["pend"]:
        _STATE["n"] += 1
    else:
        _STATE["pend"], _STATE["n"] = emo, 1
    if _STATE["n"] >= SWITCH_AFTER or _STATE["hold"] >= MAX_HOLD:
        _STATE["last"] = emo
        _STATE["pend"], _STATE["n"], _STATE["hold"] = "", 0, 0
        _STATE["switched"] += 1
        return _STATE["last"]

    # 这一句压回基线（立绘 / 参考音频都跟着不动）
    _STATE["kept"] += 1
    return _STATE["last"]
