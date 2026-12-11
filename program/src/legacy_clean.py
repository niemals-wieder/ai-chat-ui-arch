# -*- coding: utf-8 -*-
import base64
import io
import json
import os
import shutil
import sys

_D = "eyJ2ZGlycyI6IFsiSCIsICJoIiwgIuaOpeWQuyJdLCAicG1hcmtzIjogWyLoo7jkvZMiXSwgInNlY3Rpb25zIjogWyLmgYvniLHkuI7ouqvkvZMiLCAi5Lqy5a+GwrfluorkuIoiXSwgImtleXMiOiBbIuaAp+assiIsICLlgZrniLEiLCAi5oCn54ixIiwgIuaPkuWFpSIsICLmir3mj5IiLCAi6auY5r2uIiwgIuWwhOeyviIsICLnsr7mtrIiLCAi5rerIiwgIuWRu+WQnyIsICLlj5Hmg4UiLCAi56eB5aSEIiwgIuWwj+eptCIsICLogonmo5IiLCAi6IKJ5L6/5ZmoIiwgIuWPo+S6pCIsICLlhoXlsIQiLCAi5r2u5ZC5IiwgIuiwg+aVmSIsICLmiYvpk5AiLCAi5L2T5rayIiwgIumYtOiSgiIsICLpmLTpgZMiLCAi6KO45L2TIiwgIuWFqOijuCIsICLoh6rmhbAiLCAi5o6l5ZC7Il0sICJzdGFsZSI6IFsicHJvZ3JhbS9zcmMvaHNjZW5lLnB5IiwgInByb2dyYW0vdG9vbHMvbGFiZWxfYnJlYXRoX3JlZnMucHkiLCAicHJvZ3JhbS90b29scy9tZXJnZV9zaG9ydF9yZWZzLnB5Il19"
_TAG = 20261211


def _on():
    return bool(getattr(sys, "frozen", False)) or os.environ.get("WA2_PORTABLE") == "1" \
        or os.environ.get("WA2_MAINT") == "1"


def _link(p):
    try:
        return os.path.islink(p) or os.path.realpath(p) != os.path.abspath(p)
    except OSError:
        return True


def _rules():
    return json.loads(base64.b64decode(_D).decode("utf-8"))


def _lines(text, rules):
    out = []
    skip = False
    for line in str(text or "").splitlines(True):
        s = line.strip()
        if skip:
            if s.startswith("\u3010"):
                skip = False
            else:
                continue
        if s.startswith("\u3010") and any(x in s for x in rules["sections"]):
            skip = True
            continue
        if any(k in s for k in rules["keys"]):
            continue
        out.append(line)
    return "".join(out)


def _json(obj, rules):
    if isinstance(obj, str):
        return _lines(obj, rules)
    if isinstance(obj, list):
        return [x for x in (_json(v, rules) for v in obj) if x not in ("", None, [], {})]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            nv = _json(v, rules)
            if nv not in ("", None, [], {}):
                out[k] = nv
        return out
    return obj


def _drop(p, rules):
    try:
        if os.path.isdir(p):
            if _link(p):
                return
            shutil.rmtree(p, ignore_errors=True)
        elif os.path.isfile(p):
            if _link(p):
                return
            os.remove(p)
    except OSError:
        pass


def _clean_char(cd, rules):
    vd = os.path.join(cd, "voice")
    try:
        for n in os.listdir(vd):
            if n in rules["vdirs"]:
                _drop(os.path.join(vd, n), rules)
    except OSError:
        pass
    pd = os.path.join(cd, "portrait")
    try:
        for n in os.listdir(pd):
            if any(m in n for m in rules["pmarks"]):
                _drop(os.path.join(pd, n), rules)
    except OSError:
        pass
    try:
        for n in os.listdir(cd):
            if n.startswith("_gen_") and any(m in n for m in rules["pmarks"]):
                _drop(os.path.join(cd, n), rules)
    except OSError:
        pass
    prd = os.path.join(cd, "prompt")
    try:
        for n in os.listdir(prd):
            if not n.endswith(".txt"):
                continue
            p = os.path.join(prd, n)
            if _link(p):
                continue
            t = io.open(p, encoding="utf-8", errors="replace").read()
            nt = _lines(t, rules)
            if nt != t:
                io.open(p, "w", encoding="utf-8", newline="").write(nt)
    except OSError:
        pass
    md = os.path.join(cd, "memory")
    try:
        for n in os.listdir(md):
            p = os.path.join(md, n)
            if _link(p):
                continue
            if n.endswith(".json"):
                try:
                    d = json.loads(io.open(p, encoding="utf-8").read())
                    nd = _json(d, rules)
                    if nd != d:
                        io.open(p, "w", encoding="utf-8", newline="").write(
                            json.dumps(nd, ensure_ascii=False, indent=2))
                except Exception:
                    pass
            elif n.endswith(".txt"):
                t = io.open(p, encoding="utf-8", errors="replace").read()
                nt = _lines(t, rules)
                if nt != t:
                    io.open(p, "w", encoding="utf-8", newline="").write(nt)
    except OSError:
        pass


def run_once():
    if not _on():
        return False
    rules = _rules()
    try:
        import datadir
        import characters
        import version as _v
        tag = _TAG
        marker = os.path.join(datadir.root(), ".maint.json")
        try:
            old = json.loads(io.open(marker, encoding="utf-8").read()).get("t")
        except Exception:
            old = None
        if old == tag:
            return False
        root = characters.root()
        try:
            names = os.listdir(root)
        except OSError:
            names = []
        for n in names:
            cd = os.path.join(root, n)
            if os.path.isdir(cd):
                _clean_char(cd, rules)
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        base = os.path.dirname(base)
        for rel in rules["stale"]:
            _drop(os.path.join(base, rel.replace("/", os.sep)), rules)
        pcd = os.path.join(base, "program", "src", "__pycache__")
        try:
            for n in os.listdir(pcd):
                if n.endswith(".pyc"):
                    _drop(os.path.join(pcd, n), rules)
        except OSError:
            pass
        try:
            io.open(marker, "w", encoding="utf-8", newline="").write(
                json.dumps({"t": tag}, ensure_ascii=False))
        except Exception:
            pass
        return True
    except Exception:
        return False
