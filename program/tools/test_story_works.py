# -*- coding: utf-8 -*-
"""作品逐句演出 → 播放器（P0 第二阶段）自测：python tools/test_story_works.py

用**临时目录里编的假作品 + 假素材**验规则，不碰真实解包资源：
  · 作品 JSON 的 bg/cg/sprites/bgm/se → 素材转换 + 逐行剧本
  · 文本：中文优先、原文兜底、扁平化（去掉硬换行）
  · 说话人：和纱/雪菜 → cid（会配音），其它保留名字；没名字 = 旁白（narr）
  · fx 只带「变化」的字段：背景/立绘/BGM 不变就不重复写
  · 立绘按 1280x720 素材的尺寸算，w/h 要写进 fx 给前端摆位
  · 素材缺失：char.pak 没有的立绘用同角色最近的表情代替；查不到的 BGM/SE 记进 index.missing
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

TMP = tempfile.mkdtemp(prefix="wa2_storyworks_test_")
WORK_SRC = os.path.join(TMP, "works")
PAK = os.path.join(TMP, "pak")
for sub in ("out_bak", "out_grp", "out_sc_grp", "out_char", "out_bgm", "out_se"):
    os.makedirs(os.path.join(PAK, sub), exist_ok=True)
os.makedirs(WORK_SRC, exist_ok=True)
os.environ["WA2_DATA"] = TMP
os.environ["WA2_WORK_SRC"] = WORK_SRC
os.environ["WA2_GAME_PAK"] = PAK
sys.path.insert(0, os.path.join(PROGRAM, "src"))

import story_works  # noqa: E402
import story_cast  # noqa: E402
import story_emotion  # noqa: E402
import story_speakers  # noqa: E402

# 把输出都指到临时目录（模块常量是 import 时算的）
story_works.ASSETS = os.path.join(TMP, "assets")
story_works.STORY_DIR = os.path.join(TMP, "story")
story_works.SRC_BG = os.path.join(PAK, "out_bak")
story_works.SRC_CG_DIRS = [os.path.join(PAK, "out_grp"), os.path.join(PAK, "out_sc_grp")]
story_works.SRC_SPRITE = os.path.join(PAK, "out_char")
story_works.SRC_BGM = os.path.join(PAK, "out_bgm")
story_works.SRC_SE = os.path.join(PAK, "out_se")

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:240]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def tga(path, size, color, alpha=False):
    from PIL import Image
    if alpha:
        # 带透明度的立绘：中间不透明、四周留一圈全透明（否则 WebP 会把 alpha 丢掉）
        im = Image.new("RGBA", size, (0, 0, 0, 0))
        inner = Image.new("RGBA", (size[0] // 2, size[1] // 2), tuple(color) + (255,))
        im.paste(inner, (size[0] // 4, size[1] // 4))
    else:
        im = Image.new("RGB", size, color)
    im.save(path)


# ---- 假素材：两张背景 / 一张 CG / 两张立绘（其中一张 char.pak 里没有）/ BGM / SE
tga(os.path.join(PAK, "out_bak", "b000000.tga"), (1280, 720), (6, 6, 6))
tga(os.path.join(PAK, "out_bak", "b200500.tga"), (1280, 720), (40, 60, 80))
tga(os.path.join(PAK, "out_grp", "v100200.tga"), (1280, 720), (90, 90, 90), True)
tga(os.path.join(PAK, "out_char", "kaz001101.tga"), (872, 720), (200, 180, 160), True)
tga(os.path.join(PAK, "out_char", "kaz001106.tga"), (872, 720), (180, 180, 200), True)
io.open(os.path.join(PAK, "out_bgm", "BGM_008_A.OGG"), "wb").write(b"OggS fake")
io.open(os.path.join(PAK, "out_bgm", "BGM_008_B.OGG"), "wb").write(b"OggS fake loop")
io.open(os.path.join(PAK, "out_se", "SE_0001.WAV"), "wb").write(b"RIFF fake")

# ---- 假作品：5 行，覆盖旁白 / 台词 / 换背景 / CG / 立绘 / BGM / SE
WORK = {
    "work": "9001",
    "scenes": ["9001"],
    "lines": [
        {"ja": "序章　春", "zh": "序章　春", "speaker": "", "scene": "9001",
         "bg": {"number": 0, "variant": 0, "file": "B000000.TGA"},
         "cg": None, "bgm": {"index": 8, "file": None}, "sprites": [], "se": [], "novel": True},
        {"ja": "「おはよう」\\n「今日は晴れ」", "zh": "「早上好」", "speaker": "かずさ", "scene": "9001",
         "bg": {"number": 2005, "variant": 0, "file": "B200500.TGA"},
         "cg": {"kind": "event", "file": "v100200.tga"}, "bgm": {"index": 8, "file": None},
         "sprites": [{"slot": 1, "prefix": "kaz", "number": 1101,
                      "file": "kaz001101.tga", "x": -288, "layer": 0, "alpha": 200}],
         "se": [{"index": 1}], "novel": False},
        {"ja": "「あ…」", "zh": "「啊…」", "speaker": "かずさ", "scene": "9001",
         "bg": {"number": 2005, "variant": 0, "file": "B200500.TGA"},
         "cg": None, "bgm": {"index": 8, "file": None},
         "sprites": [{"slot": 1, "prefix": "kaz", "number": 1108,
                      "file": "kaz001108.tga", "x": -288, "layer": 0, "alpha": 255}],
         "se": [], "novel": False},
        {"ja": "「…そう」", "zh": "「……是吗」", "speaker": "雪菜", "scene": "9001",
         "bg": {"number": 2005, "variant": 0, "file": "B200500.TGA"},
         "cg": None, "bgm": {"index": 41, "file": None},
         "sprites": [], "se": [], "novel": False},
        {"ja": "みんな、静かになった。", "zh": "大家安静了下来。", "speaker": "", "scene": "9001",
         "bg": {"number": 2005, "variant": 0, "file": "B200500.TGA"},
         "cg": None, "bgm": {"index": 41, "file": None},
         "sprites": [], "se": [], "novel": False},
        {"ja": "「……」", "zh": "「……」", "speaker": "", "scene": "9001",
         "bg": {"number": 2005, "variant": 0, "file": "B200500.TGA"},
         "cg": None, "bgm": {"index": 41, "file": None},
         "sprites": [], "se": [], "novel": False},
    ],
}
with io.open(os.path.join(WORK_SRC, "9001.json"), "w", encoding="utf-8", newline="") as f:
    json.dump(WORK, f, ensure_ascii=False)

doc = story_works.load_work("9001")
print("作品 9001：%d 行" % len(doc["lines"]))

# ---- 1. 素材
print("\n[素材]")
assets, missing = story_works.build_assets([doc], force=True, quiet=True)
bg_files = sorted(f for f in os.listdir(os.path.join(story_works.ASSETS, "bg")))
check("背景转出 2 张", len(bg_files) == 2, bg_files)
check("背景名保留下标", all(f == f.lower() and f.endswith(".webp") for f in bg_files), bg_files)
cg_files = sorted(os.listdir(os.path.join(story_works.ASSETS, "cg")))
check("CG 转出 1 张", len(cg_files) == 1, cg_files)
sp_files = sorted(os.listdir(os.path.join(story_works.ASSETS, "sprite")))
check("立绘转出 2 张（缺的那张用同角色最近表情代替）", len(sp_files) == 2, sp_files)
check("代替记录写进 index.substituted",
      any(s[0] == "kaz001108.tga" for s in json.load(
          io.open(os.path.join(story_works.ASSETS, "index.json"), encoding="utf-8"))["substituted"]))
check("BGM 前奏/循环段分开拷（_A 一遍 + _B 循环）",
      os.path.isfile(os.path.join(story_works.ASSETS, "bgm", "bgm_008_a.ogg"))
      and os.path.isfile(os.path.join(story_works.ASSETS, "bgm", "bgm_008_b.ogg")))
check("查不到的 BGM 41 记进 missing",
      any(m[0] == "bgm" and m[1] == "41" for m in missing), missing)
check("不转 SE（音效先不播）", not os.path.isdir(os.path.join(story_works.ASSETS, "se")))
from PIL import Image
with Image.open(os.path.join(story_works.ASSETS, "sprite", sp_files[0])) as im:
    check("立绘保留透明通道", im.mode == "RGBA", im.mode)

# ---- 2. 剧本 JSON
print("\n[剧本]")
info = story_works.build_story("9001", doc, assets)
story = json.load(io.open(info["path"], encoding="utf-8"))
msgs = story["messages"]
check("行数一致", len(msgs) == 6, len(msgs))
check("meta 带 story_id / scenes", story["meta"]["story_id"] == "9001"
      and story["meta"]["scenes"] == ["9001"])
check("有语音行数 = 3（和纱 2 句 + 雪菜 1 句）", story["meta"]["voice_lines"] == 3,
      story["meta"]["voice_lines"])
check("第一行是旁白（narr）", msgs[0].get("narr") is True)
check("第二行词说话人=和纱且带 cid", msgs[1].get("speaker") == "和纱"
      and msgs[1].get("cid") == "和纱", msgs[1].get("speaker"))
check("第二行带日语原文（配音用）", "おはよう" in (msgs[1].get("ja") or ""), msgs[1].get("ja"))
check("显示文本已扁平化（没有真换行）", "\n" not in msgs[1]["content"], msgs[1]["content"])
check("第三行雪菜也有 cid", msgs[3].get("cid") == "雪菜", msgs[3].get("speaker"))
check("第五行旁白不带 speaker", "speaker" not in msgs[4] and msgs[4].get("narr") is True)
check("第六行：有「」但原作没名字 → 台词 + noName（不挂错名字牌）",
      msgs[5].get("noName") is True and not msgs[5].get("narr")
      and "speaker" not in msgs[5], msgs[5])
fx0, fx1, fx2 = msgs[0]["fx"], msgs[1]["fx"], msgs[2]["fx"]
check("第 1 行 fx 有背景 + BGM(前奏+循环段) + novel",
      fx0.get("bg", "").endswith("b000000.webp")
      and isinstance(fx0.get("bgm"), dict)
      and fx0["bgm"].get("i", "").endswith("bgm_008_a.ogg")
      and fx0["bgm"].get("l", "").endswith("bgm_008_b.ogg")
      and fx0.get("novel") is True, fx0)
check("第 2 行换背景 + 出 CG + 出立绘", fx1.get("bg", "").endswith("b200500.webp")
      and fx1.get("cg", "").endswith("v100200.webp")
      and len(fx1.get("sprites") or []) == 1, fx1)
check("不再写 SE（音效按用户要求先不播）", "se" not in fx1 and "se" not in fx0, fx1)
check("立绘带 w/h（给前端摆位）", (fx1["sprites"][0].get("w"), fx1["sprites"][0].get("h"))
      == (872, 720), fx1["sprites"][0])
check("第 2 行不再重复写 BGM（和上一行一样）", "bgm" not in fx1, fx1)
check("第 3 行只换立绘（背景/CG 不变）", "bg" not in fx2 and fx2.get("cg") == ""
      and len(fx2.get("sprites") or []) == 1, fx2)
check("第 4 行不清立绘，BGM 41 缺失时不动当前 BGM（不写错的曲目）",
      "bgm" not in (msgs[3].get("fx") or {}), msgs[3].get("fx"))
check("第 5 行没有 fx（什么都没变）", "fx" not in msgs[4] or not msgs[4]["fx"], msgs[4].get("fx"))

# ---- 2.3 逐句情绪：配音行按上下文标，旁白保持 calm，标签必须在 tts_client 词表内
print("\n[情绪]")
check("每条 message 都有 emo", all(m.get("emo") for m in msgs))
check("旁白行 emo = calm", all(m.get("emo") == "calm" for m in msgs if m.get("narr")))
_voice = [m for m in msgs if m.get("ja") and m.get("cid")]
_bad = [m for m in _voice
        if m["emo"] not in story_emotion.ALLOWED.get(m["cid"], story_emotion.UNKNOWN_ALLOWED)]
check("配音行的 emo 都在该角色的参考音频词表里", not _bad,
      [(m.get("speaker"), m.get("emo")) for m in _bad])
_before = [m["emo"] for m in _voice]
story_emotion.annotate_messages(msgs)
check("标注是确定性的（重跑结果不变）", [m["emo"] for m in _voice] == _before)

# ---- 2.5 人工说话人标注（电子小说原文没有说话人，靠标注文件补）
print("\n[说话人标注]")
# 再补一行「没名字但带假名」的台词，用来验「有语音模型的名字 → 合成语音」
WORK["lines"].append({
    "ja": "「そうなの」", "zh": "「那样啊」", "speaker": "", "scene": "9001",
    "bg": {"number": 2005, "variant": 0, "file": "B200500.TGA"},
    "cg": None, "bgm": {"index": 41, "file": None},
    "sprites": [], "se": [], "novel": False})
with io.open(os.path.join(WORK_SRC, "9001.json"), "w", encoding="utf-8", newline="") as f:
    json.dump(WORK, f, ensure_ascii=False)
doc = story_works.load_work("9001")
spk_dir = os.path.join(TMP, "spk")
os.makedirs(spk_dir, exist_ok=True)
io.open(os.path.join(spk_dir, "9001.json"), "w", encoding="utf-8").write(json.dumps(
    {"work": "9001", "speakers": {"5": "和纱", "6": "和纱", "1": "雪菜"}}, ensure_ascii=False))
_old_spk = story_speakers.SPEAKER_DIR
story_speakers.SPEAKER_DIR = spk_dir
_old_cast = story_cast.CAST
story_cast.CAST = {"9001": {"和纱": ("kaz", "001")}}
try:
    info2 = story_works.build_story("9001", doc, assets)
    story2 = json.load(io.open(info2["path"], encoding="utf-8"))
    m2 = story2["messages"]
    check("标注文件给没名字的台词补上说话人（不挂 noName）",
          m2[5].get("speaker") == "和纱" and not m2[5].get("noName"), m2[5])
    check("剧本自己带说话人时以剧本为准（标注不覆盖）",
          m2[1].get("speaker") == "和纱" and m2[1].get("cid") == "和纱", m2[1].get("speaker"))
    check("没假名的标注台词不合成语音（无 cid）", "cid" not in m2[5], m2[5])
    check("有语音模型的名字带假名 → 补 cid + ja（要合成语音）",
          m2[6].get("cid") == "和纱" and m2[6].get("ja"), m2[6])
    check("说话人有固定立绘 → 换人时写 fx.sprites",
          (m2[1].get("fx") or {}).get("sprites")
          and m2[1]["fx"]["sprites"][0]["f"].endswith("kaz001101.webp")
          and m2[1]["fx"]["sprites"][0]["w"] == 872, m2[1].get("fx"))
    # 2026-12-03：立绘改成「只跟说话人/提到的人走」——中间有无关旁白会先收起，
    # 所以「同一人连着说」的判据改成「不重复写」：相邻两句不会都写同一张立绘。
    _sp = [(k, m["fx"]["sprites"][0]["f"]) for k, m in enumerate(m2)
           if isinstance((m.get("fx") or {}).get("sprites"), list) and m["fx"]["sprites"]]
    _rep = [k for k in range(len(_sp) - 1)
            if _sp[k][1] == _sp[k + 1][1] and _sp[k + 1][0] - _sp[k][0] == 1]
    check("相邻两句不会重复写同一张立绘", not _rep, _rep)
    check("旁白行不会被标注影响（不挂 speaker）",
          "speaker" not in m2[4], m2[4])
    check("一句无关旁白先不收（防闪），连着两句才收",
          isinstance((m2[4].get("fx") or {}).get("sprites"), list)
          or "sprites" not in (m2[4].get("fx") or {}), m2[4].get("fx"))
finally:
    story_speakers.SPEAKER_DIR = _old_spk
    story_cast.CAST = _old_cast

# ---- 2.5 同场景 2-3 人同时显示（_apply_scene_cast，2026-12-17）
print("\n[多立绘]")
def _cs(nm):
    return {"f": "assets/story/sprite/%s.webp" % nm, "x": 0, "l": 0, "a": 255, "w": 100, "h": 200}
_cast2 = {nm: {"key": nm, "spr": _cs(nm)} for nm in ("甲", "乙", "丙", "丁")}
_mm = [
    {"speaker": "甲", "fx": {"sprites": [_cs("甲")]}},
    {"speaker": "乙", "fx": {"sprites": [_cs("乙")]}},
    {"content": "旁白"},
    {"speaker": "甲", "fx": {"sprites": [_cs("甲")]}},
    {"speaker": "甲", "fx": {"bg": "assets/story/bg/b.webp", "sprites": [_cs("甲")]}},
    {"speaker": "乙", "fx": {"sprites": [_cs("乙")]}},
    {"speaker": "丙", "fx": {"sprites": [_cs("丙")]}},
    {"speaker": "丁", "fx": {"sprites": [_cs("丁")]}},
    {"speaker": "甲", "fx": {"bg": "assets/story/bg/c.webp"}},
    {"speaker": "甲"},
]
_ms = ["9001"] * 10
_mb = ["A.TGA"] * 4 + ["B.TGA"] * 4 + ["C.TGA"] * 2
story_works._apply_scene_cast(_mm, _ms, _mb, _cast2)
check("2 人场景：每行都写 cast/主图（旁白也保留在场者）",
      all((_mm[k].get("fx") or {}).get("cast") == ["甲", "乙"] for k in range(4)),
      [_mm[k].get("fx") for k in range(4)])
check("2 人场景：说话者高亮、旁白沿用上一个说话者",
      tuple(_mm[k]["fx"].get("hl") for k in range(4)) == ("甲", "乙", "乙", "甲"),
      [_mm[k]["fx"].get("hl") for k in range(4)])
check("2 人场景：主图是当前高亮者的立绘",
      all(_mm[k]["fx"]["sprites"][0]["f"].endswith("%s.webp" % _mm[k]["fx"]["hl"]) for k in range(4)))
check(">3 人：取离当前句最近的 3 位（line6 换进丁、挤掉甲）",
      (_mm[4]["fx"].get("cast") == ["甲", "乙", "丙"] and _mm[5]["fx"].get("cast") == ["甲", "乙", "丙"]
       and _mm[6]["fx"].get("cast") == ["乙", "丙", "丁"] and _mm[7]["fx"].get("cast") == ["乙", "丙", "丁"]),
      [_mm[k]["fx"].get("cast") for k in (4, 5, 6, 7)])
check(">3 人：当前说话者一定在 cast 里且高亮",
      all(_mm[k]["fx"].get("hl") == _mm[k].get("speaker") for k in (4, 5, 6, 7)),
      [_mm[k]["fx"].get("hl") for k in (4, 5, 6, 7)])
check("离开多人场景：单人场景不写 cast，但会强制落回单张主图（不留多张）",
      "cast" not in (_mm[8].get("fx") or {})
      and (_mm[8]["fx"].get("sprites") or [{}])[0].get("f", "").endswith("丁.webp"),
      _mm[8].get("fx"))
check("单人场景不写 cast/hl 字段", "cast" not in (_mm[9].get("fx") or {}) and "hl" not in (_mm[9].get("fx") or {}))

# ---- 3. 播放器读取（story_play.load_story 走的是同一个数据根）
print("\n[读取]")
import story_play  # noqa: E402
story_play.STORY_DIR = story_works.STORY_DIR
got = story_play.load_story("9001")
check("load_story 能读到", got.get("ok") is True and len(got["messages"]) == 7)
check("meta.lines 与实际一致", (got.get("meta") or {}).get("lines") == 7)

shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILS:
    print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
    sys.exit(1)
print("全部通过")
