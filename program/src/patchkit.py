# -*- coding: utf-8 -*-
"""内置 unified diff 打补丁器：给打包版（exe）打 `other/docs/patches/*.patch` 用。

为什么不直接用 git / patch.exe：便携包用户机器上不一定有 git，Windows 也没有
自带的 patch 命令。补丁是 **git diff** 生成的，格式很规矩，这里实现一个够用的版本：

    支持：diff --git / --- a/x / +++ b/x / @@ -a,b +c,d @@（可省略行数）
          新增文件（--- /dev/null）、删除文件（+++ /dev/null）
          "\\ No newline at end of file"
    不支持：二进制补丁、重命名（--find-renames 出来的 rename from/to 当删除+新增处理）

原则：
- **先全部算完再落盘**：任何一个文件对不上（上下文不匹配）就整体失败，一个文件都不改。
- 落盘用 .tmp + os.replace，尽量原子。
- 返回 {"ok", "files": [...], "failed": [{"file","reason"}], "created", "deleted"}。

对外：
    parse(text)                  → [FilePatch, ...]（只解析，不动盘）
    apply_to(root, text)         → 在 root 下应用（root 是仓库根 / 便携包根）
    apply_patches(root, patches) → 已经 parse 过的直接应用
"""
import io
import os

_BUILD = "apply"


class FilePatch(object):
    __slots__ = ("old", "new", "hunks", "create", "delete")

    def __init__(self):
        self.old = ""
        self.new = ""
        self.hunks = []          # [(old_start, old_len, new_start, new_len, [(tag, text)])]
        self.create = False
        self.delete = False


def _strip_prefix(p):
    p = p.strip()
    if p.startswith('"') and p.endswith('"'):
        p = p[1:-1]
    if p.startswith("a/") or p.startswith("b/"):
        return p[2:]
    return p


def _parse_hunk_header(line):
    """'@@ -12,7 +12,8 @@ 可选尾巴' → (old_start, old_len, new_start, new_len)"""
    import re
    m = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
    if not m:
        return None
    os_, ol = int(m.group(1)), int(m.group(2) or 1)
    ns, nl = int(m.group(3)), int(m.group(4) or 1)
    return os_, ol, ns, nl


def parse(text):
    """解析 git diff 文本 → [FilePatch]。解析失败抛 ValueError。"""
    lines = text.replace("\r\n", "\n").split("\n")
    out = []
    cur = None
    hunk = None
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]
        if ln.startswith("diff --git "):
            # diff --git a/x b/x
            parts = ln.split(" ")
            cur = FilePatch()
            if len(parts) >= 4:
                cur.old = _strip_prefix(parts[2])
                cur.new = _strip_prefix(parts[3])
            out.append(cur)
            hunk = None
        elif ln.startswith("--- "):
            if cur is None:
                cur = FilePatch()
                out.append(cur)
            p = _strip_prefix(ln[4:])
            if p == "/dev/null":
                cur.create = True
                cur.old = cur.new
            else:
                cur.old = p
        elif ln.startswith("+++ "):
            if cur is None:
                raise ValueError("补丁格式不对：+++ 前面没有 ---")
            p = _strip_prefix(ln[4:])
            if p == "/dev/null":
                cur.delete = True
            else:
                cur.new = p
        elif ln.startswith("@@"):
            h = _parse_hunk_header(ln)
            if h is None:
                raise ValueError("看不懂 hunk 头：%s" % ln[:80])
            hunk = [h[0], h[1], h[2], h[3], []]
            cur.hunks.append(hunk)
        elif ln.startswith("\\"):
            pass                                  # \ No newline at end of file
        elif hunk is not None and ln[:1] in (" ", "+", "-"):
            hunk[4].append((ln[:1], ln[1:]))
        elif ln.strip() == "":
            pass
        else:
            if hunk is not None:
                raise ValueError("补丁里有看不懂的行：%s" % ln[:80])
        i += 1
    for fp in out:
        if not fp.old and not fp.new:
            raise ValueError("补丁里有空文件条目")
    return out


def _read(path):
    try:
        with io.open(path, "rb") as f:
            text = f.read().decode("utf-8")
    except FileNotFoundError:
        return None
    # 统一按 LF 比较：git diff 永远是 LF，磁盘上可能是 CRLF（Windows 编辑器写过）
    return text.replace("\r\n", "\n")


def _apply_hunks(text, hunks, path):
    """把 hunks 依次打到 text 上；对不上抛 ValueError（带行号提示）。"""
    src = text.split("\n")
    out = []
    cursor = 0                                  # src 里已消费到的下标
    for (os_, ol, ns, nl, body) in hunks:
        old_lines = [t for tag, t in body if tag in (" ", "-")]
        new_lines = [t for tag, t in body if tag in (" ", "+")]
        start = max(0, os_ - 1)
        # 允许偏移一点点（补丁基线不完全一致的常见情况）：先试声明位置，再前后找
        pos = None
        for delta in range(0, 200):
            for cand in ((start - delta) if delta else start, start + delta):
                if cand < cursor or cand + len(old_lines) > len(src):
                    continue
                if src[cand:cand + len(old_lines)] == old_lines:
                    pos = cand
                    break
            if pos is not None:
                break
        if pos is None:
            raise ValueError("%s：第 %d 行附近的上下文对不上（补丁不是针对这个版本）"
                             % (path, os_))
        out.extend(src[cursor:pos])
        out.extend(new_lines)
        cursor = pos + len(old_lines)
    out.extend(src[cursor:])
    return "\n".join(out)


def _write_atomic(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp_patch"
    with io.open(tmp, "wb") as f:
        f.write(text.encode("utf-8"))
    os.replace(tmp, path)


def apply_patches(root, patches):
    """在 root 下应用已解析的补丁；先全部算完再落盘。"""
    root = os.path.abspath(root)
    plan = []                                   # (abs_path, new_text|None删除)
    failed = []
    created, deleted, modified = [], [], []
    for fp in patches:
        target = fp.new or fp.old
        if not target or target.startswith("/") or ".." in target.replace("\\", "/").split("/"):
            failed.append({"file": target, "reason": "路径不合法"})
            continue
        abs_p = os.path.join(root, target.replace("/", os.sep))
        old_text = _read(abs_p)
        if fp.delete:
            if old_text is None:
                failed.append({"file": target, "reason": "要删除的文件不存在"})
                continue
            plan.append((abs_p, None))
            deleted.append(target)
            continue
        if old_text is None:
            if not fp.create:
                # 补丁是改文件但本地没有：按空文件尝试（有些补丁只加行）
                old_text = ""
                created.append(target)
            else:
                old_text = ""
                created.append(target)
        try:
            new_text = _apply_hunks(old_text, fp.hunks, target)
        except ValueError as e:
            failed.append({"file": target, "reason": str(e)})
            continue
        if new_text != old_text:
            modified.append(target)
        plan.append((abs_p, new_text))
    if failed:
        return {"ok": False, "files": [], "failed": failed,
                "message": "补丁打不上：%d 个文件对不上（一个文件都没改）" % len(failed)}
    for abs_p, new_text in plan:
        if new_text is None:
            try:
                os.remove(abs_p)
            except FileNotFoundError:
                pass
        else:
            _write_atomic(abs_p, new_text)
    return {"ok": True, "files": [p for p, _ in plan], "failed": [],
            "created": created, "deleted": deleted, "modified": modified,
            "message": "打了 %d 个文件（新增 %d / 删除 %d / 修改 %d）"
                       % (len(plan), len(created), len(deleted), len(modified))}


def apply_to(root, text):
    return apply_patches(root, parse(text))
