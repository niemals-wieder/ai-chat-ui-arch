# -*- coding: utf-8 -*-
"""特别模式菜单用图：全部从解包素材 T0100 裁（电子小说 / Voice Drama / 返回，以及两页列表）。

标题菜单的按钮文字是**贴图**（assets/menu/*.png：白字 + 深色描边，悬停金色），
所以这里也走同一套：白/金两张、透明底、高度统一 30px（CSS 里按 21.5px 显示）。

字从哪来：**从解包素材 T0100 裁**（推荐）
    特别模式（WA2 Special Contents）的菜单字在 `T0100.tga`（800x1040）：
    两列 = 常态（左，白字）/ 悬停（右，金字），每行一条菜单项；
    汉化补丁把这张图整体换成了中文。行号是「按 alpha 切出来的行带」下标：
        0 Mini AfterStory   1 电子小说   2 Voice Drama   3 追加剧情
        4/5 幸せへと戻る道 / 進む道   6-9 小说标题
        10 有两条（歌を忘れた偶像 带读音 + 雪菜姫の受難…）
        11 台風一過  12 もう、ホワイトアルバム  13-18 Voice Drama 六篇
        19 不倶戴天の君へ  20 继续游戏  21 系统设置  22 返回  23 结束游戏  24 届かない恋
    解包位置是本机的 `other/dev/game_pak/gh/gcn_unpack/T0100.tga`（gcn.pak 解出来的）；
    别的机器用环境变量 `WA2_T0100` 指过去。找不到 T0100 时：
      · 三个主按钮（电子小说 / Voice Drama / 返回）退回用补丁字模现烘；
      · 两页列表的字是日文标题，没法用中文补丁字模烘，直接跳过（保留旧图）。

用法：
    python tools/make_menu_assets.py            # 生成全部（自动选源）
    python tools/make_menu_assets.py --check    # 只报告会用哪个源，不写文件
"""
import argparse
import os
import sys

from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(BASE)
SRC = os.path.join(BASE, "src")
OUT = os.path.join(BASE, "res", "assets", "menu")

TARGET_H = 30            # 和现有 assets/menu/*.png 同高（CSS 再缩到 21.5px 显示）
INK_H = 23               # 字身墨迹高度：现有 start.png 就是 23（量过），新标签按它对齐
GOLD = (254, 238, 144)   # 悬停金色（烘字兜底用；从 T0100 裁时直接用右列原色）
LATIN_FONT = r"C:/Windows/Fonts/timesbi.ttf"   # Times New Roman Bold Italic
LATIN_SIZE = 30
STROKE = 2

# ---- 特别模式子菜单三个主按钮（T0100 行号 / 烘字兜底文字）----
ITEMS = {
    "novel": {"row": (1, 0),  "kind": "cn",    "text": "电子小说"},
    "voice": {"row": (2, 0),  "kind": "latin", "text": "Voice Drama"},
    "back":  {"row": (22, 0), "kind": "cn",    "text": "返回"},
}

# ---- 电子小说页：9 部（名字, T0100 行号）。左列 5 部 / 右列 4 部，最后一部居中 ----
# 行号写 (band, sub)，或者 (band, sub, y0, y1) 再在行内裁一条（n8 下面有一行小读音
# 「アイドル」，只取正文，否则整条被读音撑高、缩得比别的标题小一圈）
NOVEL_ITEMS = [
    ("n0", "彼の神様、あいつの救世主", (6, 0)),
    ("n1", "届かない恋、届いた", (24, 0)),
    ("n2", "雪が解け、そして雪が降るまで", (7, 0)),
    ("n3", "雪菜姫の受難と大臣の悪巧み", (10, 1)),
    ("n4", "祭りの後～雪菜の三十分～", (8, 0)),
    ("n5", "台風一過の小春日和", (11, 0)),
    ("n6", "Twinkle Snow～夢想～", (9, 0)),
    ("n7", "もう、ホワイトアルバムの季節じゃない", (12, 0)),
    ("n8", "歌を忘れた偶像", (10, 0, 401, 431)),
]

# ---- Voice Drama 页：六篇 + 系统设置 / 返回 ----
VD_ITEMS = [
    ("v0", "祭りの前～ふたりの二十四時間～", (13, 0)),
    ("v1", "祭りの日～舞台の下の物語～", (14, 0)),
    ("v2", "一泊二日の凱旋", (15, 0)),
    ("v3", "再会と贖罪のニューイヤー", (16, 0)),
    ("v4", "2016年の大晦日", (17, 0)),
    ("v5", "幸せの日～ベッドの上の物語～", (18, 0)),
]
FOOTER_ITEMS = [
    ("sopt", "系统设置", (21, 0)),   # 系统设置
]

T0100_CANDIDATES = [
    os.environ.get("WA2_T0100", ""),
    os.path.join(REPO, "other", "dev", "game_pak", "gh", "gcn_unpack", "T0100.tga"),
]


# ---------------------------------------------------------------- 从 T0100 裁
def find_t0100():
    for p in T0100_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    return None


def t0100_bands(im):
    """按 alpha 切行带；返回 [(y0, y1), ...]（行距约 40px）。"""
    a = im.split()[3]
    out = []
    inband = False
    for y in range(im.height):
        has = any(a.getpixel((x, y)) > 8 for x in range(0, im.width, 2))
        if has and not inband:
            start = y
            inband = True
        elif not has and inband:
            out.append((start, y - 1))
            inband = False
    if inband:
        out.append((start, im.height - 1))
    return out


def t0100_subs(im, band):
    """一条行带里可能有两条（第 10 条：偶像题名带读音 + 雪菜姫）。

    中缝不一定全空——「歌を忘れた偶像」上面还有一行小读音（アイドル），
    所以按「行像素量掉到峰值 25% 以下的中间低带」切，低带并给上一条（读音属于题名）。
    """
    a = im.split()[3]
    y0, y1 = band
    counts = []
    for y in range(y0, y1 + 1):
        counts.append(sum(1 for x in range(0, im.width, 2) if a.getpixel((x, y)) > 8))
    mx = max(counts) or 1
    low = [i for i, c in enumerate(counts) if c <= mx * 0.25]
    runs = []
    i = 0
    while i < len(low):
        j = i
        while j + 1 < len(low) and low[j + 1] == low[j] + 1:
            j += 1
        if low[i] > 1 and low[j] < len(counts) - 2 and (low[j] - low[i] + 1) >= 3:
            runs.append((low[i], low[j]))
        i = j + 1
    subs = []
    start = y0
    for a0, b0 in runs:
        subs.append((start, y0 + b0))
        start = y0 + b0 + 1
    subs.append((start, y1))
    return [(x, y) for x, y in subs if y >= x]


def t0100_crop(im, subs, hover):
    """取一条：常态取左半（白字），悬停取右半（金字）。"""
    y0, y1 = subs
    x0, x1 = (im.width // 2, im.width) if hover else (0, im.width // 2)
    band = im.crop((x0, y0, x1, y1 + 1))
    bb = band.split()[3].getbbox()
    return band.crop(bb) if bb else band


def align_ink(im, target=INK_H):
    """把字身（亮度 >128 的白/金色核心）缩到 target 高，再上下留白到 TARGET_H。"""
    lum = im.convert("L").point(lambda v: 255 if v > 128 else 0)
    bb = lum.getbbox()
    if not bb:
        return im
    k = float(target) / (bb[3] - bb[1])
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    out = Image.new("RGBA", (im.width, max(TARGET_H, im.height)), (0, 0, 0, 0))
    out.alpha_composite(im, (0, max(0, (out.height - im.height) // 2)))
    return out


def same_size(off, on):
    """常态/悬停两张对齐到同一尺寸（悬停时按钮宽度不变，底框不会左右跳）。"""
    w = max(off.width, on.width)
    h = max(off.height, on.height)

    def pad(im):
        out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        out.alpha_composite(im, ((w - im.width) // 2, (h - im.height) // 2))
        return out

    return pad(off), pad(on)


# ---------------------------------------------------------------- 烘字兜底
def runtime_assets():
    """补丁字模所在的运行时素材目录（dev 是 build_env/assets；打包版在 _internal/assets）。"""
    for p in (os.path.join(BASE, "build_env", "assets"), os.path.join(SRC, "assets")):
        if os.path.isfile(os.path.join(p, "subfont.tga")):
            return p
    return None


def bbox(im):
    bb = im.split()[3].getbbox()
    return im.crop(bb) if bb else im


def render_cn(text, sub_render):
    return align_ink(bbox(sub_render.render_line(text)))


def render_latin(text):
    font = ImageFont.truetype(LATIN_FONT, LATIN_SIZE)
    canvas = Image.new("RGBA", (len(text) * 40 + 40, LATIN_SIZE * 2), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).text((10, 10), text, (255, 255, 255, 255), font,
                                stroke_width=STROKE, stroke_fill=(0, 0, 0, 255))
    return align_ink(bbox(canvas))


def tint(im, color):
    r, g, b = color
    out = im.copy()
    src = im.load()
    dst = out.load()
    for y in range(im.height):
        for x in range(im.width):
            pr, pg, pb, pa = src[x, y]
            dst[x, y] = (pr * r // 255, pg * g // 255, pb * b // 255, pa)
    return out


def all_items():
    """(资源名, 行号, 中文/英文兜底文字) —— 主按钮 + 两页列表 + 页脚。"""
    for name, cfg in ITEMS.items():
        yield name, cfg["row"], cfg.get("text") or ""
    for name, _title, row in NOVEL_ITEMS + VD_ITEMS + FOOTER_ITEMS:
        yield name, row, ""


def save_pair(off, on, name):
    os.makedirs(OUT, exist_ok=True)
    off.save(os.path.join(OUT, name + ".png"))
    on.save(os.path.join(OUT, name + "_on.png"))


def save_n8_with_sub(im):
    """n8「歌を忘れた偶像」下面还有原作小字 アイドル（ruby）。
    主标题按其它标题同样的墨迹大小生成，再在下面拼上小字；返回新增高度由 CSS 补偿。"""
    outs = []
    for hover in (False, True):
        x0, x1 = (im.width // 2, im.width) if hover else (0, im.width // 2)
        main_src = im.crop((x0, 401, x1, 431))
        mbb = main_src.split()[3].point(lambda v: 255 if v > 8 else 0).getbbox()
        if not mbb:
            continue
        main = align_ink(main_src.crop(mbb))
        sub_src = im.crop((x0, 431, x1, 441))
        sbb = sub_src.split()[3].point(lambda v: 255 if v > 8 else 0).getbbox()
        if not sbb:
            continue
        sub = sub_src.crop(sbb)
        k = main.width / float(max(1, mbb[2] - mbb[0]))
        sub = sub.resize((max(1, round(sub.width * k)), max(1, round(sub.height * k))),
                         Image.LANCZOS)
        top = 28
        out = Image.new("RGBA", (main.width, top + sub.height), (0, 0, 0, 0))
        out.alpha_composite(main, (0, 0))
        sx = int(round((sbb[0] - mbb[0]) * k))
        sx = max(0, min(main.width - sub.width, sx))
        out.alpha_composite(sub, (sx, top))
        outs.append(out)
    if len(outs) == 2:
        off, on = same_size(outs[0], outs[1])
        save_pair(off, on, "n8")
        print("  %-8s %-10s %s（含副标题）" % ("n8", "10/0", off.size))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只检查依赖/选源，不写文件")
    ap.add_argument("--bake", action="store_true", help="强制用字模烘，不读 T0100")
    args = ap.parse_args()

    t0100 = None if args.bake else find_t0100()
    if t0100:
        print("字来源：解包图集", t0100)
        im = Image.open(t0100).convert("RGBA")
        bands = t0100_bands(im)
        print("  尺寸", im.size, "找到", len(bands), "条行带")
        if args.check:
            return 0
        for name, row, _text in all_items():
            if isinstance(row, tuple):
                band, sub = row[0], row[1]
                ytrim = row[2:4] if len(row) >= 4 else None
            else:
                band, sub, ytrim = row, 0, None
            subs = t0100_subs(im, bands[band])
            if sub >= len(subs):
                print("  跳过 %s：行 %s 只有 %d 段" % (name, row, len(subs)))
                continue
            subband = (ytrim[0], ytrim[1] - 1) if ytrim else subs[sub]
            off = align_ink(t0100_crop(im, subband, False))
            on = align_ink(t0100_crop(im, subband, True))
            off, on = same_size(off, on)
            save_pair(off, on, name)
            print("  %-8s %-10s %s" % (name, str(row), off.size))
        # n8 的主标题下面还有原作小字「アイドル」：单独合成，主标题大小不变
        try:
            save_n8_with_sub(im)
        except Exception as e:
            print("  n8 副标题合成失败：", e)
        print("已写入", OUT)
        return 0

    # ---- 兜底：用补丁字模烘（只有三个主按钮有中/英文字，列表是日文标题，跳过）----
    assets = runtime_assets()
    if not assets:
        print("找不到补丁字模：program/build_env/assets/subfont.tga 不存在，先跑一次程序或 run_dev.py")
        return 1
    sys.path.insert(0, SRC)
    import sub_render  # noqa: E402

    sub_render.ASSETS = assets
    sub_render._ATLASES = None
    sub_render._CHARMAP = None
    if sub_render.atlas_coverage() < 100:
        print("补丁字模没加载起来（覆盖率 %d）" % sub_render.atlas_coverage())
        return 1
    print("字来源：字模烘字（没找到 T0100；%d 字，%s）" % (sub_render.atlas_coverage(), assets))
    if args.check:
        return 0
    for name, cfg in ITEMS.items():
        img = render_cn(cfg["text"], sub_render) if cfg["kind"] == "cn" else render_latin(cfg["text"])
        save_pair(img, tint(img, GOLD), name)
        print("  %-8s %-14s %s" % (name, cfg["text"], img.size))
    print("已写入", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
