# -*- coding: utf-8 -*-
"""合成参数自测：短句整句合成、长句才切分、情绪参数表完整。

不真的调模型：把 tts_client._post 换成假的，抓它发出去的查询串。
    cd program && .\\build_env\\venv\\Scripts\\python.exe tools\\test_tts_params.py
"""
import os
import sys
import urllib.parse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
# 角色目录指到部署目录，否则 refs 为空、synthesize 会提前返回
os.environ.setdefault("WA2_USER_DIR", os.path.join(os.path.dirname(HERE), "build_env"))

import tts_client as TC  # noqa: E402

# 缓存目录指到临时目录，否则同文本会直接命中缓存、根本发不出请求
import tempfile
TC._TTS_CACHE_DIR = tempfile.mkdtemp(prefix="wa2_ttsp_")

FAILS = []
CAPTURED = {}


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:220]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def fake_post(path, timeout=30):
    CAPTURED["q"] = dict(urllib.parse.parse_qs(path.split("?", 1)[1]))
    return b"RIFF" + b"0" * 100


def main():
    TC._ready = True
    TC._post = fake_post
    TC._ensure_char_model = lambda: True
    TC._ref_cache = {"气喘吁吁": [("/tmp/x.wav", "いいからそのまま")],
                     "calm": [("/tmp/y.wav", "最初から言ってる。別に、嫌じゃないって")]}

    print("[1] 短句整句合成（没停顿标点时 40 字以内不切分）")
    TC.synthesize("そのゆびつよすぎいたいのに", "ja", emo="气喘吁吁")
    q = CAPTURED.get("q") or {}
    check("短句用 cut0", (q.get("text_split_method") or [""])[0] == "cut0", q.get("text_split_method"))
    check("短句确实发了请求", bool(q))
    CAPTURED.clear()
    TC.synthesize("……そ、そうだよ", "ja", emo="calm")
    q = CAPTURED.get("q") or {}
    check("带结巴读点的短句用 cut5（要停顿）",
          (q.get("text_split_method") or [""])[0] == "cut5", q.get("text_split_method"))
    check("停顿句句间静音 0.28s", (q.get("fragment_interval") or [""])[0] == "0.28",
          q.get("fragment_interval"))
    check("送进模型的文本保留结巴读点", "そ、そ" in (q.get("text") or [""])[0], q.get("text"))

    print("[2] 切分：有句末标点/长句按句切（2026-12-03 省略号不再触发，恢复 11 月行为）")
    long_text = "まって、まだ、はなす、の、いや…っ、" * 3
    CAPTURED.clear()
    TC.synthesize(long_text, "ja", emo="气喘吁吁")
    q = CAPTURED.get("q") or {}
    # 保留读点后，短句一律 cut0 交给模型自己停（2026-12-11「逗号不停顿」修复）
    check("≤70 字且没有结巴读点的句子用 cut0",
          (q.get("text_split_method") or [""])[0] == "cut0",
          (len((q.get("text") or [""])[0]), q.get("text_split_method")))
    CAPTURED.clear()
    TC.synthesize("これは、テスト。もう、いいのか。", "ja", emo="calm")
    q = CAPTURED.get("q") or {}
    check("有「。」的短句也用 cut0（不再按逗号切碎）",
          (q.get("text_split_method") or [""])[0] == "cut0",
          (q.get("text_split_method"), q.get("text")))
    check("句间停顿 0.15s", (q.get("fragment_interval") or [""])[0] == "0.15",
          q.get("fragment_interval"))
    check("发出去的文本保留读点",
          "、" in (q.get("text") or [""])[0], (q.get("text") or [""])[0])
    CAPTURED.clear()
    TC.synthesize("これは、テストです。" * 9, "ja", emo="calm")
    q = CAPTURED.get("q") or {}
    check(">70 字且带句末标点用 cut3（只在句末切）",
          (q.get("text_split_method") or [""])[0] == "cut3",
          (len((q.get("text") or [""])[0]), q.get("text_split_method")))

    print("[3] 情绪参数表覆盖公开提示词里的全部标签")
    for _emo in ("calm", "soft", "毒舌", "撒娇", "哭腔", "调侃吐槽", "问句",
                 "沉重", "紧张", "激动", "委屈巴巴", "自怨自艾", "故作轻松", "气喘吁吁"):
        check("%s 有采样参数" % _emo, _emo in TC.EMOTION_PARAMS)

    print("[4] 请求里带上了参考音频与文本")
    CAPTURED.clear()
    TC.synthesize("はぁ…っ、あ、ん…っ", "ja", emo="气喘吁吁")
    q = CAPTURED.get("q") or {}
    check("有 ref_audio_path", bool(q.get("ref_audio_path")), q)
    check("有 prompt_text", bool(q.get("prompt_text")), q)
    check("prompt_lang 是 ja", (q.get("prompt_lang") or [""])[0] == "ja", q.get("prompt_lang"))

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
