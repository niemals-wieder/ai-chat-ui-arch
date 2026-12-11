# -*- coding: utf-8 -*-
"""启动自清理：把「父进程已经死掉」的语音/翻译子进程收掉。

背景（2026-12-08 用户报「语音服务突然下线」）：程序被强杀/崩溃退出时，
它拉起的 GPT-SoVITS 进程（共享 9880、翻译 9881、角色池 9882~9897）不会跟着退出，
变成孤儿一直占着端口和显存。下次开程序要么复用到一个半死的进程、要么新进程起不来，
界面就一路「语音进程加载中（503）」。

这里只做一件事：扫描这些端口上的监听进程，**父进程已消失**才杀。
父进程还活着（另一个正常实例）的一律不碰 —— 那是可以复用的健康进程。

Windows only；拿不到进程信息时返回 []（宁可不清理，也不误杀）。
"""
import ctypes
import ctypes.wintypes as wt
import os
import re
import subprocess

IS_WIN = os.name == "nt"

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MAX_PATH = 260


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wt.DWORD),
        ("szExeFile", ctypes.c_wchar * MAX_PATH),
    ]


def _snapshot():
    """{pid: ppid}；失败返回 None。"""
    if not IS_WIN:
        return None
    k32 = ctypes.windll.kernel32
    h = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not h or h == ctypes.c_void_p(-1).value:
        return None
    out = {}
    try:
        ent = _PROCESSENTRY32W()
        ent.dwSize = ctypes.sizeof(ent)
        if not k32.Process32FirstW(h, ctypes.byref(ent)):
            return None
        while True:
            out[int(ent.th32ProcessID)] = int(ent.th32ParentProcessID)
            if not k32.Process32NextW(h, ctypes.byref(ent)):
                break
    finally:
        k32.CloseHandle(h)
    return out


def exe_path(pid):
    """进程可执行文件全路径（小写）；拿不到返回 ""。"""
    if not IS_WIN or not pid:
        return ""
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(MAX_PATH * 4)
        size = wt.DWORD(len(buf))
        if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value.lower()
    finally:
        k32.CloseHandle(h)


def listeners(ports):
    """{port: pid}：netstat 里处于 LISTENING 的 TCP 端口 → 进程号。"""
    if not IS_WIN:
        return {}
    want = {int(p) for p in ports if p}
    if not want:
        return {}
    try:
        out = subprocess.check_output(["netstat", "-ano", "-p", "tcp"],
                                      stderr=subprocess.DEVNULL).decode("mbcs", "ignore")
    except Exception:
        return {}
    found = {}
    for ln in out.splitlines():
        if "LISTENING" not in ln.upper():
            continue
        m = re.search(r":(\d+)\s+\S+\s+LISTENING\s+(\d+)", ln, re.I)
        if not m:
            continue
        port, pid = int(m.group(1)), int(m.group(2))
        if port in want and port not in found:
            found[port] = pid
    return found


def _is_orphan(pid, snap):
    """判断一个进程是不是「没人管」的孤儿。

    沿父进程链往上走，但**只穿过 python 进程**：正常程序拉起的语音进程，
    父链一般是 python（本程序）→ python（启动器/run_dev）→ 普通程序（cmd/explorer），
    碰到非 python 的父进程就认为「有人在管」，不算孤儿。
    之所以不能一路走到进程树根：用户从已关闭的命令行/启动器里启动程序时，
    链顶本来就是死的，会把**正在用的**语音进程误杀（2026-12-08 实测误杀过一次）。
    """
    cur = pid
    for _ in range(12):                 # 防御环
        ppid = snap.get(cur)
        if ppid is None:
            return False                # 进程自己都查不到
        if ppid in (0, 4):
            return False
        if ppid not in snap:
            return True                 # python 父进程已经不在了 = 孤儿
        if "python" not in exe_path(ppid):
            return False                # 父进程是普通程序（cmd/explorer）→ 有人在管
        cur = ppid
    return False


def clean(ports, expect_exe="", exclude_pids=(), log=None):
    """杀掉监听在 ports 上、且父进程已不在的进程。

    expect_exe 不为空时只处理可执行文件路径包含它的进程（防止误杀别的程序）。
    返回 [(port, pid, ppid), ...]。
    """
    snap = _snapshot()
    if not snap:
        return []
    me = os.getpid()
    keep = {me}
    for p in (exclude_pids or ()):
        try:
            keep.add(int(p))
        except Exception:
            pass
    want_exe = (expect_exe or "").lower()
    killed = []
    for port, pid in listeners(ports).items():
        if pid in keep:
            continue
        exe = exe_path(pid)
        if want_exe and want_exe not in exe:
            continue
        ppid = snap.get(pid)
        if ppid is None:
            continue                      # 刚退出
        if not _is_orphan(pid, snap):
            continue                      # 整条父进程链都还在 → 别的实例在用，别碰
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10)
            killed.append((port, pid, ppid))
            if log:
                log("语音进程池：回收孤儿进程 pid=%d（端口 %d，父进程 %s 已退出）"
                    % (pid, port, ppid))
        except Exception:
            pass
    return killed
