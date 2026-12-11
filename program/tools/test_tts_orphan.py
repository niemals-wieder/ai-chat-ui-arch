# -*- coding: utf-8 -*-
"""语音孤儿进程自清理自测（tts_orphan.py）。

造一个真孤儿：中间进程拉起一个 TCP 监听子进程后自己退出，
监听进程的父进程就没了 —— 和「程序被强杀后残留的语音进程」同一种状态。
然后验证 clean() 只回收孤儿、不认识的可执行文件不碰。

    cd program && .\\build_env\\venv\\Scripts\\python.exe tools\\test_tts_orphan.py
"""
import base64
import os
import socket
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import tts_orphan  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:220]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def wait_listen(port, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if port in tts_orphan.listeners([port]):
            return True
        time.sleep(0.15)
    return False


def wait_unlisten(port, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if port not in tts_orphan.listeners([port]):
            return True
        time.sleep(0.15)
    return False


def spawn_orphan(port):
    """返回监听进程 pid（它的父进程会立刻退出）。"""
    listener = (
        "import socket,time\n"
        "s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
        "s.bind(('127.0.0.1',%d)); s.listen(5); time.sleep(120)\n" % port
    )
    mid = (
        "import base64,subprocess,sys,time\n"
        "code=base64.b64decode(sys.argv[1]).decode()\n"
        "g=subprocess.Popen([sys.executable,'-c',code])\n"
        "print(g.pid,flush=True)\n"
        "time.sleep(0.4)\n"
    )
    b64 = base64.b64encode(listener.encode()).decode()
    p = subprocess.Popen([sys.executable, "-c", mid, b64],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    pid = 0
    try:
        line = p.stdout.readline().strip()
        pid = int(line)
    finally:
        p.wait(timeout=20)
        try:
            p.stdout.close()
        except Exception:
            pass
    return pid


def main():
    snap = tts_orphan._snapshot()
    check("进程快照可用（含自己）", bool(snap) and os.getpid() in snap, bool(snap))
    mine = tts_orphan.exe_path(os.getpid())
    check("能拿到自己的 exe 路径", "python" in mine, mine)
    port = free_port()
    check("空闲端口没有监听", port not in tts_orphan.listeners([port]), port)

    pid = 0
    owner = 0
    try:
        pid = spawn_orphan(port)
        check("孤儿监听进程已起来", pid > 0 and wait_listen(port), pid)
        owners = tts_orphan.listeners([port])
        owner = next(iter(owners.values()), 0)
        check("监听进程的父进程已不在", bool(owner) and tts_orphan._is_orphan(owner, tts_orphan._snapshot()), owner)
        bad = tts_orphan.clean([port], expect_exe="definitely-not-our-python")
        check("可执行文件不匹配时不杀", not bad, bad)
        check("不匹配时端口仍被占", port in tts_orphan.listeners([port]), port)

        killed = tts_orphan.clean([port])
        check("孤儿被回收 1 个", len(killed) == 1, killed)
        # 监听者可能是 venv python 壳的子进程，杀的是「真正占端口的那个」，不是壳
        check("回收的是占端口的那个进程", bool(killed) and killed[0][1] == owner, (killed, owner))
        check("端口已释放", wait_unlisten(port), port)
        check("再清一次无事发生", tts_orphan.clean([port]) == [], "")
    finally:
        for p in (owner, pid):
            if not p:
                continue
            try:
                subprocess.run(["taskkill", "/PID", str(p), "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=10)
            except Exception:
                pass

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
