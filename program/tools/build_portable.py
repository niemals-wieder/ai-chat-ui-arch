# -*- coding: utf-8 -*-
"""打包「绿色版」（--onedir）：启动快，分发时打包成 zip

产物：
    release/和纱_本地测试/            <-- 文件夹，双击 和纱.exe 直接跑
    release/和纱_本地测试.zip          <-- 本地测试用压缩包（不含 API key）

说明：
    · 包含 res/assets 全部素材、persona/worldbook、story_index、fewshot、char/
    · 不包含 sessions/（存档）、cache/、logs/
    · config.json 默认不进 zip（避免把 key 带出去）；打完包后写一份**脱敏**的到本地运行目录
    · 2026-12-01 用户反馈「API key 被打包进去了」后加的两道闸：
        sanitize_tree(OUTDIR) 清空 model.json/director.json/config.json 里的密钥 +
        抹掉记忆书关系摘要；再用 scan_tree / scan_zip 扫「像密钥」的字符串，扫到就中止。
"""
import io
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

# 控制台是 GBK 时，脚本里那几个 ✗/→ 字符会把 print 打崩（构建到一半崩过）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # program/
SRC = os.path.join(BASE, "src")
RES = os.path.join(BASE, "res")
APP = os.path.join(BASE, "build_env")
UI2 = os.path.join(BASE, "ui2")
# 产物名：和纱_<版本号>_<时间戳>（版本号取 src/version.py，时间戳带时分秒）
def _read_version():
    try:
        t = io.open(os.path.join(SRC, "version.py"), encoding="utf-8").read()
        m = re.search(r'VERSION\s*=\s*["\']([^"\']+)["\']', t)
        return m.group(1) if m else "dev"
    except Exception:
        return "dev"


_VER = _read_version()
_STAMP = time.strftime("%Y-%m-%d_%H-%M-%S")
OUTNAME = "和纱_%s_%s" % (_VER, _STAMP)
OUTDIR = os.path.join(os.path.dirname(BASE), "release", OUTNAME)
ZIP = os.path.join(os.path.dirname(BASE), "release", OUTNAME + ".zip")
PY = os.path.join(APP, "venv", "Scripts", "python.exe")
NAME = "和纱"

# ---------- 1. 生成 ui2（含全部素材） ----------
shutil.rmtree(UI2, ignore_errors=True)
os.makedirs(UI2, exist_ok=True)
for f in os.listdir(os.path.join(SRC, "ui")):
    shutil.copy2(os.path.join(SRC, "ui", f), os.path.join(UI2, f))
shutil.copytree(os.path.join(RES, "assets"), os.path.join(UI2, "assets"), dirs_exist_ok=True)
# 运行时生成的字模缓存不进包
shutil.rmtree(os.path.join(UI2, "assets", "ui", "text_cache"), ignore_errors=True)
# CG 导入记录里写着本机绝对路径，属于使用记录，不进包
for _junk in (os.path.join(UI2, "assets", "cg", "import_state.json"),):
    try:
        if os.path.isfile(_junk):
            os.remove(_junk)
    except Exception:
        pass
print("  ui2 生成完毕（含素材）")

# ---------- 2. 刷新版本号 ----------
p = os.path.join(UI2, "index.html")
s = io.open(p, encoding="utf-8").read()
v = time.strftime("%m%d%H%M%S")
for name in ("opt.css", "opt.js", "uitext.js", "menubar.css", "menubar.js",
             "screens.css", "screens.js", "game450.css", "savetabs.js"):
    s = re.sub(re.escape(name) + r"\?v=[^\"']+", name + "?v=" + v, s)
io.open(p, "w", encoding="utf-8").write(s)
print("  版本 %s" % v)

# ---------- 3. 同步源码与数据 ----------
DATA = ("story_index.json", "story_index.json.gz", "fewshot.json")
DATA_DIRS = ("persona", "worldbook")
for _f in os.listdir(SRC):
    if _f.endswith(".py") or _f in DATA:
        shutil.copy2(os.path.join(SRC, _f), os.path.join(APP, _f))
for _d in DATA_DIRS:
    _s = os.path.join(SRC, _d)
    if os.path.isdir(_s):
        shutil.copytree(_s, os.path.join(APP, _d), dirs_exist_ok=True)

# ---------- 4. 打包 onedir ----------
shutil.rmtree(os.path.join(APP, "ui2"), ignore_errors=True)
shutil.copytree(UI2, os.path.join(APP, "ui2"))
data_args = ["--add-data", "ui2;ui2", "--add-data", "assets;assets",
             "--add-data", "persona;persona", "--add-data", "worldbook;worldbook"]
for extra in ("story_index.json.gz", "story_index.json"):
    if os.path.exists(os.path.join(APP, extra)):
        data_args += ["--add-data", extra + ";."]
args = [PY, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
        "--name", NAME, "--icon", os.path.join("ui2", "assets", "wa2.ico")] + data_args + [
        "--collect-all", "webview", "--collect-all", "PIL",
        "--collect-submodules", "PIL", "--hidden-import", "clr_loader",
        "--hidden-import", "fontTools", "--hidden-import", "tts_client",
        "--hidden-import", "applog", "--hidden-import", "main", "launcher.py"]
r = subprocess.run(args, cwd=APP, capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
built = os.path.join(APP, "dist", NAME, NAME + ".exe")
ok = os.path.exists(built)
print("  onedir 打包 %s" % ("成功" if ok else "失败"))
if not ok:
    print((r.stdout or "")[-1600:])
    print((r.stderr or "")[-1000:])
    sys.exit(1)

# ---------- 5. 复制产物 + 运行时文件（不含存档） ----------
shutil.rmtree(OUTDIR, ignore_errors=True)
shutil.copytree(os.path.join(APP, "dist", NAME), OUTDIR)

# 5a0. 剧情索引 / 事件 CG / few-shot 属于可分发范围外的内容，产物里去掉
for _root, _dirs, _files in os.walk(OUTDIR):
    for _f in _files:
        if _f in ("story_index.json", "story_index.json.gz", "fewshot.json"):
            try:
                os.remove(os.path.join(_root, _f))
            except Exception:
                pass
shutil.rmtree(os.path.join(OUTDIR, "_internal", "ui2", "assets", "story", "cg"),
              ignore_errors=True)

# 5a. 把**源码**也放进包：exe 由 launcher.py 启动，优先加载 <exe目录>/program/src 里的代码。
#     这样补丁（git diff）能直接打到这个目录上（updater 的 portable-src 模式 + /api/patch/apply）。
_IGN = ["__pycache__", "*.pyc",
        # 这几个是开发机上的运行时数据，不能带进包（config.json 里还有旧测试 key）
        "config.json", "config.example.json", "*.bak",
        "story_index*.json.gz", "prefs.json", "memory.json", "fewshot.json"]
for _rel in ("src", "tools"):
    _src = os.path.join(BASE, _rel)
    _dst = os.path.join(OUTDIR, "program", _rel)
    if not os.path.isdir(_src):
        continue
    _ign = list(_IGN)
    if _rel == "tools":
        # 自测脚本里本来就写着「假 key」当测试数据，扫描会当成真 key 中止打包；
        # 运行时不跑它们，补丁里要新增也能由 patchkit 建出来 —— 不打包最省事
        _ign += ["test_*.py", "归档", "build_exe.py", "import_bgm.py"]
    shutil.copytree(_src, _dst, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(*_ign))
# 开发文档不进便携包（里面是本地开发记录/路径，不是运行必需）
_ = os.path.join(OUTDIR, "other", "docs")
shutil.rmtree(_, ignore_errors=True)

# 5b. 更新能力自身模块另存一份 update_keep/：launcher 会**永远优先**用这份，
#     否则「一键更新」拉 GitHub 公开代码时会把它们覆盖掉（更新能力自己把自己冲没）。
_keep = os.path.join(OUTDIR, "update_keep")
os.makedirs(_keep, exist_ok=True)
for _f in ("updater.py", "api_update.py", "patchkit.py"):
    _p = os.path.join(SRC, _f)
    if os.path.isfile(_p):
        shutil.copy2(_p, os.path.join(_keep, _f))


def _copy_into(src, name):
    if not os.path.exists(src):
        return
    dst = os.path.join(OUTDIR, name)
    if os.path.isdir(src):
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)


# 用户数据：只带 few-shot 示例；界面偏好 / 上下文设置属于本机使用记录，不进包
pass  # fewshot 示例属于演示数据，不进包
# 素材目录里可能混着开发用的说明文件，不随包分发（内容是本机路径/进度记录）
for _junk in (os.path.join(OUTDIR, "_internal", "ui2", "assets", "cg", "整理进度.txt"),
              os.path.join(OUTDIR, "_internal", "assets", "cg", "整理进度.txt")):
    try:
        if os.path.isfile(_junk):
            os.remove(_junk)
    except Exception:
        pass


def _copy_characters(src, dst):
    """角色文件夹要带上，但**不能带存档 / 缓存 / 本地私有素材 / 备份文件**（见 pack_assets）。"""
    from pack_assets import copy_characters, load_skip
    copy_characters(src, dst, load_skip(APP))


# 便携包只带和纱一个角色（2026-12-08 用户要求：其余角色是本地数据，不打包）
PACK_CHARS = ("和纱",)
if os.path.isdir(os.path.join(APP, "characters")):
    for _cid in PACK_CHARS:
        _csrc = os.path.join(APP, "characters", _cid)
        if os.path.isdir(_csrc):
            _copy_characters(_csrc, os.path.join(OUTDIR, "characters", _cid))
            for _f in ("story_index.json", "story_index.json.gz"):
                _p = os.path.join(OUTDIR, "characters", _cid, _f)
                if os.path.isfile(_p):
                    os.remove(_p)
    print("  角色：只打包 %s" % "、".join(PACK_CHARS))

# ---------- 5b. 脱敏 + 密钥扫描（2026-12-01：key 被打包进去过） ----------
from pack_assets import sanitize_tree, scan_tree, scan_zip  # noqa: E402

touched = sanitize_tree(OUTDIR)
if touched:
    print("  已脱敏：%s" % ", ".join(touched[:12]))
else:
    print("  脱敏：没有需要清空的密钥字段")

left = scan_tree(OUTDIR)
if left:
    print("  ✗ 打包目录里仍扫到疑似密钥：")
    for rel, kind in left[:20]:
        print("    %s  [%s]" % (rel, kind))
    print("  已中止打包（请先清掉这些文件里的 key）")
    sys.exit(1)

# 空配置模板（不含密钥）
cfg = os.path.join(OUTDIR, "config.example.json")
if not os.path.exists(cfg):
    with open(cfg, "w", encoding="utf-8") as f:
        f.write('{\n  "base_url": "https://api.deepseek.com",\n'
                '  "api_key": "",\n  "model": "deepseek-flash"\n}\n')

size_dir = sum(os.path.getsize(os.path.join(dp, f))
               for dp, _d, fs in os.walk(OUTDIR) for f in fs)
print("  目录 %.1f MB" % (size_dir / 1024 / 1024))

# ---------- 6. 打 zip（不含 config.json / 备份文件，避免带出 key） ----------
from pack_assets import _is_backup  # noqa: E402

if os.path.exists(ZIP):
    os.remove(ZIP)
with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for dp, _d, fs in os.walk(OUTDIR):
        for f in fs:
            if f == "config.json":
                continue
            if _is_backup(f):
                continue
            if "/sessions/" in os.path.join(dp, f).replace("\\", "/") + "/":
                continue
            full = os.path.join(dp, f)
            rel = os.path.join(OUTNAME, os.path.relpath(full, OUTDIR))
            z.write(full, rel)
print("  zip %.1f MB → %s" % (os.path.getsize(ZIP) / 1024 / 1024, ZIP))

# zip 打完再扫一遍（防漏：比如某个 json 藏在别的目录里）
zleft = scan_zip(ZIP)
if zleft:
    print("  ✗ zip 里扫到疑似密钥，已删除该 zip：")
    for rel, kind in zleft[:20]:
        print("    %s  [%s]" % (rel, kind))
    os.remove(ZIP)
    sys.exit(1)

# ---------- 7. 本地运行：放一份**脱敏**配置到运行目录（不进 zip） ----------
cfg_src = os.path.join(APP, "config.json")
if os.path.exists(cfg_src):
    try:
        import json as _json
        with open(cfg_src, encoding="utf-8-sig") as f:
            _cfg = _json.load(f)
        from pack_assets import _blank_secrets
        _blank_secrets(_cfg)
        with open(os.path.join(OUTDIR, "config.json"), "w", encoding="utf-8") as f:
            _json.dump(_cfg, f, ensure_ascii=False, indent=1)
        print("  运行目录的 config.json 已脱敏（key 为空；本地跑请用环境变量 WA2_API_KEY）")
    except Exception as e:
        print("  配置脱敏失败（未复制 config.json）：%s" % e)

# ---------- 8. 清理 ----------
for d in ("build", "dist"):
    shutil.rmtree(os.path.join(APP, d), ignore_errors=True)
for f in os.listdir(APP):
    if f.endswith(".spec"):
        os.remove(os.path.join(APP, f))
shutil.rmtree(UI2, ignore_errors=True)
print("  清理完成")
