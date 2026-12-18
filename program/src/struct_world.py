# -*- coding: utf-8 -*-
"""世界书结构化读写（从 struct_cfg 拆出，保持 400 行以内）。

    worldbook/worldbook.json
    {name, version, scan_depth, max_entries, max_chars, entries:[{name, keywords[],
     content, priority, period, case_sensitive}]}

界面（ui/sp-edit.js）按固定字段编辑；只有命中关键词才会注入。
"""
import os
import re

from struct_cfg import char_dir, worldbook_path, _read_json, _write_json

MAX_WB_ENTRIES = 200
MAX_WB_CHARS = 5000
MAX_WB_KEYWORDS = 50


# ------------------------------------------------------------------ 世界书

def _wb_defaults():
    return {"name": "", "version": 1, "scan_depth": 8, "max_entries": 4,
            "max_chars": 1200, "entries": []}


def _norm_entry(e, i):
    e = e if isinstance(e, dict) else {}
    kws = e.get("keywords")
    if isinstance(kws, str):
        kws = re.split(r"[,，、;；\r\n]+", kws)
    if not isinstance(kws, list):
        kws = []
    period = str(e.get("period") or "all").strip().lower()
    if period not in ("all", "ic", "cc", "coda"):
        period = "all"
    try:
        pv = e.get("priority")
        pri = int(pv) if pv not in (None, "") else 80
    except Exception:
        pri = 80
    cs = e.get("case_sensitive")
    if isinstance(cs, str):
        # JSON 里写成 "false" 时 bool("false") 是 True；按常见字符串解析
        cs = cs.strip().lower() not in ("", "0", "false", "no", "off", "否")
    else:
        cs = bool(cs)
    return {
        "name": str(e.get("name") or "").strip(),
        "keywords": [str(k).strip() for k in kws if str(k).strip()],
        "content": str(e.get("content") or "").strip(),
        "priority": pri,
        "period": period,
        "case_sensitive": cs,
    }


def worldbook_draft():
    p = worldbook_path()
    d = _read_json(p) if os.path.isfile(p) else None
    broken = os.path.isfile(p) and not isinstance(d, dict)
    if not isinstance(d, dict):
        d = _wb_defaults()
    entries = []
    for i, e in enumerate(d.get("entries") or []):
        entries.append(_norm_entry(e, i))
    return {
        "name": str(d.get("name") or ""),
        "scan_depth": int(d.get("scan_depth") or 8),
        "max_entries": int(d.get("max_entries") or 4),
        "max_chars": int(d.get("max_chars") or 1200),
        "entries": entries,
        "broken": bool(broken),
        "has_file": os.path.isfile(p),
    }


def save_worldbook(data):
    if not isinstance(data, dict):
        return {"ok": False, "error": "数据格式不对"}

    def _int(v, lo, hi, label, dflt):
        try:
            n = int(v)
        except Exception:
            return None, "%s 必须是数字" % label
        if n < lo or n > hi:
            return None, "%s 超出范围（%d~%d）" % (label, lo, hi)
        return n, ""

    name = str(data.get("name") or "").strip()
    if len(name) > 100:
        return {"ok": False, "error": "世界书名称太长（上限 100 字）"}
    scan, err = _int(data.get("scan_depth"), 1, 40, "扫描深度", 8)
    if err:
        return {"ok": False, "error": err}
    mx, err = _int(data.get("max_entries"), 1, 50, "最多注入条数", 4)
    if err:
        return {"ok": False, "error": err}
    mc, err = _int(data.get("max_chars"), 100, 20000, "最多注入字数", 1200)
    if err:
        return {"ok": False, "error": err}
    arr = data.get("entries")
    if arr is None:
        arr = []
    if not isinstance(arr, list):
        return {"ok": False, "error": "条目列表格式不对"}
    if len(arr) > MAX_WB_ENTRIES:
        return {"ok": False, "error": "世界书条目最多 %d 条" % MAX_WB_ENTRIES}
    entries, seen = [], set()
    for i, e in enumerate(arr, 1):
        c = _norm_entry(e, i)
        if not c["name"]:
            return {"ok": False, "error": "第 %d 条缺少名称" % i}
        if c["name"] in seen:
            return {"ok": False, "error": "条目名称重复：%s" % c["name"]}
        seen.add(c["name"])
        if not c["keywords"]:
            return {"ok": False, "error": "第 %d 条缺少触发关键词" % i}
        if len(c["keywords"]) > MAX_WB_KEYWORDS:
            return {"ok": False, "error": "第 %d 条关键词太多（上限 %d 个）" % (i, MAX_WB_KEYWORDS)}
        if not c["content"]:
            return {"ok": False, "error": "第 %d 条缺少内容" % i}
        if len(c["content"]) > MAX_WB_CHARS:
            return {"ok": False, "error": "第 %d 条内容太长（上限 %d 字）" % (i, MAX_WB_CHARS)}
        if c["priority"] < 0 or c["priority"] > 100:
            return {"ok": False, "error": "第 %d 条优先级要在 0~100 之间" % i}
        entries.append(c)
    if not char_dir():
        return {"ok": False, "error": "还没有当前角色"}
    p = worldbook_path()
    old = _read_json(p) if os.path.isfile(p) else None
    if os.path.isfile(p) and not isinstance(old, dict):
        # 旧文件坏了（手工编辑多一行之类）：覆盖前先留一份现场，别让用户没处查
        try:
            import shutil
            import time
            shutil.copyfile(p, p + ".damaged-" + time.strftime("%Y%m%d-%H%M%S"))
        except Exception:
            pass
    out = {
        "name": name,
        "version": int(old.get("version") or 1) if isinstance(old, dict) else 1,
        "scan_depth": scan,
        "max_entries": mx,
        "max_chars": mc,
        "entries": entries,
    }
    _write_json(p, out)
    return {"ok": True, "kind": "worldbook", "entries": len(entries)}
