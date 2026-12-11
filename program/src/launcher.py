# -*- coding: utf-8 -*-
"""打包版启动器：**优先从磁盘上的 program/src 加载代码**，没有才用冻结在 exe 里的那份。

这是「给 exe 一个能打补丁的接口」的地基：
    PyInstaller 冻结后，程序模块都在 PYZ 里，磁盘上改 .py 一点用都没有 ——
    所以补丁（other/docs/patches/*.patch 那种 git diff）打不进 exe。
这里把入口换成 launcher：启动时如果 <exe 目录>/program/src 存在，就装一个
meta_path finder，让 `import api_update` 这种一律先找磁盘上的源码（补丁改的就是它），
再把 program/src/main.py 当主程序跑起来；找不到外部源码时退回冻结版 main。

另外两件事（否则「一键更新」会把更新能力自己冲掉）：
1. <exe 目录>/update_keep/ 里放一份 updater.py / api_update.py / patchkit.py，
   这三个模块**永远优先用这份**（GitHub 上的公开代码还没有它们，更新会覆盖 program/src）。
2. 更新后 main.py 会是 GitHub 上的公开版，可能没有 /api/patch/apply 路由 ——
   这里给 Handler.do_POST 包一层，把补丁接口补回去。

依赖（webview / PIL / bottle …）照样用 PyInstaller 打进 _internal。
"""
import os
import sys

# 更新能力自身模块：优先用包内 update_keep 的这份，别被 GitHub 快照覆盖
KEEP_MODS = ("updater", "api_update", "patchkit")


def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _install_finder(src, keep_dir):
    """让 program/src（和 update_keep）里的 .py 优先于 PYZ 里的冻结副本被 import。"""
    import importlib.abc
    import importlib.machinery
    import importlib.util

    src = os.path.abspath(src)
    keep_dir = os.path.abspath(keep_dir) if keep_dir else ""

    class _SrcFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, fullname, path=None, target=None):
            if "." in fullname:                 # 应用代码都是顶层模块
                return None
            cands = []
            if keep_dir and fullname in KEEP_MODS:
                cands.append(os.path.join(keep_dir, fullname + ".py"))
            cands.append(os.path.join(src, fullname + ".py"))
            for p in cands:
                if os.path.isfile(p):
                    return importlib.util.spec_from_file_location(
                        fullname, p, loader=importlib.machinery.SourceFileLoader(fullname, p))
            return None

    sys.meta_path.insert(0, _SrcFinder())
    for d in (keep_dir, src):
        if d and d not in sys.path:
            sys.path.insert(0, d)


def _ensure_patch_route(mod):
    """公开版 main.py 没有 /api/patch/apply 路由时补上（更新后仍能打补丁）。"""
    H = getattr(mod, "Handler", None)
    orig = getattr(H, "do_POST", None) if H is not None else None
    if orig is None:
        return
    try:
        import inspect
        if "/api/patch/apply" in (inspect.getsource(orig) or ""):
            return
    except Exception:
        pass

    def do_POST(self):
        if self.path.startswith("/api/patch/apply"):
            try:
                import api_update
                return api_update.UpdateApi._patch_apply(self)
            except Exception as e:
                return self._json({"ok": False,
                                   "error": "%s: %s" % (type(e).__name__, e)})
        return orig(self)

    H.do_POST = do_POST


def main():
    app = _app_dir()
    src = os.path.join(app, "program", "src")
    entry = os.path.join(src, "main.py")
    if os.path.isfile(entry):
        keep = os.path.join(app, "update_keep")
        _install_finder(src, keep if os.path.isdir(keep) else "")
        import main as app_main
        _ensure_patch_route(app_main)
        app_main.main()
        return
    # 没有外部源码：用冻结版（和以前完全一样）
    import main as frozen_main
    frozen_main.main()


if __name__ == "__main__":
    main()
