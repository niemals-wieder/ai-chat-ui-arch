# -*- coding: utf-8 -*-
"""StoryDbgApi：电子小说逐句匹配调试面板的后端接口。

    GET  /api/storydbg/list       每篇剧本的槽号（100 递减）/ 进度 / 已改句数 / 是否固定
    GET  /api/storydbg/get?s=id   某篇的全部逐句覆盖
    GET  /api/storydbg/sprites    解包立绘池（assets/story/sprite/*.webp）
    GET  /api/storydbg/refs       参考音频（characters/<角色>/voice/<情绪>/*.wav）
    GET  /api/storydbg/ref_audio?g=&f=  试听一段参考音频
    POST /api/storydbg/update     {story,line,patch}  逐句改一处（自动保存）
    POST /api/storydbg/progress   {story,line}        当前进度
    POST /api/storydbg/finalize   {story,on}          固定 / 解锁
"""
import json
import os

from urllib.parse import urlparse, parse_qs

import story_dbg as SD


class StoryDbgApi:
    def _storydbg(self):
        p = urlparse(self.path).path
        q = parse_qs(urlparse(self.path).query)
        if p == "/api/storydbg/list":
            return self._json({"ok": True, "stories": SD.list_state()})
        if p == "/api/storydbg/get":
            sid = (q.get("s") or q.get("story") or [""])[0]
            if not sid:
                return self._json({"ok": False, "error": "no story"}, 400)
            st = SD.load(sid)
            st["ok"] = True
            st["slot"] = SD.slot_map().get(str(sid))
            st["ref_groups"] = SD.ref_groups("")[1]
            st["char"] = SD.ref_groups("")[0]
            return self._json(st)
        if p == "/api/storydbg/sprites":
            return self._json({"ok": True, "sprites": SD.sprite_files(),
                               "dims": SD.sprite_dims()})
        if p == "/api/storydbg/refs":
            char = (q.get("char") or [""])[0]
            name, groups = SD.ref_groups(char)
            return self._json({"ok": True, "char": name, "groups": groups})
        if p == "/api/storydbg/ref_audio":
            g = (q.get("g") or [""])[0]
            f = (q.get("f") or [""])[0]
            char = (q.get("char") or [""])[0]
            path, _txt = SD.resolve_ref(g + "/" + f, char)
            if not path:
                return self._json({"ok": False, "error": "no ref"}, 404)
            try:
                data = open(path, "rb").read()
            except Exception as e:
                return self._json({"ok": False, "error": str(e)}, 500)
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if p == "/api/storydbg/voice":
            # POST 原始 WAV：固定到 story/<id>.json 的这一句，之后回放不再走 TTS
            if str(getattr(self, "command", "") or "").upper() != "POST":
                return self._json({"ok": False, "error": "POST only"}, 405)
            sid = (q.get("s") or q.get("story") or [""])[0]
            line = (q.get("line") or ["0"])[0]
            try:
                n = int(self.headers.get("Content-Length", 0) or 0)
                if n <= 0:
                    return self._json({"ok": False, "error": "空语音"}, 400)
                if n > 20 * 1024 * 1024:
                    return self._json({"ok": False, "error": "语音太大"}, 413)
                data = self.rfile.read(n)
            except Exception as e:
                return self._json({"ok": False, "error": str(e)}, 400)
            return self._json(SD.save_fixed_audio(sid, line, data))
        if p == "/api/storydbg/update":
            d = self._body() or {}
            sid = str(d.get("story") or "")
            if not sid:
                return self._json({"ok": False, "error": "no story"}, 400)
            patch = d.get("patch") or {}
            patch = {k: v for k, v in patch.items() if k in SD.FIELDS}
            return self._json(SD.update(sid, d.get("line"), patch))
        if p == "/api/storydbg/progress":
            d = self._body() or {}
            return self._json(SD.progress(str(d.get("story") or ""), d.get("line")))
        if p == "/api/storydbg/finalize":
            d = self._body() or {}
            return self._json(SD.finalize(str(d.get("story") or ""), bool(d.get("on", True))))
        return self._json({"ok": False, "error": "not found"}, 404)
