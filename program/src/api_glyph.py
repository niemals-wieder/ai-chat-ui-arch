# -*- coding: utf-8 -*-
"""GlyphApi 的 mixin：逐字字模图集接口。

    GET /api/glyph/index   JSON（格子尺寸 / 字符顺序 / 步进；按缓存规则）
    GET /api/glyph/atlas   PNG（每字一格 32×32，64 列）

图集在 <数据根>/cache/glyphs/ 下，启动时后台生成/校验（glyph_atlas.py）。
前端 wt-glyphs.js 拿这两份之后自己拼字；拼不了（缺字/参数不支持）再回退 /api/text。
"""
import json

from urllib.parse import urlparse


class GlyphApi:
    def _glyph(self):
        # 从 main 注入的运行时模块里取 applog/确保路径一致
        import glyph_atlas as GA
        p = urlparse(self.path).path
        if p == "/api/glyph/index":
            data = GA.read_index_bytes()
            if not data:
                GA.build(False)          # 首次/丢了：同步补一份
                data = GA.read_index_bytes()
            if not data:
                return self._json({"ok": False, "error": "glyph not ready"}, 503)
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if p == "/api/glyph/atlas":
            data = GA.read_atlas_bytes()
            if not data:
                GA.build(False)
                data = GA.read_atlas_bytes()
            if not data:
                return self._json({"ok": False, "error": "glyph not ready"}, 503)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        return self._json({"ok": False, "error": "not found"}, 404)
