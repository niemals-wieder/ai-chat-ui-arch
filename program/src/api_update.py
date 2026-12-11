# -*- coding: utf-8 -*-
"""更新检查 / 一键更新 / 打开链接（从 main.py 拆出的 mixin）。

- GET  /api/update         查 GitHub 上的 version.json，判断有没有比本机新的版本
- GET  /api/update?force=1 「检查更新」菜单用：绕过「提示过就不再提示」的策略
- POST /api/update/apply   一键更新：git 仓库走 fetch+reset，zip 安装走整份快照下载
                           打包版（exe）直接拒绝——代码冻在 exe 里，只能整包替换
- POST /api/update/ack     右键「忽略这个版本」：这个版本别再提醒
- GET  /api/update/status  一键更新的进度（前端轮询）
- GET  /api/open_url?url=  用系统浏览器打开链接（只允许 http/https）

提醒策略（2026-11-22 加，2026-12-02 改）：`main.py` 的 `webview.start(private_mode=True)`
每次启动都是全新的 WebView2 数据目录，localStorage 存不住 —— 所以「看过没有」只能记后端
（数据根的 `update_seen.json`）。

- **打包版（exe，代码冻在 exe 里、不能自动更新）**：没换新包就一直提醒——每次启动都弹，
  只有右键「忽略这个版本」（ack）才停。2026-12-02 用户反馈：点了「打开下载页」却没下载，
  第二次打开就不提示了（提示被 ack 吃掉），所以打包版的「打开下载页」不再写 ack。
- **源码安装（能一键更新）**：同一版本看过后隔 REMIND_DAYS 天再提醒，避免每次开都烦。
"""

import io
import json
import os
import re
import time
import urllib.request
import webbrowser

import datadir
import version as _ver
import updater

REMIND_DAYS = 3          # 同一版本「看到过但没点」时隔几天再提醒（改这个 = 改行为）
SEEN_FILE = "update_seen.json"
_STATE = {"portable_url": ""}   # 最近一次查到的便携包下载地址（version.json 的 portable_url）


# ---------------------------------------------------------------- 更新日志
_LOG_NAME = re.compile(r"^更新日志_(\d{4})-(\d{2})-(\d{2})(?:_(\d{2})-(\d{2})-(\d{2}))?\.md$")


def _docs_dir():
    """仓库里的 other/docs（更新覆盖代码/文档后，这里就是 GitHub 上那一份）。"""
    here = os.path.dirname(os.path.abspath(__file__))          # program/src
    cands = [
        os.path.join(os.path.dirname(os.path.dirname(here)), "other", "docs"),  # 仓库根
        os.path.join(os.path.dirname(here), "..", "other", "docs"),             # 打包版兜底
        os.path.join(datadir.root(), "..", "other", "docs"),
    ]
    for d in cands:
        d = os.path.normpath(d)
        if os.path.isdir(d):
            return d
    return ""


def pick_changelogs(docs_dir, from_v, to_v, max_total=400000):
    """挑出 from_v（不含之前）到 to_v 之间安装的「更新日志_*.md」。

    版本号只有日期（YYYY-MM-DD.N），所以按文件名日期筛：from 的日期 <= 日志日期 <= to 的日期。
    安装跨了多个版本时，这里会返回多份日志（前端一次全部弹出）。
    """
    out = []
    if not docs_dir or not os.path.isdir(docs_dir):
        return out
    fk = _ver.ver_key(from_v) if from_v else (0, 0, 0, 0)
    tk = _ver.ver_key(to_v) if to_v else (0, 0, 0, 0)
    fd = tuple(fk[:3])
    td = tuple(tk[:3])
    try:
        names = sorted(os.listdir(docs_dir))
    except Exception:
        return out
    for fn in names:
        m = _LOG_NAME.match(fn)
        if not m:
            continue
        d = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if fd != (0, 0, 0) and d < fd:
            continue
        if td != (0, 0, 0) and d > td:
            continue
        p = os.path.join(docs_dir, fn)
        try:
            if os.path.getsize(p) > max_total:
                continue
            with io.open(p, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except Exception:
            continue
        title = fn[:-3]
        for ln in text.splitlines():
            if ln.startswith("# "):
                title = ln[2:].strip()
                break
        tm = "%s:%s:%s" % (m.group(4) or "00", m.group(5) or "00", m.group(6) or "00")
        out.append({"file": fn, "date": "%04d-%02d-%02d" % d, "time": tm,
                    "title": title, "text": text, "size": len(text)})
    out.sort(key=lambda e: (e["date"], e["time"], e["file"]))
    total, capped = 0, []
    for e in out:
        if total + e["size"] > max_total:
            break
        total += e["size"]
        capped.append(e)
    return capped


# ---------------------------------------------------------------- 提示记录
def _seen_path():
    return os.path.join(datadir.root(), SEEN_FILE)


def _read_seen():
    try:
        with io.open(_seen_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write_seen(d):
    try:
        p = _seen_path()
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        with io.open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass            # 记不住不影响用，别把更新检查搞崩


class UpdateApi:
    """见 main.Handler。"""

    def _update_check(self):
        """查远端版本；拿不到就当“无更新”，绝不影响启动。"""
        info = {
            "ok": True,
            "current": _ver.VERSION,
            "latest": _ver.VERSION,
            "newer": False,
            "should_show": False,
            "auto": False,
            "mode": "",
            "portable": False,
            "hint": "",
            "url": _ver.PATCH_URL,
            "notes": "",
        }
        try:
            st = updater.detect()
            info["auto"] = bool(st.get("can_auto"))
            info["mode"] = st.get("mode") or ""
            info["portable"] = info["mode"] == "portable"
            info["hint"] = st.get("git_detail") or ""
        except Exception as e:
            info["auto_error"] = str(e)[:120]
        url = os.environ.get("WA2_UPDATE_URL") or _ver.RAW_VERSION_URL
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "WA2-Kazusa-Bot"})
            with urllib.request.urlopen(req, timeout=6) as r:
                # utf-8-sig：version.json 被记事本存过就会带 BOM（实测踩过）
                d = json.loads(r.read().decode("utf-8-sig"))
            latest = str(d.get("version") or "").strip()
            # WA2_PORTABLE_URL：临时覆盖（本机试打包版自更新，或不想把它写进公开 version.json）
            port_url = (os.environ.get("WA2_PORTABLE_URL")
                        or str(d.get("portable_url") or "")).strip()
            _STATE["portable_url"] = port_url
            if info["portable"]:
                # 打包版有 portable_url 就能整包自更新（下载新包→退出后替换→重启）
                info["auto"] = updater.portable_supported(port_url)
                info["hint"] = ("打包版：点一下自动下载新版本，退出后替换文件并重启" if info["auto"]
                                else "打包版（exe）：version.json 没给 portable_url，只能打开下载页")
            if latest:
                info["latest"] = latest
                info["newer"] = _ver.ver_key(latest) > _ver.ver_key(_ver.VERSION)
                # 打包版优先用 portable_url（下载新压缩包的地方），源码安装用补丁页
                info["url"] = ((port_url if info["portable"] else "")
                               or d.get("url") or _ver.PATCH_URL)
                info["notes"] = str(d.get("notes") or "")[:200]
                if info["newer"]:
                    info["should_show"] = self._decide_show(latest, info["portable"])
        except Exception as e:
            info["ok"] = False
            info["error"] = "%s: %s" % (type(e).__name__, e)
        return self._json(info)

    def _decide_show(self, latest, portable=False):
        """这条提示该不该弹（并把「已经提示过」记下来）。

        新版本第一次出现 → 弹；同一版本点过 ack（右键「忽略这个版本」）→ 不弹；
        同一版本只看到没点：
          · 源码安装（能一键更新）→ 隔 REMIND_DAYS 天再弹一次，别每次开都烦；
          · **打包版（exe，不能自动更新）→ 每次启动都弹**，直到真的换了新包或者右键忽略。
            （2026-12-02 用户反馈：点了「打开下载页」但没下载，第二次打开就不提示了，
            等于提醒被吃掉——所以打包版的「打开下载页」不再算 ack。）
        `?force=1`（菜单「检查更新」）绕过策略，永远弹。
        """
        force = "force=1" in (self.path or "")
        seen = _read_seen()
        same = str(seen.get("version") or "") == latest
        acked = bool(seen.get("ack")) and same
        try:
            last = int(seen.get("notified_at") or 0)
        except Exception:
            last = 0
        now = int(time.time())
        if portable:
            due = True                      # 打包版：没更新就一直提醒
        else:
            due = (not same) or (now - last >= REMIND_DAYS * 86400)
        show = force or (due and not acked)
        if show:
            rec = {"version": latest, "notified_at": now, "ack": False}
            if force and acked:
                rec["ack"] = True     # 手动「检查更新」看一眼不算又想要提醒
            _write_seen(rec)
        return bool(show)

    def _update_ack(self):
        """用户点过提示（打开了下载页）：这一版别再提醒。"""
        try:
            body = self._body() or {}
        except Exception:
            body = {}
        v = str(body.get("version") or "").strip()
        seen = _read_seen()
        cur = str(seen.get("version") or "")
        if v and cur and v != cur:
            return self._json({"ok": True, "ignored": True})   # 别把新版本的记录盖掉
        seen.update({"version": v or cur, "ack": True, "acked_at": int(time.time())})
        _write_seen(seen)
        return self._json({"ok": True, "version": seen.get("version") or ""})

    def _patch_apply(self):
        """给 exe / 源码安装打补丁（unified diff）：POST {url} 或 {file} 或 {text}。

        - exe（带 program/src 的源码版便携包）：补丁打到包内 program/src，打完自动重启；
        - 源码安装：补丁打到仓库里的 program/src（先备份到 work_scratch/patch_backup_*）；
        - 老形态 exe（代码全在 exe 里）：直接拒绝（没有可覆盖的源码）。
        """
        try:
            body = self._body() or {}
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        url = str(body.get("url") or "").strip()
        path = str(body.get("file") or "").strip()
        text = body.get("text")
        text = text if isinstance(text, str) else ""
        try:
            if not text:
                if url:
                    from urllib.parse import urlparse
                    u = urlparse(url)
                    if u.scheme not in ("http", "https"):
                        return self._json({"ok": False, "error": "只允许 http/https 补丁地址"})
                    req = urllib.request.Request(url, headers={"User-Agent": "WA2-Kazusa-Bot"})
                    with urllib.request.urlopen(req, timeout=60) as r:
                        text = r.read().decode("utf-8-sig", "replace")
                elif path:
                    with io.open(path, encoding="utf-8-sig", errors="replace") as f:
                        text = f.read()
            if not text.strip():
                return self._json({"ok": False,
                                   "error": "没有补丁内容（给 url / file / text 三选一）"})
            res = updater.apply_patch_text(text)
            res["mode"] = "portable-src" if updater.frozen_src_mode() else "source"
            if res.get("ok") and updater.frozen_src_mode():
                # 源码版便携包：补丁已落盘，重启后生效
                updater.schedule_restart(delay=2.0, hard_exit=False)
                res["restart"] = "请关掉窗口重开（或等程序自动重启，最多几秒）"
            return self._json(res)
        except Exception as e:
            return self._json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)})

    def _update_apply(self):
        """一键更新：后台跑，前端用 /api/update/status 轮询。

        源码安装：git / zip 覆盖代码；
        打包版：整包自更新（下载新 zip → 解压 → 退出后批处理替换 → 重启）。
        """
        try:
            st = updater.detect()
            if st.get("mode") == "portable":
                p = updater.apply_portable(_STATE.get("portable_url") or "")
                return self._json({"ok": True, "started": True, "mode": "portable",
                                   "portable": True, "progress": p})
            if not st.get("can_auto"):
                detail = st.get("git_detail") or "无法自动更新"
                return self._json({"ok": False, "portable": False, "error": detail})
            p = updater.apply()
            return self._json({"ok": True, "started": True,
                               "mode": st.get("mode"), "progress": p})
        except Exception as e:
            return self._json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)})

    def _update_status(self):
        return self._json({"ok": True, "progress": updater.progress()})

    def _version_info(self):
        """本机版本号：菜单栏角标 / 版本显示用（更新后重开即新版本）。"""
        return self._json({"ok": True, "version": _ver.VERSION, "repo": _ver.REPO})

    def _update_changelog(self):
        """更新完成后弹窗用：返回 from→to 之间安装的所有「更新日志」正文。"""
        from urllib.parse import urlparse, parse_qs
        try:
            q = parse_qs(urlparse(self.path).query)
            from_v = (q.get("from") or [""])[0].strip()
            to_v = (q.get("to") or [""])[0].strip()
            docs = _docs_dir()
            entries = pick_changelogs(docs, from_v, to_v)
            return self._json({"ok": True, "from": from_v, "to": to_v,
                               "entries": entries, "docs": docs})
        except Exception as e:
            return self._json({"ok": False, "error": str(e), "entries": []})

    def _open_url(self):
        """用系统默认浏览器打开（只放行 http/https，避免被当成执行器）。"""
        from urllib.parse import urlparse, parse_qs
        import main

        q = parse_qs(urlparse(self.path).query)
        url = (main.qs(q, ("url",)) or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return self._json({"ok": False, "error": "只允许 http/https"})
        try:
            webbrowser.open(url)
            return self._json({"ok": True, "url": url})
        except Exception as e:
            return self._json({"ok": False, "error": str(e)})
