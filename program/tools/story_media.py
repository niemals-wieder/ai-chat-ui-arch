# -*- coding: utf-8 -*-
"""剧本素材的图片小工具（从 story_works.py 拆出来，免得那个文件超 400 行）。

    convert_image(src, dst, alpha, force)  转 webp（背景/CG/立绘），返回 (是否写了, 说明)
    image_size(path)                       图片宽高；读不了给 (960, 720) 兜底
    substitute_sprite(name, sprite_dir)    char.pak 缺这张立绘时找同角色最接近的表情代替
"""
import os


def convert_image(src, dst, alpha, force):
    from PIL import Image

    if os.path.exists(dst) and not force:
        return False, ""
    if not os.path.isfile(src):
        return False, "源文件不存在"
    im = Image.open(src)
    if alpha:
        if im.mode != "RGBA":
            im = im.convert("RGBA")
    else:
        if im.mode not in ("RGB",):
            bg = Image.new("RGB", im.size, (0, 0, 0))
            if im.mode == "RGBA":
                bg.paste(im, mask=im.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    im.save(dst, "WEBP", quality=90, method=6)
    return True, "%dx%d" % im.size


def image_size(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return (960, 720)


def substitute_sprite(name, sprite_dir):
    """char.pak 里没有这个立绘时，找同角色、同套衣服、最接近的表情代替。

    返回 (源文件路径, 代替说明)；找不到返回 ("", "")。
    """
    prefix = name[:3]
    digits = "".join(c for c in name[3:9] if c.isdigit())
    if len(digits) < 6 or not os.path.isdir(sprite_dir):
        return "", ""
    outfit, expr = int(digits[:3]), int(digits[3:6])
    best = None
    for fn in os.listdir(sprite_dir):
        fn = fn.lower()
        if not fn.startswith(prefix) or not fn.endswith(".tga"):
            continue
        rest = "".join(c for c in fn[3:9] if c.isdigit())
        if len(rest) < 6:
            continue
        o, e = int(rest[:3]), int(rest[3:6])
        # 代价：换套衣服 +10，表情差多少算多少
        cost = abs(o - outfit) * 10 + abs(e - expr)
        if best is None or cost < best[0]:
            best = (cost, fn)
    if not best:
        return "", ""
    return os.path.join(sprite_dir, best[1]), best[1]
