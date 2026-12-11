# -*- coding: utf-8 -*-
"""一键更新：把本机代码更新到 GitHub 上 master 的最新版。

为什么不用补丁串：补丁是「对某个基线」的 diff，用户连着漏两版就没法按顺序打。
这里直接取最新整份代码：

    git 模式：仓库本来就是 clone 下来的 → fetch + reset --hard origin/master
    zip 模式：不是 git 仓库 → 下载 codeload 的 master 快照，只覆盖**代码/文档**白名单

两种情况都**不碰用户数据**：`program/build_env/`（角色、存档、缓存、venv）、
`program/res/`（素材）、`program/logs/` 都不在白名单里。
覆盖前先把要动的目录备份到 `program/work_scratch/update_backup_<时间>/`，
失败就还原。

对外：
    detect()     → 用哪种模式、能不能自动更新
    apply()      → 真正执行（后台线程里跑，进度问 progress()）
    progress()   → {"running", "stage", "percent", "message", "ok", "error", ...}
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

import version as _ver

def _frozen():
    """打包版（PyInstaller 的 exe）：代码冻在 exe 里，磁盘上没有可覆盖的源码树"""
    return bool(getattr(sys, "frozen", False) or getattr(sys, "_MEIPASS", None))


def _dirs():
    """(UP, ROOT)。源码安装：UP=program/、ROOT=仓库根；打包版：两个都=exe 目录。

    打包版**不能**用 `__file__` 算根：冻结后 `__file__` 落在 `_internal/` 里，
    再往上两层会指到 exe 的**上一级目录**。2026-11-22 实测：11-06 的便携版因此把
    「更新」写进了 `release/` 里另一套源码副本，exe 本身一个字没变 —— 用户看到的现象
    就是「点了更新，每次重新打开又要再点一遍」。
    """
    if _frozen():
        app = os.path.dirname(os.path.abspath(sys.executable))
        return app, app
    up = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # program/
    return up, os.path.dirname(up)                                     # 仓库根（可能没有 .git）


UP, ROOT = _dirs()
WORK = os.path.join(UP, "work_scratch")

# 只覆盖这些（代码 + 文档）；用户数据一个都不在里面
WL_DIRS = ("program/src", "program/tools", "program/tests", "other/docs")
WL_FILES = ("README.md", "AGENTS.md", "LICENSE", "NOTICE.md", "version.json",
            "config.example.json", ".gitignore", "other/.gitignore",
            "other/项目说明（中文）.txt", "program/启动程序.bat")
# zip 里没了的旧文件也要删（否则改名/删模块会留下孤儿），只删这些后缀
CLEAN_EXT = (".py", ".js", ".css", ".html", ".md", ".json", ".bat", ".txt", ".patch")

ZIP_URL = "https://codeload.github.com/%s/zip/refs/heads/master" % _ver.REPO

_PROGRESS = {"running": False, "stage": "", "percent": 0, "message": "",
             "ok": None, "error": "", "version": "", "mode": "", "started": 0.0}
_LOCK = threading.Lock()
_THREAD = None


# ---------------------------------------------------------------- 检测
def _git_ok():
    """仓库是不是 git clone 出来的，且 git 能用"""
    exe = shutil.which("git")
    if not exe:
        return False, "没装 git"
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return False, "不是 git 仓库（zip 安装）"
    return True, exe


def _src_dir():
    """包内/仓库里的源码目录（exe 版由 launcher.py 从这里加载代码）"""
    return os.path.join(ROOT, "program", "src")


def frozen_src_mode():
    """打包版但源码在包内 program/src（可打补丁的形态）"""
    return _frozen() and os.path.isdir(_src_dir())


def detect():
    """能不能自动更新、走哪条路"""
    whitelist = list(WL_DIRS) + [f for f in WL_FILES]
    if _frozen():
        if frozen_src_mode():
            # 打包版 + 包内源码：exe 只带依赖，代码从 <exe目录>/program/src 加载 →
            # 补丁能打、更新只要下几 MB 代码（不用整包换）
            return {"ok": True, "mode": "portable-src", "can_auto": True, "git": False,
                    "git_detail": "打包版（源码在包内 program/src）：下载最新代码覆盖即可",
                    "root": ROOT, "zip_url": ZIP_URL, "whitelist": whitelist}
        # 老形态的打包版：代码全在 exe 里，没有源码可覆盖
        return {"ok": True, "mode": "portable", "can_auto": False, "git": False,
                "git_detail": "打包版（exe）：代码在 exe 内部，只能整包替换",
                "root": ROOT, "zip_url": ZIP_URL, "whitelist": whitelist}
    ok, detail = _git_ok()
    mode = "git" if ok else "zip"
    return {"ok": True, "mode": mode, "can_auto": True,
            "git": ok, "git_detail": "" if ok else detail,
            "root": ROOT, "zip_url": ZIP_URL, "whitelist": whitelist}


# ---------------------------------------------------------------- 进度
def progress():
    with _LOCK:
        return dict(_PROGRESS)


def _set(**kw):
    with _LOCK:
        _PROGRESS.update(kw)


# ---------------------------------------------------------------- 备份 / 还原
def _backup_paths(paths):
    ts = time.strftime("%Y%m%d_%H%M%S")
    dst = os.path.join(WORK, "update_backup_%s" % ts)
    os.makedirs(dst, exist_ok=True)
    made = []
    for rel in paths:
        src = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.exists(src):
            continue
        out = os.path.join(dst, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        try:
            if os.path.isdir(src):
                shutil.copytree(src, out)
            else:
                shutil.copy2(src, out)
            made.append(rel)
        except Exception:
            pass
    return dst, made


def _restore(dst, made):
    for rel in made:
        src = os.path.join(dst, rel.replace("/", os.sep))
        out = os.path.join(ROOT, rel.replace("/", os.sep))
        try:
            if os.path.isdir(src):
                shutil.rmtree(out, ignore_errors=True)
                shutil.copytree(src, out)
            else:
                shutil.copy2(src, out)
        except Exception:
            pass


# ---------------------------------------------------------------- zip 模式
def _download_zip(url, dst_dir, timeout=120, tag=""):
    import urllib.request
    os.makedirs(dst_dir, exist_ok=True)
    zp = os.path.join(dst_dir, "master.zip")
    req = urllib.request.Request(url, headers={"User-Agent": "WA2-Kazusa-Bot"})
    with urllib.request.urlopen(req, timeout=timeout) as r, io.open(zp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            buf = r.read(64 * 1024)
            if not buf:
                break
            f.write(buf)
            got += len(buf)
            if total:
                _set(percent=min(70, int(got * 70 / total)),
                     message=(tag + " %.1f / %.1f MB" % (got / 1048576.0, total / 1048576.0)))
    return zp


def _apply_zip(zip_url=None, allow_frozen=False):
    if _frozen() and not allow_frozen:
        raise RuntimeError("打包版（exe）不能原地更新：请下载新的压缩包")
    tmp = tempfile.mkdtemp(prefix="wa2_upd_")
    try:
        zp = _download_zip(zip_url or ZIP_URL, tmp)
        _set(stage="解压", percent=62, message="解压中")
        with zipfile.ZipFile(zp) as z:
            z.extractall(os.path.join(tmp, "x"))
        tops = [d for d in os.listdir(os.path.join(tmp, "x")) if
                os.path.isdir(os.path.join(tmp, "x", d))]
        if not tops:
            raise RuntimeError("zip 里没有目录")
        new_root = os.path.join(tmp, "x", tops[0])
        _set(stage="备份", percent=68, message="备份现有代码")
        dst, made = _backup_paths(list(WL_DIRS) + [f for f in WL_FILES if os.path.exists(
            os.path.join(ROOT, f.replace("/", os.sep)))])
        _set(stage="覆盖", percent=74, message="覆盖代码与文档（不动角色/素材/存档）")
        try:
            for rel in WL_DIRS:
                src = os.path.join(new_root, rel.replace("/", os.sep))
                out = os.path.join(ROOT, rel.replace("/", os.sep))
                if not os.path.isdir(src):
                    continue
                if os.path.isdir(out):
                    shutil.copytree(src, out, dirs_exist_ok=True)
                    # 删掉上游已经没有的文件（只删代码/文档后缀）
                    keep = set()
                    for dp, _dn, fns in os.walk(src):
                        for fn in fns:
                            keep.add(os.path.relpath(os.path.join(dp, fn), src).lower())
                    for dp, _dn, fns in os.walk(out):
                        for fn in fns:
                            rp = os.path.relpath(os.path.join(dp, fn), out).lower()
                            if rp in keep or not fn.lower().endswith(CLEAN_EXT):
                                continue
                            try:
                                os.remove(os.path.join(dp, fn))
                            except Exception:
                                pass
                else:
                    shutil.copytree(src, out)
            for rel in WL_FILES:
                src = os.path.join(new_root, rel.replace("/", os.sep))
                if os.path.isfile(src):
                    out = os.path.join(ROOT, rel.replace("/", os.sep))
                    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
                    shutil.copy2(src, out)
        except Exception:
            _set(stage="还原", percent=80, message="覆盖失败，正在还原")
            _restore(dst, made)
            raise
        ver = _local_version()
        _set(stage="完成", percent=100, message="已更新到 %s，重启程序生效" % ver)
        return {"ok": True, "mode": "zip", "version": ver, "backup": dst}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- git 模式
def _git_out(exe, *args):
    r = subprocess.run([exe, "-C", ROOT] + list(args), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    return (r.stdout or "").strip()


def _apply_git():
    if _frozen():
        raise RuntimeError("打包版（exe）不能原地更新：请下载新的压缩包")
    _ok, exe = _git_ok()          # 注意顺序：_git_ok() 返回 (能不能用, git 路径)
    # 保护开发者：有未提交改动 / 未推送提交时不 reset --hard（那会把人家的工作抹掉）
    # 只算「被跟踪文件的改动」，未跟踪文件（日志/临时文件）不算
    try:
        dirty = _git_out(exe, "status", "--porcelain", "--untracked-files=no")
    except Exception:
        dirty = ""
    if dirty:
        _set(stage="停止", percent=100, message="本机有未提交的改动，未更新")
        raise RuntimeError("本机有未提交的改动，先提交/撤销再更新（或用 zip 安装版）")
    _set(stage="备份", percent=20, message="备份现有代码")
    # 备份范围比 zip 模式再宽一点：reset --hard 会丢掉本地未提交的改动
    dst, made = _backup_paths(list(WL_DIRS) + [f for f in WL_FILES
                                               if os.path.exists(os.path.join(ROOT, f.replace("/", os.sep)))])
    try:
        _set(stage="拉取", percent=40, message="git fetch origin master")
        # 不用 --depth=1：浅克隆会切断历史，「本地有没有未推送提交」就判断不出来了
        subprocess.run([exe, "-C", ROOT, "fetch", "origin", "master"],
                       check=True, capture_output=True, timeout=300)
        # 本地和远端分叉到哪一步：ahead=本地有没推的提交，behind=远端有本地没有的
        try:
            ahead = int(_git_out(exe, "rev-list", "--count", "FETCH_HEAD..HEAD") or "0")
        except Exception:
            ahead = 0
        try:
            behind = int(_git_out(exe, "rev-list", "--count", "HEAD..FETCH_HEAD") or "0")
        except Exception:
            behind = 0
        if ahead > 0 and behind == 0:
            # 本地已经包含远端 master（自己就是更新源）：没有可拉的东西，别 reset，
            # 也别当失败——以前这里直接拒绝，前端就显示「更新失败 → 打开下载页」，
            # 作者本机（有未推送提交）每次点更新都白跳一趟下载页。
            msg = "已是最新（本地领先 GitHub %d 个提交，没动任何文件）" % ahead
            _set(stage="完成", percent=100, uptodate=True, message=msg)
            return {"ok": True, "mode": "git", "version": _local_version(),
                    "backup": dst, "uptodate": True, "message": msg}
        if ahead > 0:
            _set(stage="停止", percent=100,
                 message="本机与远端分叉（未推送 %d / 落后 %d），未更新" % (ahead, behind))
            raise RuntimeError("本机与远端分叉（未推送 %d / 落后 %d），先推送或手动合并再更新"
                               % (ahead, behind))
        _set(stage="切换", percent=70, message="git reset --hard origin/master")
        subprocess.run([exe, "-C", ROOT, "reset", "--hard", "FETCH_HEAD"],
                       check=True, capture_output=True, timeout=120)
    except Exception as e:
        _set(stage="还原", percent=80, message="git 更新失败，正在还原")
        _restore(dst, made)
        raise RuntimeError("git 更新失败：%s" % str(e)[:200])
    ver = _local_version()
    _set(stage="完成", percent=100, message="已更新到 %s，重启程序生效" % ver)
    return {"ok": True, "mode": "git", "version": ver, "backup": dst}


# ---------------------------------------------------------------- 打包版「整包自更新」
# 打包版（exe）改不了自己的代码，但可以整包换：
#   下载新的便携包 zip → 解压 → 起一个批处理，等本进程退出后把整个包覆盖过去 → 重启 exe。
# 用户数据一个都不碰：characters/（存档/角色）、config.json、prefs/memory/fewshot、
# logs/、cache/、update_seen.json、work_scratch/ 都在 robocopy 的排除表里。
PORTABLE_KEEP_DIRS = ("characters", "logs", "cache", "work_scratch", "sessions")
PORTABLE_KEEP_FILES = ("config.json", "prefs.json", "memory.json", "fewshot.json",
                       "update_seen.json")


def _http_url(url):
    return isinstance(url, str) and url.lower().startswith(("http://", "https://"))


def portable_supported(zip_url):
    """打包版能不能整包自更新：有 http(s) 下载地址就支持（地址来自 version.json 的 portable_url）"""
    return _frozen() and _http_url(zip_url)


def cleanup_stale():
    """上上次自更新留下的临时目录（下载的 zip / 解压出来的新包）在启动时清掉。"""
    d = os.path.join(WORK, "portable_update")
    if os.path.isdir(d) and not progress().get("running"):
        shutil.rmtree(d, ignore_errors=True)


def _portable_stage(zip_path, tmp):
    """解压便携包 zip，返回 (新包根目录, exe 文件名)。"""
    _set(stage="解压", percent=72, message="解压新版本")
    x = os.path.join(tmp, "x")
    shutil.rmtree(x, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(x)
    tops = [d for d in os.listdir(x) if os.path.isdir(os.path.join(x, d))]
    if not tops:
        raise RuntimeError("压缩包里没有顶层目录")
    new_root = os.path.join(x, tops[0])
    me = os.path.basename(os.path.abspath(sys.executable))
    exe = os.path.join(new_root, me)
    if not os.path.isfile(exe):
        cand = [f for f in os.listdir(new_root) if f.lower().endswith(".exe")]
        if not cand:
            raise RuntimeError("新包里找不到 exe")
        exe = cand[0]
    return new_root, os.path.basename(exe)


def _write_portable_batch(tmp):
    """生成替换用的批处理（**纯 ASCII**：路径都从命令行参数 %1~%4 传进来）。

    为什么不在 bat 里写死路径：bat 是文本文件，cmd 按当前代码页（有的机器是
    65001）逐行读，路径里的中文（比如「和纱_…」）会和文件编码打架，robocopy 直接
    找不到源目录（实测踩过）。命令行参数在 Windows 内部是 UTF-16，不受代码页影响。

    为什么不用 tasklist 等 PID 退出：`tasklist | find PID` 在无控制台的分离进程里
    会一直转（实测卡了十几分钟），改成「robocopy 失败就重试」——exe 还没退干净时
    覆盖 exe 会失败（errorlevel≥8），等 1 秒再试，最多 40 次。
    robocopy 只覆盖/新增，不删用户文件；最终失败就保留旧包原样。
    """
    lines = [
        "@echo off",
        "setlocal",
        'set "NEW=%~1"',
        'set "APP=%~2"',
        'set "EXE=%~3"',
        'set "TMPD=%~4"',
        "set TRIES=0",
        ":copy",
        'robocopy "%NEW%" "%APP%" /E /COPY:DAT /R:2 /W:1 /XD characters logs cache '
        'work_scratch sessions /XF config.json prefs.json memory.json fewshot.json '
        'update_seen.json >nul',
        "if not errorlevel 8 goto ok",
        "set /a TRIES+=1",
        "if %TRIES% GEQ 40 goto fail",
        "ping -n 2 127.0.0.1 >nul",
        "goto copy",
        ":ok",
        'if "%WA2_UPD_NO_RESTART%"=="1" goto done',
        'start "" "%APP%\\%EXE%"',
        ":done",
        'del /f /q "%TMPD%\\master.zip" >nul 2>&1',
        "exit /b 0",
        ":fail",
        "exit /b 1",
    ]
    bat = os.path.join(tmp, "apply_update.bat")
    with io.open(bat, "w", encoding="ascii", errors="replace", newline="\r\n") as f:
        f.write("\r\n".join(lines) + "\r\n")
    return bat


def _spawn_detached(bat, new_root, exe_name):
    """把批处理甩到一边跑：不继承我们的控制台、不随进程退出被杀。"""
    flags = 0
    for name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags |= int(getattr(subprocess, name, 0))
    subprocess.Popen(["cmd.exe", "/c", bat, new_root, ROOT, exe_name, os.path.dirname(bat)],
                     cwd=ROOT, close_fds=True, creationflags=flags)


def apply_portable(zip_url=None):
    """打包版整包自更新：下载 → 解压 → 起批处理 → 本进程退出让它替换并重启。"""
    if not _frozen():
        raise RuntimeError("只有打包版才走整包自更新")
    if not _http_url(zip_url):
        raise RuntimeError("没有下载地址：version.json 的 portable_url 是空的")
    if progress().get("running"):
        return progress()
    _set(running=True, stage="下载", percent=1, message="准备下载新版本",
         ok=None, error="", version="", mode="portable", started=time.time())
    tmp = os.path.join(WORK, "portable_update")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)

    def run():
        try:
            zp = _download_zip(zip_url, tmp, timeout=3600, tag="下载新版本")
            new_root, exe_name = _portable_stage(zp, tmp)
            _set(stage="替换", percent=92, message="新版本已下好，程序即将退出并替换文件")
            bat = _write_portable_batch(tmp)
            _spawn_detached(bat, new_root, exe_name)
            _set(running=False, ok=True, percent=100, version="",
                 message="新版本已就绪，正在退出更新")
            time.sleep(2.0)          # 留一点时间让前端读到「已就绪」
            os._exit(0)              # 进程退干净，批处理才能覆盖 exe
        except Exception as e:
            _set(running=False, ok=False, error="%s: %s" % (type(e).__name__, e),
                 message="更新失败")
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                import applog
                applog.warn("打包版自更新失败: %s" % e)
            except Exception:
                pass

    global _THREAD
    _THREAD = threading.Thread(target=run, daemon=True)
    _THREAD.start()
    return progress()


def _write_restart_batch(tmp):
    """只负责「等本进程退干净 → 重新启动 exe」的批处理（纯 ASCII，路径走参数）。"""
    lines = [
        "@echo off",
        "setlocal",
        'set "APP=%~1"',
        'set "EXE=%~2"',
        "ping -n 4 127.0.0.1 >nul",
        'start "" "%APP%\\%EXE%"',
        'del "%~f0" >nul 2>&1',
    ]
    bat = os.path.join(tmp, "restart.bat")
    with io.open(bat, "w", encoding="ascii", errors="replace", newline="\r\n") as f:
        f.write("\r\n".join(lines) + "\r\n")
    return bat


def schedule_restart(delay=1.5, hard_exit=False):
    """更新完自动重启：起个分离的批处理，等本进程退出后重新拉 exe。"""
    tmp = os.path.join(WORK, "restart")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    bat = _write_restart_batch(tmp)
    exe_name = os.path.basename(os.path.abspath(sys.executable))
    flags = 0
    for name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags |= int(getattr(subprocess, name, 0))
    subprocess.Popen(["cmd.exe", "/c", bat, ROOT, exe_name], cwd=ROOT,
                     close_fds=True, creationflags=flags)
    if hard_exit:
        def _bye():
            time.sleep(max(0.2, float(delay)))
            os._exit(0)
        threading.Thread(target=_bye, daemon=True).start()


# ---------------------------------------------------------------- 界面文件同步
# 打包版的界面文件在 _internal/ui2（build 时把 src/ui + res/assets 拷进去），
# 而「代码版更新/打补丁」只动 program/src —— 12-02 那次用户实测：
# 一键更新后后端是 12-02.1，但「环境设置 → 文本语言（对话框/回想）」还是没有，
# 因为 menubar.js 还在旧的 ui2 里。所以更新/打补丁之后要把 src/ui 的界面文件
# 同步进 ui2（**只同步源码类文件，不碰 ui2/assets 那 1.4GB 素材**），再重启。
UI_SKIP = ("assets", "text_cache", "__pycache__", ".DS_Store")


def ui_dst():
    """打包版界面目录：_MEIPASS/ui2（onedir 就是 <exe>/_internal/ui2）；源码模式返回空。"""
    if not _frozen():
        return ""
    base = getattr(sys, "_MEIPASS", "") or ROOT
    d = os.path.join(base, "ui2")
    return d if os.path.isdir(d) else ""


def mirror_ui(dst=None):
    """把 program/src/ui 下的界面文件同步进打包版 ui2；返回同步了几个文件。"""
    dst = dst or ui_dst()
    src = os.path.join(ROOT, "program", "src", "ui")
    if not (dst and os.path.isdir(src) and os.path.isdir(dst)):
        return 0
    n = 0
    for fn in os.listdir(src):
        p = os.path.join(src, fn)
        if not os.path.isfile(p) or fn in UI_SKIP:
            continue
        try:
            shutil.copy2(p, os.path.join(dst, fn))
            n += 1
        except Exception:
            pass
    if n:
        try:
            import applog
            applog.info("更新后同步界面文件 %d 个 → %s" % (n, dst))
        except Exception:
            pass
    return n


# ---------------------------------------------------------------- 打补丁
def patch_supported():
    """能不能给这个安装形态打补丁（源码安装 / 带 program/src 的打包版）"""
    return (not _frozen()) or frozen_src_mode()


def patch_root():
    """补丁打到哪：补丁里的路径都是 program/src/... 这种，根就是仓库根/包根"""
    if _frozen():
        if not frozen_src_mode():
            raise RuntimeError("这个包没有源码（代码冻在 exe 里），打不了补丁：请换整包更新")
        return ROOT
    return ROOT


def backup_for_patch():
    dst, _made = _backup_paths(["program/src", "program/tools"])
    return dst


def apply_patch_text(text):
    """把 unified diff（other/docs/patches/*.patch 那种）打到源码目录上。

    先备份到 work_scratch/patch_backup_<时间>/；patchkit 会「先全部算完再落盘」，
    所以打不上时一个文件都不会改。返回 {"ok", "files", "failed", "modified", "backup", ...}。
    """
    if not patch_supported():
        raise RuntimeError("这个包没有源码（代码冻在 exe 里），打不了补丁：请换整包更新")
    import patchkit
    root = patch_root()
    backup = backup_for_patch()
    res = patchkit.apply_to(root, text)
    res["backup"] = backup
    res["root"] = root
    if res.get("ok"):
        res["ui"] = mirror_ui()          # 补丁改了 src/ui 的话，同步进打包版 ui2
    return res


def _local_version():
    if _frozen():
        return _ver.VERSION          # 打包版没有 version.json，版本号就在 exe 里
    try:
        # utf-8-sig：记事本改过的 version.json 带 BOM，按 utf-8 读会直接抛异常
        with io.open(os.path.join(ROOT, "version.json"), encoding="utf-8-sig") as f:
            return str(json.load(f).get("version") or "")
    except Exception:
        return ""


# ---------------------------------------------------------------- 入口
def apply(zip_url=None, wait=False):
    """开始更新（默认后台线程）。返回进度快照。"""
    global _THREAD
    if _frozen() and not frozen_src_mode():
        # 老形态的便携包（代码全在 exe 里）：没有源码可覆盖，绝不假装更新
        _set(running=False, stage="停止", percent=0, ok=False,
             message="请下载新版本压缩包",
             error="这个包没有源码（代码在 exe 里），打不了补丁 / 不能原地更新："
                   "请下载新的整包，或用带 program/src 的源码版包")
        return progress()
    if progress().get("running"):
        return progress()
    _set(running=True, stage="准备", percent=2, message="准备更新",
         ok=None, error="", version="", mode="", started=time.time())
    ok, _detail = _git_ok()
    _set(mode="git" if ok else "zip")

    def run():
        try:
            res = _apply_git() if ok else _apply_zip(zip_url, allow_frozen=True)
            extra = {"uptodate": True} if res.get("uptodate") else {}
            _set(running=False, ok=True, version=res.get("version", ""),
                 percent=100, message=res.get("message") or "完成", **extra)
            if not ok and frozen_src_mode():
                # 源码版便携包：代码换好了，界面文件还在 ui2 里 —— 一起同步 + 自动重启
                n_ui = mirror_ui()
                _set(message="已更新到 %s（界面文件同步 %d 个），正在重启程序"
                     % (res.get("version") or "", n_ui))
                schedule_restart(delay=1.5, hard_exit=True)
        except Exception as e:
            _set(running=False, ok=False, error="%s: %s" % (type(e).__name__, e),
                 message="更新失败")
            try:
                import applog
                applog.warn("一键更新失败: %s" % e)
            except Exception:
                pass

    _THREAD = threading.Thread(target=run, daemon=True)
    _THREAD.start()
    if wait:
        _THREAD.join(timeout=600)
    return progress()


def reset_progress():
    """自测 / 重试用"""
    global _THREAD
    _THREAD = None
    _set(running=False, stage="", percent=0, message="", ok=None, error="",
         version="", mode="", started=0.0)
