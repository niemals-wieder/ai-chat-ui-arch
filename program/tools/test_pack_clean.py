# -*- coding: utf-8 -*-
"""打包内容清理自测（不联网、不碰真实角色数据）。

跑法：
    cd program
    build_env/venv/Scripts/python.exe tools/test_pack_clean.py

验的是：
  1. pack_clean.is_excluded_dir 认得出 voice 下的私有语音类别 / portrait 下的私有套装；
  2. clean_character 会删掉私有语音目录、私有套装立绘、提示词私有段落，别的内容不动；
  3. 清理是幂等的，第二次不再改；
  4. 打包工具 pack_assets.copy_characters 也会过滤私有内容并把提示词洗掉；
  5. clean_prompt_text 只删私有段落/露骨句，不误删普通台词。

注意：具体名单来自项目外的本地扩展包（pack_private.py），公开仓库里没有名单。
本测试用「注入假名单」的方式验证机制本身，不依赖真实私有素材。
"""
import os
import re
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PROGRAM, "src"))
sys.path.insert(0, os.path.join(PROGRAM, "tools"))

import pack_clean  # noqa: E402
import pack_assets  # noqa: E402

FAILS = []

# ---- 注入假名单（不改动真实名单，测完即弃）----
VOICE_PRIV = {"私语A", "私语B"}
PORTRAIT_PRIV = ("私有套装",)
SECTION_PRIV = ("私密段",)
KEY_PRIV = ("私密词", "露骨句")
FILTER_PRIV = KEY_PRIV + ("私密拟声",)
for _mod in (pack_clean, pack_assets):
    _mod.PRIVATE_VOICE_DIRS = set(VOICE_PRIV)
    _mod.PRIVATE_PORTRAIT_MARKS = tuple(PORTRAIT_PRIV)
    _mod.PRIVATE_PROMPT_SECTIONS = tuple(SECTION_PRIV)
    _mod.PRIVATE_PROMPT_KEYS = tuple(KEY_PRIV)
pack_assets.PRIVATE_FILTER_KEYS = tuple(FILTER_PRIV)
pack_assets.FILTER_TEXT_RE = re.compile(
    "|".join(re.escape(k) for k in pack_assets.PRIVATE_FILTER_KEYS))


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:200]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def write(path, text, binary=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if binary else "w"
    with open(path, mode, **({} if binary else {"encoding": "utf-8"})) as f:
        f.write(text)
    return path


PROMPT = (
    "【身份】\n"
    "冬马和纱。\n"
    "\n"
    "【私密段】\n"
    "这句含私密词，应该被删掉。\n"
    "这句也含露骨句。\n"
    "\n"
    "【规则】\n"
    "只用日语回答。\n"
)


def make_char(root):
    c = os.path.join(root, "和纱")
    write(os.path.join(c, "voice", "私语A", "a1.wav"), b"RIFF", binary=True)
    write(os.path.join(c, "voice", "私语B", "b1.wav"), b"RIFF", binary=True)
    write(os.path.join(c, "voice", "calm", "c1.wav"), b"RIFF", binary=True)
    write(os.path.join(c, "portrait", "私有套装", "a.webp"), b"x", binary=True)
    write(os.path.join(c, "portrait", "私有套装+变体", "a.webp"), b"x", binary=True)
    write(os.path.join(c, "portrait", "常服", "b.webp"), b"x", binary=True)
    write(os.path.join(c, "prompt", "base.txt"), PROMPT)
    write(os.path.join(c, "prompt", "style.txt"), "【日常】\n「笨蛋」\n")
    return c


def main():
    root = tempfile.mkdtemp(prefix="sfwtest_")
    c = make_char(root)

    print("[1] is_excluded_dir")
    check("voice/私语A 是排除项", pack_clean.is_excluded_dir("voice/私语A"))
    check("voice/私语B 是排除项", pack_clean.is_excluded_dir("voice/私语B"))
    check("voice/calm 不是", not pack_clean.is_excluded_dir("voice/calm"))
    check("portrait/私有套装 是", pack_clean.is_excluded_dir("portrait/私有套装"))
    check("portrait/私有套装+变体 是", pack_clean.is_excluded_dir("portrait/私有套装+变体"))
    check("portrait/常服 不是", not pack_clean.is_excluded_dir("portrait/常服"))

    print("[2] clean_prompt_text")
    new, removed = pack_clean.clean_prompt_text(PROMPT)
    check("删掉了【私密段】段落", "私密词" not in new and "私密段" not in new)
    check("保留【身份】【规则】", "冬马和纱" in new and "只用日语回答" in new)
    check("删了 4 行（标题 + 2 句 + 空行）", removed == 4, removed)
    check("普通台词里的词不误删",
          "私语" in pack_clean.clean_prompt_text("「私语也好，拥抱也好」\n")[0])

    print("[3] clean_character")
    stat = pack_clean.clean_character(c)
    check("删了 2 个语音目录", stat["voice_dirs"] == 2, stat)
    check("删了 2 个立绘套装", stat["portrait_dirs"] == 2, stat)
    check("清洗了 1 个提示词文件", stat["prompt_files"] == 1, stat)
    check("voice/私语A 已不存在", not os.path.exists(os.path.join(c, "voice", "私语A")))
    check("voice/calm 还在", os.path.exists(os.path.join(c, "voice", "calm", "c1.wav")))
    check("portrait/私有套装 已不存在", not os.path.exists(os.path.join(c, "portrait", "私有套装")))
    check("portrait/常服 还在", os.path.exists(os.path.join(c, "portrait", "常服", "b.webp")))
    base = open(os.path.join(c, "prompt", "base.txt"), encoding="utf-8").read()
    check("提示词里没有私密段", "私密词" not in base and "私密段" not in base)
    check("提示词保留身份与规则", "冬马和纱" in base and "只用日语回答" in base)
    check("留了 .sfw_bak 备份", os.path.exists(os.path.join(c, "prompt", "base.txt.sfw_bak")))

    print("[4] 幂等")
    stat2 = pack_clean.clean_character(c)
    check("第二次啥也不删", stat2["voice_dirs"] == 0 and stat2["portrait_dirs"] == 0
          and stat2["prompt_files"] == 0, stat2)

    print("[5] 打包工具也过滤")
    pack = os.path.join(root, "packout")
    os.makedirs(pack, exist_ok=True)
    src = make_char(os.path.join(root, "srccopy"))
    pack_assets.copy_characters(src, pack)
    check("包里没有 voice/私语A", not os.path.exists(os.path.join(pack, "voice", "私语A")))
    check("包里没有私语类目录", not os.path.exists(os.path.join(pack, "voice", "私语B")))
    check("包里有 calm", os.path.exists(os.path.join(pack, "voice", "calm", "c1.wav")))
    check("包里没有私有套装", not os.path.exists(os.path.join(pack, "portrait", "私有套装")))
    check("包里有 常服", os.path.exists(os.path.join(pack, "portrait", "常服", "b.webp")))
    ptext = open(os.path.join(pack, "prompt", "base.txt"), encoding="utf-8").read()
    check("包里的提示词已洗掉私密段", "私密词" not in ptext and "私密段" not in ptext)
    check("包里的提示词保留普通内容", "冬马和纱" in ptext)
    check("源文件没被改（只影响包）",
          "私密词" in open(os.path.join(src, "prompt", "base.txt"), encoding="utf-8").read())

    print()
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  -", f)
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
