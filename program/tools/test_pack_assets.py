# -*- coding: utf-8 -*-
"""便携包角色数据拷贝的自测：存档/缓存/本地私有素材不能进包。

    cd program && .\\build_env\\venv\\Scripts\\python.exe tools\\test_pack_assets.py
"""
import json
import os
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pack_assets  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name + (("  " + str(extra)[:200]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x")


def main():
    scratch = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "work_scratch", "tmp")
    os.makedirs(scratch, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="wa2_packassets_", dir=scratch)
    src = os.path.join(tmp, "characters")
    dst = os.path.join(tmp, "out")
    PRIV = "私有套装"

    # 正常角色 + 正常套装
    touch(os.path.join(src, "和纱", "name.txt"))
    touch(os.path.join(src, "和纱", "prompt", "base.txt"))
    touch(os.path.join(src, "和纱", "portrait", "常服", "认真.png"))
    # 不该进包：存档 / 缓存 / 日志
    touch(os.path.join(src, "和纱", "sessions", "auto.json"))
    touch(os.path.join(src, "和纱", "cache", "x.bin"))
    touch(os.path.join(src, "和纱", "logs", "a.log"))
    # 不该进包：私有素材目录 / 文件（名字由本地清单指定）+ 图层目录
    touch(os.path.join(src, "和纱", "portrait", PRIV, "认真.png"))
    touch(os.path.join(src, "和纱", "portrait", PRIV + "（变体）", "认真.png"))
    touch(os.path.join(src, "和纱", "portrait", "_clothes", "base", "x.png"))
    touch(os.path.join(src, "和纱", "portrait", "常服", "layers", "y.png"))
    touch(os.path.join(src, "和纱", "portrait", "常服", "_base_rgb.jpg"))
    # 测试占位角色
    touch(os.path.join(src, "新角色", "name.txt"))

    # 2026-12-01：带真 key 的配置 / 备份 / 记忆书关系摘要（群友提醒 key 被打包进去）
    import json as _json
    with open(os.path.join(src, "和纱", "model.json"), "w", encoding="utf-8") as f:
        _json.dump({"chat": {"base_url": "https://x", "api_key": "oc_sk_FAKE1234567890abcdef"},
                    "director": {"key": "oc_sk_FAKE1234567890abcdef"}}, f)
    with open(os.path.join(src, "director.json"), "w", encoding="utf-8") as f:
        _json.dump({"key": "oc_sk_FAKE1234567890abcdef"}, f)
    os.makedirs(os.path.join(src, "和纱", "memory"), exist_ok=True)
    with open(os.path.join(src, "和纱", "memory", "standing.json"), "w", encoding="utf-8") as f:
        _json.dump({"version": 1, "fixed": "【你是谁】固定设定",
                    "relation_summary": "- 私人关系进度，不该给别人",
                    "stage": 4, "source_msgs": 88}, f, ensure_ascii=False)
    # 备份文件（带旧 key）不应进包
    with open(os.path.join(src, "和纱", "model.json.cloud.bak"), "w", encoding="utf-8") as f:
        _json.dump({"key": "sk-FAKE0123456789abcdef"}, f)

    # junction 挂进来的私有目录：必须不跟（Windows 下 mklink /J 不需要管理员）
    link = os.path.join(src, "和纱", "portrait", "挂进来的套装")
    target = os.path.join(tmp, "outside_portrait")
    touch(os.path.join(target, "认真.png"))
    make_junction = False
    try:
        subprocess.run(["cmd", "/c", "mklink", "/J", link, target],
                       check=True, capture_output=True)
        make_junction = True
    except Exception as e:
        print("  ..   跳过 junction 用例（%s）" % e)

    # 本地排除清单：数据根里的 pack_exclude.txt（不入库）
    prog = os.path.join(tmp, "program")
    os.makedirs(prog, exist_ok=True)
    with open(os.path.join(prog, "pack_exclude.txt"), "w", encoding="utf-8") as f:
        f.write("# 注释\n%s\n" % PRIV)
    skip = pack_assets.load_skip(prog)
    check("load_skip 读到清单", skip == {PRIV}, skip)

    pack_assets.copy_characters(src, dst, skip)
    got = set()
    for dp, _dns, fns in os.walk(dst):
        for f in fns:
            got.add(os.path.relpath(os.path.join(dp, f), dst).replace("\\", "/"))

    check("正常文件进包", "和纱/name.txt" in got and "和纱/prompt/base.txt" in got, sorted(got))
    check("正常立绘进包", "和纱/portrait/常服/认真.png" in got)
    check("存档不进包", "和纱/sessions/auto.json" not in got)
    check("缓存不进包", "和纱/cache/x.bin" not in got)
    check("日志不进包", "和纱/logs/a.log" not in got)
    check("清单里的私有套装不进包", not any(PRIV in g for g in got), sorted(got))
    check("清单前缀匹配（变体也不进包）", not any(PRIV + "（变体）" in g for g in got))
    check("_clothes 不进包", not any("_clothes" in g for g in got))
    check("layers 不进包", not any("/layers/" in g for g in got))
    check("下划线开头的辅助文件不进包", not any(os.path.basename(g).startswith("_") for g in got))
    check("占位角色不进包", not any(g.startswith("新角色/") for g in got))
    if make_junction:
        check("不跟 junction（挂进来的私有套装不进包）",
              not any("挂进来的套装" in g for g in got), sorted(got))

    check("备份文件不进包", not any(".bak" in g for g in got), sorted(got))

    # ---- 脱敏 + 密钥扫描（2026-12-01） ----
    touched = pack_assets.sanitize_tree(dst)
    check("脱敏有改动", any("model.json" in t for t in touched), touched)
    mj = _json.load(open(os.path.join(dst, "和纱", "model.json"), encoding="utf-8"))
    check("model.json 的 key 被清空",
          mj["chat"]["api_key"] == "" and mj["director"]["key"] == "", mj)
    dj = _json.load(open(os.path.join(dst, "director.json"), encoding="utf-8"))
    check("director.json 的 key 被清空", dj.get("key") == "", dj)
    st = _json.load(open(os.path.join(dst, "和纱", "memory", "standing.json"), encoding="utf-8"))
    check("记忆书关系摘要被抹掉",
          st.get("relation_summary") == "" and st.get("source_msgs") == 0, st)
    check("固定设定保留", "固定设定" in st.get("fixed", ""), st.get("fixed"))
    check("脱敏后扫不到密钥", pack_assets.scan_tree(dst) == [], pack_assets.scan_tree(dst))

    poison = os.path.join(dst, "和纱", "poison.txt")
    with open(poison, "w", encoding="utf-8") as f:
        f.write("api_key = oc_sk_FAKE1234567890abcdef\n")
    hits = pack_assets.scan_tree(dst)
    check("扫描能发现漏网的 key", any("poison.txt" in h[0] for h in hits), hits)
    os.remove(poison)
    check("scan_text 认得三种形状",
          pack_assets.scan_text("oc_sk_abc1234567890") == ["opencode"]
          and pack_assets.scan_text("sk-abcdef0123456789abcdef") == ["deepseek"]
          and "bearer" in pack_assets.scan_text("Authorization: Bearer abcdefghijklmnop123"),
          pack_assets.scan_text("Authorization: Bearer abcdefghijklmnop123"))
    zp = os.path.join(tmp, "leak.zip")
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("a/config.json", '{"api_key": "oc_sk_FAKE1234567890abcdef"}')
    check("scan_zip 能发现 zip 里的 key", len(pack_assets.scan_zip(zp)) == 1,
          pack_assets.scan_zip(zp))

    total = 20 + (1 if make_junction else 0)
    print("\n—— pack_assets：%d 项，失败 %d" % (total, len(FAILS)))
    if FAILS:
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
