# -*- coding: utf-8 -*-
"CharApi 的 mixin：从 main.py 拆出，方法体未改动。"

import json, os
import characters
import persona_stage
import special_cfg


class CharApi:
    """见 main.Handler；从 main 注入运行时全局。"""

    def _character_get(self):
        from main import (ASSETS_DIR)
        """GET /api/character/…：角色列表 / 立绘索引。

        立绘图片本身不走这里（返回 None，交给 translate_path 的静态分支）——
        这样 Range / 缓存 / Content-Type 都复用现成的那套。
        """
        if self.path.startswith("/api/character/avatar"):
            # 当前角色头像：角色根目录 avatar.*；没有就退回第一张立绘
            p = characters.avatar_file()
            if not p or not os.path.isfile(p):
                return self._json({"ok": False, "error": "no avatar"}, 404)
            try:
                data = open(p, "rb").read()
            except Exception as e:
                return self._json({"ok": False, "error": str(e)}, 500)
            ext = os.path.splitext(p)[1].lower()
            ctype = {".png": "image/png", ".webp": "image/webp",
                     ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                     ".bmp": "image/bmp", ".gif": "image/gif"}.get(ext, "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return True
        if self.path.startswith("/api/character/sprite/index.json"):
            # 多角色：?char=雪菜 时返回她自己的立绘索引
            _cid = ""
            try:
                from main import qs
                from urllib.parse import urlparse, parse_qs
                _q = parse_qs(urlparse(self.path).query)
                _cid = qs(_q, ("char", "c")).strip()
            except Exception:
                _cid = ""
            return self._json(characters.sprite_index(os.path.join(ASSETS_DIR, "sprites"), _cid or None))
        if self.path == "/api/character/opening":
            try:
                p = os.path.join(characters.active_dir(), "opening.json")
                if os.path.isfile(p):
                    with open(p, encoding="utf-8") as f:
                        d = json.load(f)
                    if isinstance(d, dict):
                        return self._json({"ok": True, "zh": d.get("zh", ""),
                                           "ja": d.get("ja", ""),
                                           "emotion": d.get("emotion", "calm")})
            except Exception:
                pass
            return self._json({"ok": False})
        if self.path.startswith("/api/character/list"):
            return self._json({"ok": True,
                               "active": characters.active_id(),
                               "dir": characters.root(),
                               "characters": characters.list_characters()})
        return None

    def _sprite_render(self):
        """GET /api/character/render/<套装>/<表情文件>?items=…&collar=1&clothes=1&char=…

        立绘图层合成：layer/clothes 合成器在**本地扩展包**里（公开仓库不含）。
        没有扩展包、没有可叠的层、或者这套衣服根本没有层时，直接把底图字节发回去
        （和旧静态图完全一致，所以前端无脑走这个接口也没关系）。
        """
        from main import ASSETS_DIR
        import re
        import urllib.parse as up

        try:
            _u = up.urlparse(self.path)
            rel = up.unquote(_u.path[len("/api/character/render/"):]).strip("/")
            parts = [p for p in rel.split("/") if p]
            if len(parts) != 2:
                return self._json({"ok": False, "error": "bad path"}, 400)
            outfit, base_file = parts[0], parts[1]
            q = up.parse_qs(_u.query)
            _cid = (q.get("char") or [""])[0].strip()
            _items = (q.get("items") or [""])[0]
            items = [s for s in re.split(r"[,，;|｜]", _items) if s.strip()]
            collar = (q.get("collar") or ["0"])[0] in ("1", "true", "True")
            credit = (q.get("clothes") or ["0"])[0]
            clothes = credit in ("1", "true", "True")
            char_dir = characters.dir_for(_cid or None)
            if not char_dir:
                return self._json({"ok": False, "error": "no character"}, 404)
            base_path = characters.sprite_file(
                os.path.join(ASSETS_DIR, "sprites"), outfit + "/" + base_file, _cid or None)
            if not base_path or not os.path.isfile(base_path):
                return self._json({"ok": False, "error": "no sprite"}, 404)
            data = b""
            try:
                import extra_features as _xf
                _layers = _xf.load("sprite_layers")
                if _layers is not None:
                    data = _layers.compose(char_dir, outfit, base_file, items, collar, clothes)
            except Exception:
                data = b""
            if not data:
                with open(base_path, "rb") as f:
                    data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=300")
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:
            try:
                return self._json({"ok": False, "error": str(e)}, 500)
            except Exception:
                return None

    def _after_switch(self, res):
        from main import (_set_character_sessions)
        """切换 / 新建角色之后：关系阶段跟着换人重置，并把新名字带回去"""
        if isinstance(res, dict) and res.get("ok"):
            try:
                persona_stage.reset()
            except Exception:
                pass
            try:
                # 换角色 = 换一场戏：上一场的原话 / 情绪基线都别带过来
                import scenelog
                scenelog.clear()
            except Exception:
                pass
            try:
                import emotion
                emotion.reset()          # 情绪迟滞：新角色从零建立基线
            except Exception:
                pass
            try:
                _set_character_sessions()
            except Exception:
                pass
            try:
                res["name"] = special_cfg.get_name()
                res["dir"] = characters.active_dir()
            except Exception:
                pass
        return res
