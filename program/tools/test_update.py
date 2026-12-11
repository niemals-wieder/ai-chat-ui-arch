# -*- coding: utf-8 -*-
"""一键更新（updater.py）的自测：不联网、不动真实仓库。

跑法：
    cd program
    build_env/venv/Scripts/python.exe tools/test_update.py

验的是：
  1. detect()：有 .git + 有 git → 走 git；否则走 zip
  2. zip 模式：只覆盖代码/文档白名单，**角色/素材/存档一个都不动**
  3. zip 模式：上游删掉的文件本地也会删（不会留孤儿）
  4. zip 模式：覆盖前有备份，备份里有旧内容
  5. zip 模式：坏包（没有顶层目录）→ 报错，本地文件不变
  6. progress()：开始 → 运行中 → ok/percent 100
  7. 白名单常量不许把 build_env / res / logs 写进去（这是最容易出的错）
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PROGRAM, "src"))

import updater  # noqa: E402
import api_update  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:300]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path):
    with io.open(path, encoding="utf-8") as f:
        return f.read()


def make_zip(dst, files, top="ai-chat-ui-arch-master"):
    """files: {相对路径: 内容}"""
    with zipfile.ZipFile(dst, "w") as z:
        for rel, text in files.items():
            z.writestr("%s/%s" % (top, rel), text)
    return dst


def _rmtree(path):
    """删干净：Windows 下 git 会把 .git/objects 里的文件标成只读，直接 rmtree 会留半套"""

    def _retry(func, p, _exc):
        try:
            os.chmod(p, 0o700)
            func(p)
        except Exception:
            pass

    kw = {"onexc": _retry} if sys.version_info >= (3, 12) else {"onerror": _retry}
    try:
        shutil.rmtree(path, **kw)
    except Exception:
        shutil.rmtree(path, ignore_errors=True)


def main():
    tmp = tempfile.mkdtemp(prefix="wa2_upd_test_")
    try:
        return _run(tmp)
    finally:
        # 以前不清理：跑一趟就在 TEMP 里留一套假仓库 + 裸仓，跑多了能堆几百份
        _rmtree(tmp)


def _run(tmp):
    root = os.path.join(tmp, "repo")
    prog = os.path.join(root, "program")
    work = os.path.join(prog, "work_scratch")

    # 假的"本机安装"
    write(os.path.join(root, "version.json"), json.dumps({"version": "2026-11-05.2"}))
    write(os.path.join(prog, "src", "old_mod.py"), "# 旧模块，上游已经删了\n")
    write(os.path.join(prog, "src", "keep.py"), "# 会被覆盖\n")
    write(os.path.join(prog, "src", "ui", "game.css"), "body{}\n")
    # 用户数据：一个都不许动
    write(os.path.join(prog, "build_env", "characters", "和纱", "name.txt"), "和纱")
    write(os.path.join(prog, "build_env", "sessions", "auto.json"), '{"a": 1}')
    write(os.path.join(prog, "res", "assets", "cg", "x.jpg"), "jpg")
    write(os.path.join(prog, "logs", "app.log"), "log")
    os.makedirs(work, exist_ok=True)

    # 指到假目录
    updater.ROOT = root
    updater.UP = prog
    updater.WORK = work
    updater.reset_progress()

    # ---------------- 1 detect
    updater.ROOT = root
    d = updater.detect()
    check("没有 .git → 走 zip 模式", d["mode"] == "zip" and d["can_auto"] is True, d)
    os.makedirs(os.path.join(root, ".git"), exist_ok=True)
    d2 = updater.detect()
    git = shutil.which("git") is not None
    check("有 .git → 走 git 模式（装了 git 时）", (d2["mode"] == "git") == git, d2)
    shutil.rmtree(os.path.join(root, ".git"), ignore_errors=True)

    # ---------------- 7 白名单
    banned = ("build_env", "res", "logs", "cache", "characters")
    hit = [p for p in list(updater.WL_DIRS) + list(updater.WL_FILES)
           if any(b in p.split("/") for b in banned)]
    check("白名单里没有用户数据目录", not hit, hit)

    # ---------------- 2/3/4 zip 正常
    zp = os.path.join(tmp, "good.zip")
    make_zip(zp, {
        "version.json": json.dumps({"version": "2026-11-06.1"}),
        "program/src/keep.py": "# 新版本\n",
        "program/src/new_mod.py": "# 新加的\n",
        "program/src/ui/game.css": "body{color:red}\n",
        "README.md": "# 新 README\n",
        # 上游 zip 里就算带了用户数据，也不该被复制
        "program/build_env/characters/和纱/name.txt": "被别人改过的名字",
    })
    url = "file:///" + zp.replace("\\", "/")
    p = updater.apply(zip_url=url, wait=True)
    time.sleep(0.05)
    p = updater.progress()
    check("更新成功", p.get("ok") is True, p)
    check("进度到 100", p.get("percent") == 100, p)
    check("报出新版本号", p.get("version") == "2026-11-06.1", p.get("version"))

    check("代码文件被覆盖", read(os.path.join(prog, "src", "keep.py")) == "# 新版本\n")
    check("新模块加进来了", os.path.exists(os.path.join(prog, "src", "new_mod.py")))
    check("根文件也更新", read(os.path.join(root, "README.md")) == "# 新 README\n")
    check("version.json 更新", json.loads(read(os.path.join(root, "version.json")))["version"] == "2026-11-06.1")
    check("上游已删的旧模块被清掉", not os.path.exists(os.path.join(prog, "src", "old_mod.py")))

    check("角色数据没动", read(os.path.join(prog, "build_env", "characters", "和纱", "name.txt")) == "和纱")
    check("存档没动", read(os.path.join(prog, "build_env", "sessions", "auto.json")) == '{"a": 1}')
    check("素材没动", read(os.path.join(prog, "res", "assets", "cg", "x.jpg")) == "jpg")
    check("日志没动", read(os.path.join(prog, "logs", "app.log")) == "log")

    baks = [d for d in os.listdir(work) if d.startswith("update_backup_")]
    check("留了备份目录", len(baks) == 1, baks)
    if baks:
        b = os.path.join(work, baks[0], "program", "src")
        check("备份里有覆盖前的旧内容", os.path.exists(os.path.join(b, "old_mod.py")), os.listdir(b))

    # ---------------- 5 坏包
    updater.reset_progress()
    bad = os.path.join(tmp, "bad.zip")
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("no_top_dir.txt", "x")
    before = read(os.path.join(prog, "src", "keep.py"))
    try:
        updater.apply(zip_url="file:///" + bad.replace("\\", "/"), wait=True)
    except Exception:
        pass
    p2 = updater.progress()
    check("坏包报失败", p2.get("ok") is False and p2.get("error"), p2)
    check("坏包不动本地文件", read(os.path.join(prog, "src", "keep.py")) == before)

    # ---------------- 6 运行中状态
    updater.reset_progress()
    p3 = updater.apply(zip_url=url)
    check("apply 立刻返回（不等下载）", isinstance(p3, dict) and "percent" in p3, p3)
    t0 = time.time()
    while time.time() - t0 < 20:
        if not updater.progress().get("running"):
            break
        time.sleep(0.1)
    check("最终不再 running", updater.progress().get("running") is False, updater.progress())

    # ---------------- 7 git 模式（本地裸仓模拟远端，不联网）
    git = shutil.which("git")
    if git:
        bare = os.path.join(tmp, "upstream.git")
        clone = os.path.join(tmp, "clone")

        def sh(*args, cwd=None):
            return subprocess.run([git] + list(args), cwd=cwd or tmp,
                                  capture_output=True, text=True, encoding="utf-8")

        sh("init", "--bare", "-q", bare)
        sh("clone", "-q", bare, clone)
        # 远端先有一版
        write(os.path.join(clone, "program", "src", "keep.py"), "# v1\n")
        sh("add", "-A", cwd=clone)
        sh("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "v1", cwd=clone)
        sh("push", "-q", "origin", "HEAD:master", cwd=clone)

        # 远端再来一版（相当于作者推送了新代码）
        other = os.path.join(tmp, "other_clone")
        sh("clone", "-q", bare, other)
        write(os.path.join(other, "program", "src", "keep.py"), "# v2 新代码\n")
        write(os.path.join(other, "program", "src", "brand_new.py"), "# 新文件\n")
        sh("add", "-A", cwd=other)
        sh("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "v2", cwd=other)
        sh("push", "-q", "origin", "HEAD:master", cwd=other)

        updater.ROOT = clone
        updater.UP = os.path.join(clone, "program")
        updater.WORK = os.path.join(clone, "program", "work_scratch")
        updater.reset_progress()
        d3 = updater.detect()
        check("git 仓库识别为 git 模式", d3["mode"] == "git", d3)
        updater.apply(wait=True)
        pg = updater.progress()
        check("git 模式更新成功", pg.get("ok") is True, pg)
        check("git 模式拉到新代码", read(os.path.join(clone, "program", "src", "keep.py")) == "# v2 新代码\n",
              read(os.path.join(clone, "program", "src", "keep.py")))
        check("git 模式新增文件也在", os.path.exists(os.path.join(clone, "program", "src", "brand_new.py")))
        check("git 模式也留了备份", any(x.startswith("update_backup_")
                                       for x in os.listdir(updater.WORK)))

        # 保护开发者：有未提交改动 → 拒绝更新，改动保住
        write(os.path.join(clone, "program", "src", "keep.py"), "# 本地没提交的改动\n")
        updater.reset_progress()
        updater.apply(wait=True)
        pg2 = updater.progress()
        check("有未提交改动 → 不更新", pg2.get("ok") is False, pg2)
        check("未提交改动被保住",
              "本地没提交的改动" in read(os.path.join(clone, "program", "src", "keep.py")),
              read(os.path.join(clone, "program", "src", "keep.py")))
        sh("checkout", "--", ".", cwd=clone)

        # 保护开发者：本地有未推送的提交 → 拒绝更新，提交保住
        sh("pull", "-q", "origin", "master", cwd=clone)
        write(os.path.join(clone, "program", "src", "local_only.py"), "# 只在本地\n")
        sh("add", "-A", cwd=clone)
        sh("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "local", cwd=clone)
        updater.reset_progress()
        updater.apply(wait=True)
        pg3 = updater.progress()
        # 保护开发者：本地有未推送提交、但远端没有新东西 → 什么都不动，报「已是最新」
        check("有未推送提交但远端没新东西 → 不算失败", pg3.get("ok") is True, pg3)
        check("这种情况标成「已是最新」", pg3.get("uptodate") is True, pg3)
        check("进度消息写的是已是最新", "最新" in str(pg3.get("message") or ""), pg3)
        check("未推送的提交还在", os.path.exists(os.path.join(clone, "program", "src", "local_only.py")))
    else:
        print("  skip  git 模式（这台机器没装 git）")

    # ---------------- 8 版本号一致性（2026-11-22 加：11-22.1 只写日志、忘了 bump）
    import re as _re
    repo = os.path.dirname(PROGRAM)
    vj = os.path.join(repo, "version.json")
    vpy = os.path.join(PROGRAM, "src", "version.py")
    if os.path.isfile(vj) and os.path.isfile(vpy):
        try:
            jd = json.loads(read(vj))
        except Exception:
            jd = {}
        jv = str(jd.get("version") or "")
        m = _re.search(r'VERSION\s*=\s*["\']([^"\']+)["\']', read(vpy))
        pv = m.group(1) if m else ""
        check("version.json 与 version.py 版本号一致", bool(jv) and jv == pv, (jv, pv))
        check("版本号格式 YYYY-MM-DD.N", bool(_re.match(r"^\d{4}-\d{2}-\d{2}\.\d+$", jv)), jv)
        check("version.json 有 url", bool(jd.get("url")), jd)
    else:
        print("  skip  版本号一致性（找不到仓库根 version.json）")

    # ---------------- 9 打包版（exe）不许假装能更新
    # 真实踩到的坑：11-06 的便携版把「更新」写进了 exe 上一级目录（release/ 里那套
    # 源码副本），exe 本身一个字没变 → 每次重开都还在提示同一个更新。
    updater.reset_progress()
    orig_frozen = updater._frozen
    orig_exec = sys.executable
    updater._frozen = lambda: True
    try:
        d4 = updater.detect()
        d4 = updater.detect()
        # 新形态（2026-12-02 起）：包内有 program/src → 可打补丁、可下代码更新
        check("源码版打包版识别为 portable-src", d4.get("mode") == "portable-src", d4)
        check("源码版打包版 can_auto=True", d4.get("can_auto") is True, d4)
        check("源码版打包版能打补丁", updater.patch_supported() is True)
        # 旧形态（代码全在 exe 里，包内没有 program/src）→ 只能整包换
        old_src = updater._src_dir
        updater._src_dir = lambda: os.path.join(tmp, "nowhere", "program", "src")
        try:
            d5 = updater.detect()
            check("老形态识别为 portable", d5.get("mode") == "portable", d5)
            check("老形态 can_auto=False", d5.get("can_auto") is False, d5)
            check("老形态拒绝原因写清楚", "exe" in (d5.get("git_detail") or ""), d5)
            check("老形态不能打补丁", updater.patch_supported() is False)
            updater.apply(wait=True)
            p4 = updater.progress()
            check("老形态 apply 直接拒绝", p4.get("ok") is False, p4)
        finally:
            updater._src_dir = old_src
        check("打包版没动本地文件", read(os.path.join(prog, "src", "keep.py")) == "# 新版本\n")
        # ROOT 不许指到 exe 上一级
        fake_dir = os.path.join(tmp, "app")
        os.makedirs(fake_dir, exist_ok=True)
        sys.executable = os.path.join(fake_dir, "和纱.exe")
        u5, r5 = updater._dirs()
        same = lambda a, b: os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
        check("打包版 ROOT = exe 所在目录（不是上一级）",
              same(u5, fake_dir) and same(r5, fake_dir), (u5, r5))
    finally:
        updater._frozen = orig_frozen
        sys.executable = orig_exec
        updater.reset_progress()

    print("[更新日志选择] 更新完成后弹窗要显示本次安装的多份更新日志")
    docs = os.path.join(tmp, "docs")
    os.makedirs(docs, exist_ok=True)
    write(os.path.join(docs, "更新日志_2026-11-02.md"), "# 11-02 旧版\n\n旧内容\n")
    write(os.path.join(docs, "更新日志_2026-11-10_16-20-00.md"), "# 11-10 版\n\n内容 A\n")
    write(os.path.join(docs, "更新日志_2026-11-22_14-25-00.md"), "# 11-22 版\n\n内容 B\n")
    write(os.path.join(docs, "开发日志_2026-11-22_15-00-00.md"), "# 开发日志（不算）\n")
    es = api_update.pick_changelogs(docs, "2026-11-10.1", "2026-11-23.2")
    check("跨版本安装：选中 11-10 到 11-22 两份日志", len(es) == 2, [e["file"] for e in es])
    check("按时间从旧到新排序", [e["date"] for e in es] == ["2026-11-10", "2026-11-22"],
          [e["date"] for e in es])
    check("旧于 from 的日志不显示", all("11-02" not in e["file"] for e in es))
    check("没有开发日志混进来", all("开发日志" not in e["file"] for e in es))
    check("不传 from 时显示到 to 为止的全部日志",
          len(api_update.pick_changelogs(docs, "", "2026-11-23.2")) == 3)

    print("[更新提示策略] 打包版没更新就一直提醒；右键忽略才停；源码安装隔几天再提醒")
    seen = os.path.join(tmp, "update_seen.json")
    orig_seen_path = api_update._seen_path
    api_update._seen_path = lambda: seen

    class _H:
        """只给 _decide_show 用的最小 handler（要 self.path / 不用 _json）"""
        def __init__(self, path="/api/update"):
            self.path = path

    try:
        h = _H()
        f = api_update.UpdateApi._decide_show
        check("打包版第一次：弹", f(h, "2999-01-01.0", True) is True)
        check("打包版第二次启动：还弹（没换新包）", f(h, "2999-01-01.0", True) is True)
        rec = json.load(io.open(seen, encoding="utf-8"))
        check("打包版提醒不写 ack", rec.get("ack") is False, rec)
        # 右键「忽略这个版本」= 前端调 /api/update/ack
        api_update._write_seen({"version": "2999-01-01.0", "notified_at": int(time.time()),
                                "ack": True, "acked_at": int(time.time())})
        check("右键忽略后：打包版不再弹", f(h, "2999-01-01.0", True) is False)
        check("手动检查更新（force）仍然弹", f(_H("/api/update?force=1"), "2999-01-01.0", True) is True)
        # 源码安装：同一版本刚提示过 → 不当场再弹（隔 REMIND_DAYS 天）
        os.remove(seen)
        check("源码安装第一次：弹", f(h, "2999-01-02.0", False) is True)
        check("源码安装同一版本马上再查：不弹", f(h, "2999-01-02.0", False) is False)
        api_update._write_seen({"version": "2999-01-02.0",
                                "notified_at": int(time.time()) - api_update.REMIND_DAYS * 86400 - 5,
                                "ack": False})
        check("源码安装过了 REMIND_DAYS：再弹", f(h, "2999-01-02.0", False) is True)
    finally:
        api_update._seen_path = orig_seen_path

    print("[打包版整包自更新] 下载好的新包解压 → 批处理等退出后替换 → 用户数据不动")
    orig_frozen2 = updater._frozen
    orig_root, orig_work = updater.ROOT, updater.WORK
    try:
        updater._frozen = lambda: True
        check("解包版：有 https 地址就支持自更新",
              updater.portable_supported("https://x/y/wa2.zip") is True)
        check("解包版：地址为空就不支持", updater.portable_supported("") is False)

        sb = os.path.join(tmp, "sb")
        app = os.path.join(sb, "app")
        write(os.path.join(app, "和纱.exe"), "OLD EXE")
        write(os.path.join(app, "_internal", "old.dll"), "old")
        write(os.path.join(app, "config.json"), '{"api_key":"user-key"}')
        write(os.path.join(app, "prefs.json"), '{"ui_alpha":0.8}')
        write(os.path.join(app, "characters", "c1", "sessions", "s1.json"), '{"messages":[]}')
        write(os.path.join(app, "logs", "a.log"), "log")
        write(os.path.join(app, "update_seen.json"), '{"ack":true}')
        new = os.path.join(sb, "newpkg", "和纱_9999-01-01.0_test")
        write(os.path.join(new, "和纱.exe"), "NEW EXE")
        write(os.path.join(new, "_internal", "new.dll"), "new")
        write(os.path.join(new, "config.json"), '{"api_key":""}')
        write(os.path.join(new, "新增文件.txt"), "x")
        # 先验证 _portable_stage 能认出包根 / exe
        zp = os.path.join(sb, "pkg.zip")
        with zipfile.ZipFile(zp, "w") as z:
            for dp, _dn, fns in os.walk(os.path.join(sb, "newpkg")):
                for fn in fns:
                    p2 = os.path.join(dp, fn)
                    z.write(p2, os.path.relpath(p2, os.path.join(sb, "newpkg")))
        work2 = os.path.join(app, "work_scratch")
        updater.ROOT, updater.WORK = app, work2
        tmp2 = os.path.join(work2, "portable_update")
        os.makedirs(tmp2, exist_ok=True)
        root2, exe2 = updater._portable_stage(zp, tmp2)
        check("解压新包：找到包根", os.path.basename(root2) == "和纱_9999-01-01.0_test", root2)
        check("解压新包：找到 exe", exe2 == "和纱.exe", exe2)
        bat = updater._write_portable_batch(tmp2)
        check("批处理写出来了", os.path.isfile(bat))
        r = subprocess.run(["cmd.exe", "/c", bat, root2, app, exe2, tmp2],
                           env=dict(os.environ, WA2_UPD_NO_RESTART="1"),
                           capture_output=True, text=True, timeout=120)
        check("批处理替换成功", r.returncode == 0, (r.returncode, (r.stdout or "")[-300:]))
        check("exe 换成新的", read(os.path.join(app, "和纱.exe")) == "NEW EXE")
        check("新包的 _internal 文件进来了",
              os.path.isfile(os.path.join(app, "_internal", "new.dll")))
        check("新包带的新文件进来了", os.path.isfile(os.path.join(app, "新增文件.txt")))
        check("用户 config.json 没被覆盖",
              read(os.path.join(app, "config.json")) == '{"api_key":"user-key"}')
        check("存档没动", os.path.isfile(os.path.join(app, "characters", "c1", "sessions", "s1.json")))
        check("日志没动", os.path.isfile(os.path.join(app, "logs", "a.log")))
        check("update_seen 没动", read(os.path.join(app, "update_seen.json")) == '{"ack":true}')
        check("zip 已清掉", not os.path.isfile(os.path.join(tmp2, "master.zip")))
    finally:
        updater._frozen = orig_frozen2
        updater.ROOT, updater.WORK = orig_root, orig_work

    print("[打补丁接口] apply_patch_text：先备份再落盘，打不上一个文件都不改")
    orig_root2, orig_work2 = updater.ROOT, updater.WORK
    try:
        pr = os.path.join(tmp, "patchroot")
        write(os.path.join(pr, "program", "src", "x.py"), "a\nb\nc\n")
        updater.ROOT, updater.WORK = pr, os.path.join(pr, "work_scratch")
        good = """diff --git a/program/src/x.py b/program/src/x.py
--- a/program/src/x.py
+++ b/program/src/x.py
@@ -1,3 +1,3 @@
 a
-b
+B
 c
"""
        rp = updater.apply_patch_text(good)
        check("打补丁成功", rp.get("ok") is True, rp)
        check("文件改对了", read(os.path.join(pr, "program", "src", "x.py")) == "a\nB\nc\n",
              read(os.path.join(pr, "program", "src", "x.py")))
        check("留了备份目录", bool(rp.get("backup")) and os.path.isdir(rp.get("backup")), rp.get("backup"))
        bad = """diff --git a/program/src/x.py b/program/src/x.py
--- a/program/src/x.py
+++ b/program/src/x.py
@@ -1,3 +1,3 @@
 nope
-totally
+different
 context
"""
        rp2 = updater.apply_patch_text(bad)
        check("打不上时整体失败", rp2.get("ok") is False, rp2)
        check("失败时文件没动", read(os.path.join(pr, "program", "src", "x.py")) == "a\nB\nc\n")
    finally:
        updater.ROOT, updater.WORK = orig_root2, orig_work2

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), " / ".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
