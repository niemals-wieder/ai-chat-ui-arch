# -*- coding: utf-8 -*-
"""语音缓存自测：命中/未命中、修剪不误删、启动不再清空。

    cd program && .\\build_env\\venv\\Scripts\\python.exe tools\\test_tts_cache.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

# 先把缓存目录指到临时目录，别动真实缓存
TMP = tempfile.mkdtemp(prefix="wa2_ttscache_")
import tts_client as TC  # noqa: E402

TC._TTS_CACHE_DIR = TMP

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:220]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def put(name, size, age_s=0.0):
    p = os.path.join(TMP, name)
    with open(p, "wb") as f:
        f.write(b"x" * size)
    if age_s:
        t = time.time() - age_s
        os.utime(p, (t, t))
    return p


def main():
    print("[1] 缓存 key：文本/语种/情绪任一不同就换一个文件")
    a = TC._tts_cache_path("こんばんは", "ja", "calm")
    b = TC._tts_cache_path("こんばんは", "ja", "calm")
    c = TC._tts_cache_path("こんばんは", "ja", "毒舌")
    d = TC._tts_cache_path("こんばんは", "zh", "calm")
    e = TC._tts_cache_path("おはよう", "ja", "calm")
    check("同样的参数 → 同一个文件", a == b, (a, b))
    check("换情绪 → 不同", a != c)
    check("换语种 → 不同", a != d)
    check("换文本 → 不同", a != e)
    check("文件名在缓存目录里", os.path.dirname(a) == TMP, a)

    print("[2] 修剪：按年龄删")
    put("old1.wav", 1000, age_s=60 * 86400)      # 60 天前
    put("old2.wav", 1000, age_s=50 * 86400)
    put("fresh.wav", 1000)
    n = TC.prune_tts_cache(max_mb=100, max_days=45)
    left = set(os.listdir(TMP))
    check("删掉超龄的", n == 2, (n, left))
    check("保留新的", "fresh.wav" in left, left)

    print("[3] 修剪：按总量删，但永远保留最近 3 条")
    for f in os.listdir(TMP):
        os.remove(os.path.join(TMP, f))
    names = []
    for i in range(6):
        put("k%d.wav" % i, 400 * 1024, age_s=(6 - i) * 600)   # k5 最新
        names.append("k%d.wav" % i)
    n = TC.prune_tts_cache(max_mb=1, max_days=45)               # 限 1MB，但 3 条×400KB 必须留
    left = set(os.listdir(TMP))
    check("最新 3 条保留", all(x in left for x in names[-3:]), left)
    check("更老的删掉了", not any(x in left for x in names[:3]), left)

    print("[4] 空目录 / 不存在的目录不炸")
    shutil.rmtree(TMP, ignore_errors=True)
    check("目录不存在时返回 0", TC.prune_tts_cache() == 0)

    print("[5] 启动流程不再清空缓存（源码级检查）")
    src = io.open(os.path.join(os.path.dirname(HERE), "src", "main.py"),
                  encoding="utf-8").read()
    check("main.py 启动时调的是 prune_tts_cache", "prune_tts_cache()" in src)
    # 只看真实调用（注释里提到这个名字是正常的，那是在说明历史）
    import re as _re
    calls = _re.findall(r"_tc\.clear_tts_cache\s*\(", src)
    check("main.py 不再调 clear_tts_cache", not calls, calls)
    check("clear_tts_cache 仍保留（清理面板要用）",
          "def clear_tts_cache" in io.open(
              os.path.join(os.path.dirname(HERE), "src", "tts_client.py"),
              encoding="utf-8").read())


    print("[6] 重放要复用原播放的参数（否则同进程内也命不中）")
    voice = io.open(os.path.join(os.path.dirname(HERE), "src", "ui", "wt-voice.js"),
                    encoding="utf-8").read()
    back = io.open(os.path.join(os.path.dirname(HERE), "src", "ui", "wt-backlog.js"),
                   encoding="utf-8").read()
    chat = io.open(os.path.join(os.path.dirname(HERE), "src", "ui", "wt-chat.js"),
                   encoding="utf-8").read()
    check("fetchVoice 记录 __lastVoiceReq", "__lastVoiceReq" in voice)
    check("回想有 setVoiceOnLast", "function setVoiceOnLast" in back)
    check("回想重放优先用 dataset.voice", "row.dataset.voice" in back)
    check("聊天收到回复后写回参数", "setVoiceOnLast(window.__lastVoiceReq)" in chat)
    check("重放不再写死 lang=ja", "&lang=ja&" not in back)
    check("有缓存命中日志", "TTS 缓存命中" in io.open(
        os.path.join(os.path.dirname(HERE), "src", "tts_client.py"),
        encoding="utf-8").read())


    print("[7] 缓存 key 含版本与采样参数（改参数后不会再放旧音频）")
    check("有版本号", isinstance(getattr(TC, "_CACHE_VERSION", None), int) and TC._CACHE_VERSION >= 2,
          getattr(TC, "_CACHE_VERSION", None))
    k1 = TC._tts_cache_path("テスト", "ja", "气喘吁吁")
    k2 = TC._tts_cache_path("テスト", "ja", "气喘吁吁")
    check("同参数同 key", k1 == k2)
    import copy
    old_prm = copy.deepcopy(TC.EMOTION_PARAMS["气喘吁吁"])
    TC.EMOTION_PARAMS["气喘吁吁"]["temperature"] = round(old_prm["temperature"] + 0.1, 2)
    k3 = TC._tts_cache_path("テスト", "ja", "气喘吁吁")
    TC.EMOTION_PARAMS["气喘吁吁"] = old_prm
    check("改温度后 key 变化", k3 != k1, (k1, k3))


    print("[8] 修剪时保留最近 3 条语音（重启也不清）")
    d = tempfile.mkdtemp(prefix="wa2_keep3_")
    TC._TTS_CACHE_DIR = d
    # 造 6 个文件，大小都超限，但最近 3 个必须留下
    for i in range(6):
        p = os.path.join(d, "c%d.wav" % i)
        io.open(p, "wb").write(b"x" * (400 * 1024))
        at = time.time() - (6 - i) * 600      # c5 最新
        os.utime(p, (at, at))
    TC.prune_tts_cache(max_mb=1, max_days=45)
    left = sorted(os.listdir(d))
    check("最新 3 条还在", all(("c%d.wav" % i) in left for i in (3, 4, 5)), left)
    check("更老的被删了", "c0.wav" not in left, left)

    print("[8b] 每个存档保留最近 10 条（2026-12-02：3 → 10）")
    check("KEEP_PER_SAVE == 10", getattr(TC, "KEEP_PER_SAVE", 0) == 10,
          getattr(TC, "KEEP_PER_SAVE", None))
    d3 = tempfile.mkdtemp(prefix="wa2_keep10_")
    TC._TTS_CACHE_DIR = d3
    saves = tempfile.mkdtemp(prefix="wa2_saves_")
    os.makedirs(os.path.join(saves, "sessions"), exist_ok=True)
    import characters as CH
    real_active = CH.active_dir
    real_sig, real_msig = TC._char_voice_sig, TC._model_sig
    CH.active_dir = lambda: saves
    TC._char_voice_sig = lambda: "test-sig"
    TC._model_sig = lambda: "test-model"
    msgs = []
    for i in range(12):
        msgs.append({"role": "assistant", "content": "テスト%dです" % i, "zh": "测试%d" % i,
                     "ja": "テスト%dです" % i, "emo": "calm"})
    io.open(os.path.join(saves, "sessions", "auto.json"), "w", encoding="utf-8").write(
        json.dumps({"messages": msgs}, ensure_ascii=False))
    # 第二笔存档只有 3 句（每档各算各的）
    io.open(os.path.join(saves, "sessions", "2.json"), "w", encoding="utf-8").write(
        json.dumps({"messages": [{"role": "assistant", "content": "別の台詞です", "zh": "另一句",
                                  "ja": "別の台詞です", "emo": "soft"}]}, ensure_ascii=False))
    try:
        keep = TC._recent_keep_paths()
    finally:
        CH.active_dir = real_active

    def _p(i):
        txt = TC._smooth_ja(TC.normalize_ja_names("テスト%dです" % i))
        return TC._tts_cache_path(txt, "ja", "calm")

    check("第一档算出 10 条", sum(1 for i in range(12) if _p(i) in keep) == 10, len(keep))
    check("保留的是最近 10 条（最后一条在内）", _p(11) in keep and _p(2) in keep, len(keep))
    check("更早的两条不在保护集", _p(0) not in keep and _p(1) not in keep)
    check("第二档也算进保护集（各档各算）", len(keep) == 11, len(keep))

    # 受保护的文件：超龄 + 超量都不删；没保护的超龄文件照删
    prot = sorted(keep)[0]
    io.open(prot, "wb").write(b"x" * (400 * 1024))
    os.utime(prot, (time.time() - 60 * 86400,) * 2)
    old = os.path.join(d3, "old.wav")
    io.open(old, "wb").write(b"x" * 1000)
    os.utime(old, (time.time() - 60 * 86400,) * 2)
    for i in range(4):
        p = os.path.join(d3, "big%d.wav" % i)
        io.open(p, "wb").write(b"x" * (400 * 1024))
        os.utime(p, (time.time() - (4 - i) * 600,) * 2)
    real_keep_fn, TC._recent_keep_paths = TC._recent_keep_paths, (lambda: {prot})
    try:
        TC.prune_tts_cache(max_mb=1, max_days=45)
    finally:
        TC._recent_keep_paths = real_keep_fn
    left = set(os.listdir(d3))
    check("受保护的超龄文件不被删", os.path.basename(prot) in left, sorted(left))
    check("没保护的超龄文件被删", "old.wav" not in left, sorted(left))
    TC._char_voice_sig, TC._model_sig = real_sig, real_msig
    shutil.rmtree(d3, ignore_errors=True)
    shutil.rmtree(saves, ignore_errors=True)

    print("[9] 命中缓存时不去加载/切换权重（2026-11-22「回想重放又要重新加载」）")
    d2 = tempfile.mkdtemp(prefix="wa2_hit_")
    TC._TTS_CACHE_DIR = d2
    hp = TC._tts_cache_path("テスト用の文です", "ja", "calm")
    os.makedirs(os.path.dirname(hp), exist_ok=True)
    io.open(hp, "wb").write(b"FAKE-CACHED")
    calls = {"n": 0}
    real_ensure, real_ready, real_post = TC._ensure_char_model, TC._ready, TC._post

    def _counting():
        calls["n"] += 1
        return True

    TC._ensure_char_model = _counting
    TC._post = lambda *a, **k: b"NEW-AUDIO"
    TC._ready = True
    try:
        data = TC._synthesize_inner("テスト用の文です", "ja", 3000, "calm", port=0)
    finally:
        TC._ensure_char_model, TC._ready, TC._post = real_ensure, real_ready, real_post
    check("命中时直接返回缓存", data == b"FAKE-CACHED", data)
    check("命中时没调 _ensure_char_model（不切权重）", calls["n"] == 0, calls["n"])
    check("命中时记下本次缓存 key（回传给前端存进历史）",
          TC.last_cache_key() == os.path.basename(hp)[:-4], TC.last_cache_key())

    os.remove(hp)
    calls["n"] = 0
    TC._ensure_char_model = _counting
    TC._post = lambda *a, **k: b"NEW-AUDIO"
    TC._ready = True
    try:
        TC._synthesize_inner("别の未缓存文本です", "ja", 50, "calm", port=0)
    finally:
        TC._ensure_char_model, TC._ready, TC._post = real_ensure, real_ready, real_post
    check("没缓存时才去切权重", calls["n"] == 1, calls["n"])
    shutil.rmtree(d2, ignore_errors=True)

    print("[10] 按缓存 key 直取（存档里存了 voice.key，重开程序也能一次命中）")
    d4 = tempfile.mkdtemp(prefix="wa2_key_")
    TC._TTS_CACHE_DIR = d4
    k = "0123456789abcdef0123"
    kp = os.path.join(d4, k + ".wav")
    io.open(kp, "wb").write(b"WAV")
    check("合法 key 能找到文件", TC.cache_path_for_key(k) == kp)
    check("不存在的 key 返回空", TC.cache_path_for_key("abcdef0123456789abcd") == "")
    check("非法 key（路径穿越）返回空", TC.cache_path_for_key("../../etc/passwd") == "")
    shutil.rmtree(d4, ignore_errors=True)

    print("[11] 情绪标签对不上时，按其它情绪变体找同一句的缓存")
    d5 = tempfile.mkdtemp(prefix="wa2_emo_")
    TC._TTS_CACHE_DIR = d5
    txt = "テスト用の台詞です"
    hp2 = TC._tts_cache_path(txt, "ja", "气喘吁吁")          # 当初按这个情绪合成
    os.makedirs(os.path.dirname(hp2), exist_ok=True)
    io.open(hp2, "wb").write(b"CLEAN-CACHED")
    calls2 = {"n": 0}
    real_ensure2, real_ready2, real_post2 = TC._ensure_char_model, TC._ready, TC._post
    TC._ensure_char_model = lambda: (calls2.__setitem__("n", calls2["n"] + 1) or True)
    TC._ready = True
    TC._post = lambda *a, **k: b"NEW"
    try:
        got = TC._synthesize_inner(txt, "ja", 3000, "哭腔", port=0)   # 存档里标的情绪
    finally:
        TC._ensure_char_model, TC._ready, TC._post = real_ensure2, real_ready2, real_post2
    check("情绪变体命中（哭腔→气喘吁吁 的旧缓存）", got == b"CLEAN-CACHED", got)
    check("情绪变体命中时也不切权重", calls2["n"] == 0, calls2["n"])
    check("命中变体时把实际 key 回传", TC.last_cache_key() == os.path.basename(hp2)[:-4],
          TC.last_cache_key())
    shutil.rmtree(d5, ignore_errors=True)

    print("[12] 不加载模型、不拿合成锁也能查缓存（重放排队问题）")
    d6 = tempfile.mkdtemp(prefix="wa2_probe_")
    TC._TTS_CACHE_DIR = d6
    txt2 = "プローブ用の台詞"
    hp3 = TC._tts_cache_path(TC._smooth_ja(TC.normalize_ja_names(txt2)), "ja", "气喘吁吁")
    os.makedirs(os.path.dirname(hp3), exist_ok=True)
    io.open(hp3, "wb").write(b"PROBED")
    real_ready3 = TC._ready
    TC._ready = False
    try:
        got2 = TC.probe_cache(txt2, "ja", "哭腔")
        miss2 = TC.probe_cache("存在しない台詞", "ja", "calm")
    finally:
        TC._ready = real_ready3
    check("模型没就绪时也能命中缓存", got2 == b"PROBED", got2)
    check("找不到时返回空", miss2 == b"", miss2)
    shutil.rmtree(d6, ignore_errors=True)

    print("[13] 停顿读点：结巴/重复的「、」要保留（2026-12-02「……そ、そうだよ」没停顿）")
    stutter = TC._smooth_ja("……そ、そうだよ")
    wordy = TC._smooth_ja("宝物、ね。……そう、呼べるのは、まだ、先の話だろ")
    check("结巴读点保留", stutter == "……そ、そうだよ", stutter)
    check("词间读点保留", wordy == "宝物、ね。……そう、呼べるのは、まだ、先の話だろ", wordy)
    check("结巴保留读点算停顿标记",
          TC._has_pause_mark("……そ、そう") and not TC._has_pause_mark("今日はいい天気ですね"))
    # 2026-12-03：省略号不再算停顿标记（否则 96% 带「…」的台词都会被 cut5/0.28 剁碎，语调变平）
    check("省略号不再单独触发 cut5/0.28", not TC._has_pause_mark("そうなんだ……"))
    real_hp = TC._has_pause_mark
    TC._has_pause_mark = lambda t: False
    try:
        old_key = TC._tts_cache_path("……そ、そうだよ", "ja", "calm")
    finally:
        TC._has_pause_mark = real_hp
    new_key = TC._tts_cache_path("……そ、そうだよ", "ja", "calm")
    check("带停顿的句子换新 key（不复用旧的无停顿音频）", old_key != new_key)

    print("[14] 停顿句按 cut5 切段并加长句间静音（才会真的停）")
    d7 = tempfile.mkdtemp(prefix="wa2_cut_")
    TC._TTS_CACHE_DIR = d7
    captured = {}
    real_ready4, real_ensure4, real_post4 = TC._ensure_char_model, TC._ready, TC._post
    real_peak4, real_pick4 = getattr(TC, "_wav_peak", None), TC.pick_ref
    TC._ready = True
    TC._ensure_char_model = lambda: True
    TC._wav_peak = lambda b: 10000
    TC.pick_ref = lambda emo, target=None: (os.path.join(d7, "ref.wav"), "")

    def fake_post(url, timeout=None, port=0):
        captured["url"] = url
        return b"FAKE"

    TC._post = fake_post
    try:
        TC._synthesize_inner("……そ、そうだよ", "ja", 3000, "calm", port=0)
    finally:
        TC._ensure_char_model, TC._ready, TC._post = real_ensure4, real_ready4, real_post4
        if real_peak4 is not None:
            TC._wav_peak = real_peak4
        TC.pick_ref = real_pick4
    from urllib.parse import urlparse as _up, parse_qs as _pq
    _q = _pq(_up(captured.get("url", "")).query) if captured.get("url") else {}
    check("停顿句 text_split_method=cut5",
          (_q.get("text_split_method") or [""])[0] == "cut5", _q.get("text_split_method"))
    check("停顿句句间静音加长到 0.28s",
          (_q.get("fragment_interval") or [""])[0] == "0.28", _q.get("fragment_interval"))
    check("送进模型的文本保留结巴读点",
          "そ、そ" in (_q.get("text") or [""])[0], _q.get("text"))
    shutil.rmtree(d7, ignore_errors=True)

    print("[14.5] 普通逗号句不强制切段（cut0，交给模型自己停）")
    d75 = tempfile.mkdtemp(prefix="wa2_comma_")
    TC._TTS_CACHE_DIR = d75
    captured2 = {}
    real_ready5, real_ensure5, real_post5 = TC._ready, TC._ensure_char_model, TC._post
    real_peak5, real_pick5 = getattr(TC, "_wav_peak", None), TC.pick_ref
    TC._ready = True
    TC._ensure_char_model = lambda: True
    TC._wav_peak = lambda b: 10000
    TC.pick_ref = lambda emo, target=None: (os.path.join(d75, "ref.wav"), "")

    def fake_post5(url, timeout=None, port=0):
        captured2["url"] = url
        return b"FAKE"

    TC._post = fake_post5
    try:
        TC._synthesize_inner("はい、そうですね。", "ja", 3000, "calm", port=0)
    finally:
        TC._ready, TC._ensure_char_model, TC._post = real_ready5, real_ensure5, real_post5
        if real_peak5 is not None:
            TC._wav_peak = real_peak5
        TC.pick_ref = real_pick5
    from urllib.parse import urlparse as _up5, parse_qs as _pq5
    _q5 = _pq5(_up5(captured2.get("url", "")).query) if captured2.get("url") else {}
    check("逗号句 text_split_method=cut0",
          (_q5.get("text_split_method") or [""])[0] == "cut0", _q5.get("text_split_method"))
    check("送进模型的文本保留逗号",
          "、" in (_q5.get("text") or [""])[0], _q5.get("text"))
    shutil.rmtree(d75, ignore_errors=True)

    print("[13] 默认读音表：角色没有 pronunciation.json 也要读对名字")
    TC._NAME_CACHE = {"path": "", "mtime": 0, "pairs": []}
    TC._voice_char = ""
    _nm = TC.normalize_ja_names("北原春希はそう言った。")
    check("春希 → はるき（内置默认表兜底）", "はるき" in _nm and "春希" not in _nm, _nm)

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
