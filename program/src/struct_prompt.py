# -*- coding: utf-8 -*-
"""提示词分层读写（从 struct_cfg 拆出，保持 400 行以内）。

    prompt/base.txt          基础人设（必填）
    prompt/style.txt         说话风格摘句（可选）
    prompt/persona_ic/cc/coda.txt  时期补丁（可选）
    prompt/stageN.txt        旧的分阶段提示词；用户保存 memory/stages.json 后由
                             struct_cfg 的状态层接管，这里不再读。

界面（ui/sp-edit.js）按固定字段编辑；字段校验在本文件。
"""
import os
import re

from struct_cfg import (char_dir, prompt_dir, load_stages,
                        _read_text, _write_text, _write_or_remove)

MAX_BASE = 30000
MAX_STYLE = 12000
MAX_PERIOD = 12000


# ------------------------------------------------------------------ 提示词

def _read_first(names):
    for n in names:
        t = _read_text(os.path.join(prompt_dir(), n))
        if t:
            return t
    return ""


def prompt_draft():
    has_base = os.path.isfile(os.path.join(prompt_dir(), "base.txt"))
    if has_base:
        base = _read_text(os.path.join(prompt_dir(), "base.txt"))
    else:
        base = _read_first(("persona_core.txt", "persona.txt"))
    stage_files = sorted(
        int(m.group(1)) for m in (re.match(r"^stage(\d+)\.txt$", fn)
                                  for fn in (os.listdir(prompt_dir()) if os.path.isdir(prompt_dir()) else []))
        if m)
    return {
        "base": base,
        "style": _read_text(os.path.join(prompt_dir(), "style.txt")),
        "periods": {p: _read_text(os.path.join(prompt_dir(), "persona_%s.txt" % p))
                    for p in ("ic", "cc", "coda")},
        "has_base": has_base,
        "legacy_stage_files": stage_files,
        "has_stages": load_stages() is not None,
    }


def save_prompt(data):
    if not isinstance(data, dict):
        return {"ok": False, "error": "数据格式不对"}
    base = str(data.get("base") or "").strip()
    if not base:
        return {"ok": False, "error": "基础人设不能为空"}
    if len(base) > MAX_BASE:
        return {"ok": False, "error": "基础人设太长（上限 %d 字）" % MAX_BASE}
    style = str(data.get("style") or "").strip()
    if len(style) > MAX_STYLE:
        return {"ok": False, "error": "风格摘句太长（上限 %d 字）" % MAX_STYLE}
    periods = data.get("periods") if isinstance(data.get("periods"), dict) else {}
    out_periods = {}
    for p in ("ic", "cc", "coda"):
        t = str(periods.get(p) or "").strip()
        if len(t) > MAX_PERIOD:
            return {"ok": False, "error": "时期 %s 的补丁太长（上限 %d 字）" % (p, MAX_PERIOD)}
        out_periods[p] = t
    if not char_dir():
        return {"ok": False, "error": "还没有当前角色"}
    _write_text(os.path.join(prompt_dir(), "base.txt"), base)
    _write_or_remove(os.path.join(prompt_dir(), "style.txt"), style)
    for p, t in out_periods.items():
        _write_or_remove(os.path.join(prompt_dir(), "persona_%s.txt" % p), t)
    return {"ok": True, "kind": "prompt"}
