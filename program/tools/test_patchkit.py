# -*- coding: utf-8 -*-
"""内置打补丁器（patchkit.py）的自测：不联网、只在临时目录里写。

跑法：
    cd program
    build_env/venv/Scripts/python.exe tools/test_patchkit.py

验的是：
  1. 解析 git diff（改 / 新增 / 删除三种）
  2. 修改：内容改对
  3. 新增：文件建出来、内容对
  4. 删除：文件没了
  5. 上下文对不上 → 整体失败，一个文件都不改（先把所有 hunk 算完再落盘）
  6. 偏移容错：补丁行号差一点也能按上下文找到
  7. 路径带 .. / 绝对路径 → 拒绝（不许跑出根目录）
  8. 多文件里只要一个失败，其余也不落盘
"""
import io
import os
import shutil
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PROGRAM, "src"))

import patchkit  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:300]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    io.open(p, "w", encoding="utf-8", newline="").write(text)


def read(p):
    return io.open(p, encoding="utf-8", newline="").read() if os.path.exists(p) else None


MOD_DIFF = """diff --git a/program/src/a.py b/program/src/a.py
--- a/program/src/a.py
+++ b/program/src/a.py
@@ -1,3 +1,4 @@
 one
-two
+two2
 three
+four
"""

NEW_DIFF = """diff --git a/program/src/new.py b/program/src/new.py
new file mode 100644
--- /dev/null
+++ b/program/src/new.py
@@ -0,0 +1,2 @@
+hello
+world
"""

DEL_DIFF = """diff --git a/program/src/gone.py b/program/src/gone.py
deleted file mode 100644
--- a/program/src/gone.py
+++ /dev/null
@@ -1 +0,0 @@
-bye
"""


def main():
    root = tempfile.mkdtemp(prefix="pk_")
    try:
        write(os.path.join(root, "program", "src", "a.py"), "one\ntwo\nthree\n")
        write(os.path.join(root, "program", "src", "gone.py"), "bye\n")

        print("[解析]")
        ps = patchkit.parse(MOD_DIFF + NEW_DIFF + DEL_DIFF)
        check("解析出 3 个文件条目", len(ps) == 3, len(ps))
        check("改文件识别正确", ps[0].old == "program/src/a.py", ps[0].old)
        check("新增识别正确", ps[1].create is True and ps[1].new == "program/src/new.py", ps[1].new)
        check("删除识别正确", ps[2].delete is True, ps[2].delete)
        try:
            patchkit.parse("diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ bad @@\n")
            bad_raises = False
        except ValueError:
            bad_raises = True
        check("坏 hunk 头会报错", bad_raises)

        print("[应用]")
        r = patchkit.apply_to(root, MOD_DIFF + NEW_DIFF + DEL_DIFF)
        check("整体 ok", r.get("ok") is True, r)
        check("改文件内容对", read(os.path.join(root, "program", "src", "a.py"))
              == "one\ntwo2\nthree\nfour\n",
              read(os.path.join(root, "program", "src", "a.py")))
        check("新增文件建出来", read(os.path.join(root, "program", "src", "new.py"))
              == "hello\nworld\n",
              read(os.path.join(root, "program", "src", "new.py")))
        check("删除的文件没了",
              not os.path.exists(os.path.join(root, "program", "src", "gone.py")))
        check("统计里有 新增1 / 删除1 / 修改2",
              (r.get("created") == ["program/src/new.py"]
               and r.get("deleted") == ["program/src/gone.py"] and len(r.get("modified")) == 2), r)

        print("[对不上就别动]")
        write(os.path.join(root, "program", "src", "b.py"), "x\ny\nz\n")
        bad = """diff --git a/program/src/b.py b/program/src/b.py
--- a/program/src/b.py
+++ b/program/src/b.py
@@ -1,3 +1,3 @@
 totally
 different
 context
-here
+nope
"""
        ok_diff = """diff --git a/program/src/b.py b/program/src/b.py
--- a/program/src/b.py
+++ b/program/src/b.py
@@ -1,3 +1,3 @@
 x
-y
+Y
 z
"""
        r2 = patchkit.apply_to(root, bad + ok_diff)
        check("有一个文件对不上 → 整体失败", r2.get("ok") is False, r2)
        check("失败时 b.py 没被改", read(os.path.join(root, "program", "src", "b.py")) == "x\ny\nz\n",
              read(os.path.join(root, "program", "src", "b.py")))
        check("失败原因里点了文件名",
              any("b.py" in str(f.get("file") or "") for f in r2.get("failed") or []), r2.get("failed"))

        print("[行号偏移容错]")
        write(os.path.join(root, "program", "src", "c.py"), "head\nalpha\nbeta\ngamma\ntail\n")
        shifted = """diff --git a/program/src/c.py b/program/src/c.py
--- a/program/src/c.py
+++ b/program/src/c.py
@@ -2,3 +2,3 @@
 alpha
-beta
+BETA
 gamma
"""
        r3 = patchkit.apply_to(root, shifted)
        check("行号差一点也能打上", r3.get("ok") is True and
              read(os.path.join(root, "program", "src", "c.py"))
              == "head\nalpha\nBETA\ngamma\ntail\n", (r3, read(os.path.join(root, "program", "src", "c.py"))))

        print("[不许跑出根目录]")
        evil = """diff --git a/../evil.py b/../evil.py
new file mode 100644
--- /dev/null
+++ b/../evil.py
@@ -0,0 +1 @@
+evil
"""
        r4 = patchkit.apply_to(root, evil)
        check(".. 路径被拒", r4.get("ok") is False, r4)
        check("根目录外没写出文件",
              not os.path.exists(os.path.join(os.path.dirname(root), "evil.py")))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), " / ".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
