# -*- coding: utf-8 -*-
"""P0：导入剧本（固定式隐藏存档）的接口。

    GET /api/story/list          已导入的剧本列表
    GET /api/story/load?id=…     取一部剧本的 messages（前端交给剧情重演引擎从头放）

剧本本身由 `tools/story_works.py` 从本机解包目录转成 `<data>/story/<id>.json`（本机数据，不入库）。
"""
import urllib.parse

import story_play


class StoryApi:
    def _story_list(self):
        try:
            return self._json({"ok": True, "items": story_play.list_stories()})
        except Exception as e:
            return self._json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)})

    def _story_load(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        sid = (q.get("id") or [""])[0]
        try:
            d = story_play.load_story(sid)
        except Exception as e:
            return self._json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)})
        # 进剧本时后台预热有语音模型的角色（和纱/雪菜）的常驻进程：
        # 之前是播到第一句台词才在合成锁里加载模型（30~60 秒），前端等不到就整段没声。
        # 用户看开头旁白的时候先把进程拉起来，播到台词时通常已经就绪。
        try:
            cids = sorted({str(m.get("cid") or "") for m in (d.get("messages") or [])
                           if m.get("cid")})
            if cids:
                import threading
                import tts_client
                threading.Thread(target=tts_client.warm, args=(cids,),
                                 daemon=True, name="tts-warm-story").start()
        except Exception:
            pass
        return self._json(d)
