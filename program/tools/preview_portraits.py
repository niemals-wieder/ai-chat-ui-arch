# -*- coding: utf-8 -*-
"""只预览角色立绘的网页（按角色分按钮，点谁显示谁，其它隐藏）。

用法：
    python program/tools/preview_portraits.py

产出：
    other/dev/game_pak/out_char_by_char/<角色>/<原文件名>.tga   （硬链接，不占额外空间）
    other/dev/game_pak_preview/portraits/<角色>/<衣服号>/*.webp （预览图）
    other/dev/game_pak_preview/portraits/index.html             （点按钮切换角色）
"""
import html
import io
import os
import re
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "other", "dev", "game_pak", "out_char")
LINK_ROOT = os.path.join(ROOT, "other", "dev", "game_pak", "out_char_by_char")
OUT_ROOT = os.path.join(ROOT, "other", "dev", "game_pak_preview", "portraits")
MAX_SIDE = 420

# 角色前缀 → 中文名（主要角色 + 剧情里能对上的配角；认不出的保留前缀单独成组）
PREFIX_CN = {
    "kaz": "和纱", "set": "雪菜", "har": "春希", "tak": "武也", "ioo": "依绪",
    "tom": "朋", "you": "曜子", "koh": "小春", "izu": "千晶", "mar": "麻理",
    "miy": "美代子", "mam": "雪菜母亲", "oto": "孝宏",
    "mat": "松冈", "ham": "滨田", "suz": "铃木", "kiz": "木崎",
    "aco": "可南子", "hon": "早坂", "mih": "美穗子", "say": "菜都美",
}
# 认不出的角色：用前缀单独分组，方便以后补名字
FALLBACK = {"nak", "pap", "sat", "saw", "shi", "tan", "ueh", "yan", "yos"}

RE = re.compile(r"^([a-z]{3})(\d{3})(\d{3})\.(tga|bmp|png|jpg|jpeg|webp)$", re.I)


def char_name(pre):
    if pre in PREFIX_CN:
        return PREFIX_CN[pre]
    if pre in FALLBACK:
        return "未识别_" + pre
    return "未识别_" + pre


def link_source(pre, fname):
    """原始 tga 按角色建硬链接目录（不复制、不占空间；原 out_char 保持不动给工具用）"""
    name = char_name(pre)
    d = os.path.join(LINK_ROOT, name)
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, fname)
    src = os.path.join(SRC, fname)
    if os.path.exists(dst):
        return
    try:
        os.link(src, dst)
    except OSError:
        pass  # 不同卷/无权限就只保留预览图；原文件不动


def make_thumb(src, dst):
    im = Image.open(src)
    im.load()
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA")
    im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    im.save(dst, "WEBP", quality=85, method=4)
    return im.size


def main():
    if not os.path.isdir(SRC):
        print("找不到解包立绘目录：", SRC)
        return 1
    files = [f for f in os.listdir(SRC) if RE.match(f)]
    chars = {}
    for f in sorted(files):
        m = RE.match(f)
        pre, code, var = m.group(1).lower(), m.group(2), m.group(3)
        chars.setdefault(pre, []).append((code, var, f))

    os.makedirs(OUT_ROOT, exist_ok=True)
    sections = []
    total = 0
    for pre in sorted(chars, key=lambda p: (-len(chars[p]), p)):
        name = char_name(pre)
        groups = {}
        for code, var, f in chars[pre]:
            src = os.path.join(SRC, f)
            dst = os.path.join(OUT_ROOT, name, code, f.rsplit(".", 1)[0] + ".webp")
            if not os.path.isfile(dst):
                make_thumb(src, dst)
            groups.setdefault(code, []).append((var, f, dst))
            total += 1
            link_source(pre, f)
        sections.append((pre, name, groups))

    # ---- HTML ----
    buttons = []
    body = []
    for idx, (pre, name, groups) in enumerate(sections):
        cnt = sum(len(v) for v in groups.values())
        buttons.append(
            '<button class="cb%s" data-t="%s">%s <span>%d</span></button>'
            % (" on" if idx == 0 else "", pre, html.escape(name), cnt))
        parts = ['<section class="sec%s" id="sec-%s">' % (" on" if idx == 0 else "", pre),
                 '<div class="sec-h">%s <em>%s · %d 张</em></div>' % (html.escape(name), pre, cnt)]
        for code in sorted(groups):
            parts.append('<h3>衣服/姿势 %s <em>%d 张</em></h3><div class="grid">' % (code, len(groups[code])))
            for var, f, dst in sorted(groups[code]):
                url = os.path.relpath(dst, OUT_ROOT).replace(os.sep, "/")
                parts.append(
                    '<div class="card"><img loading="lazy" decoding="async" src="%s" '
                    'data-big="%s" alt="%s"><div class="n">%s</div><div class="d">变体 %s</div></div>'
                    % (html.escape(url), html.escape(url), html.escape(f), html.escape(f), var))
            parts.append("</div>")
        parts.append("</section>")
        body.append("".join(parts))

    doc = """<!doctype html><meta charset="utf-8">
<title>角色立绘预览</title>
<style>
:root{color-scheme:dark}
body{background:#15181c;color:#d8e2e8;font:13px/1.5 "Microsoft YaHei",system-ui,sans-serif;margin:0}
#bar{position:sticky;top:0;z-index:20;background:rgba(18,22,26,.96);border-bottom:1px solid #2d3d46;
  padding:10px 14px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;backdrop-filter:blur(6px)}
#bar .title{font-weight:700;color:#8fe3d2;margin-right:8px;white-space:nowrap}
.cb{background:#1b2a31;color:#cfe9e2;border:1px solid #355863;border-radius:5px;padding:4px 9px;
  cursor:pointer;font:12px/1.4 inherit}
.cb span{color:#7f9aa4;font-size:10px}
.cb:hover{background:#24414b}
.cb.on{background:#2f6f68;border-color:#57b3a5;color:#fff}
main{padding:14px 16px 60px}
.sec{display:none}
.sec.on{display:block}
.sec-h{font-size:16px;color:#9fe3d4;margin:4px 0 6px}
.sec-h em,h3 em{font-style:normal;color:#728a94;font-size:11px;margin-left:8px}
h3{font-size:12px;color:#e8cf8d;font-weight:600;margin:16px 0 7px;
  border-bottom:1px solid #26343b;padding-bottom:4px}
.grid{display:flex;flex-wrap:wrap;gap:10px}
.card{width:164px;background:#20252a;border:1px solid #2b343a;border-radius:6px;padding:5px}
.card img{width:100%;height:215px;object-fit:contain;cursor:zoom-in;
  background:repeating-conic-gradient(#2c3035 0 25%,#23272b 0 50%) 0 0/14px 14px}
.card .n{font-size:10px;color:#9fb6c0;word-break:break-all;margin-top:3px}
.card .d{font-size:10px;color:#6d858f}
#overlay{position:fixed;inset:0;z-index:99;background:rgba(0,0,0,.86);display:none;
  align-items:center;justify-content:center;cursor:zoom-out}
#overlay.on{display:flex}
#overlay img{max-width:92vw;max-height:92vh;object-fit:contain}
</style>
<div id="bar"><span class="title">角色立绘</span>__BUTTONS__</div>
<main>__BODY__</main>
<div id="overlay"><img alt=""></div>
<script>
(function(){
  var bs=[].slice.call(document.querySelectorAll('.cb'));
  function show(t){
    bs.forEach(function(b){b.classList.toggle('on',b.dataset.t===t);});
    [].slice.call(document.querySelectorAll('.sec')).forEach(function(s){
      s.classList.toggle('on',s.id==='sec-'+t);
    });
    window.scrollTo(0,0);
  }
  bs.forEach(function(b){b.addEventListener('click',function(){show(b.dataset.t);});});
  var ov=document.getElementById('overlay'), oi=ov.querySelector('img');
  [].slice.call(document.querySelectorAll('.card img')).forEach(function(im){
    im.addEventListener('click',function(){oi.src=im.dataset.big;ov.classList.add('on');});
  });
  ov.addEventListener('click',function(){ov.classList.remove('on');oi.removeAttribute('src');});
})();
</script>
"""
    doc = doc.replace("__BUTTONS__", "".join(buttons)).replace("__BODY__", "".join(body))
    out_html = os.path.join(OUT_ROOT, "index.html")
    with io.open(out_html, "w", encoding="utf-8", newline="") as f:
        f.write(doc)
    print("角色 %d 个，立绘 %d 张" % (len(sections), total))
    for pre, name, groups in sections:
        print("  %-4s %-8s %3d 张" % (pre, name, sum(len(v) for v in groups.values())))
    print("打开：", out_html)
    print("整理后的原图（硬链接）：", LINK_ROOT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
