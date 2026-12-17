# -*- coding: utf-8 -*-
"""StructApi：角色设定结构化编辑（提示词 / 记忆书状态 / 世界书）的后端接口。

    GET  /api/struct/get?kind=prompt|worldbook|memory   → {ok, kind, char, data}
    POST /api/struct/save {kind, data}                  → {ok, ...} 或 {ok:false, error}

用户 2026-12-17：这些文件原来只能靠手写 / 导入，字段和格式是软连接；现在统一由
前端固定字段表单编辑，后端在这里校验并落盘（结构见 struct_cfg / struct_prompt /
struct_world 顶部说明）。
"""
from urllib.parse import urlparse, parse_qs

import characters
import struct_cfg
import struct_prompt
import struct_world


class StructApi:
    def _struct(self):
        p = urlparse(self.path).path
        if p == "/api/struct/get":
            q = parse_qs(urlparse(self.path).query)
            kind = (q.get("kind") or [""])[0]
            try:
                if kind == "prompt":
                    data = struct_prompt.prompt_draft()
                elif kind == "worldbook":
                    data = struct_world.worldbook_draft()
                elif kind == "memory":
                    data = struct_cfg.memory_draft()
                else:
                    return self._json({"ok": False, "error": "未知的 kind"}, 400)
                return self._json({
                    "ok": True, "kind": kind, "data": data,
                    "char": characters.display_name(),
                })
            except Exception as e:
                return self._json({"ok": False, "error": "读取失败：%s" % e})
        if p == "/api/struct/save":
            try:
                body = self._body()
            except Exception as e:
                return self._json({"ok": False, "error": "bad body: %s" % e}, 400)
            if not isinstance(body, dict):
                return self._json({"ok": False, "error": "bad body"}, 400)
            kind = str(body.get("kind") or "")
            data = body.get("data")
            try:
                if kind == "prompt":
                    res = struct_prompt.save_prompt(data)
                elif kind == "worldbook":
                    res = struct_world.save_worldbook(data)
                elif kind == "memory":
                    res = struct_cfg.save_memory(data)
                else:
                    return self._json({"ok": False, "error": "未知的 kind"}, 400)
            except Exception as e:
                return self._json({"ok": False, "error": "保存失败：%s" % e})
            return self._json(res)
        return self._json({"ok": False, "error": "not found"}, 404)
