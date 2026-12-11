# -*- coding: utf-8 -*-
"""语音合成客户端

程序启动时拉起 GPT-SoVITS 的 API 服务（用它的独立 python 运行时），
之后每次合成走本地 HTTP 请求。

若 GPT-SoVITS 目录或模型不存在，则整体降级为"无语音"，不影响聊天。
"""
import atexit
import io
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import char_res
import audio_gain
import cache_io
import datadir
import diag

BASE = os.path.dirname(os.path.abspath(__file__))
def _find_gsv():
    cands = [
        os.path.join(os.path.dirname(BASE), "tts", "GPT-SoVITS"),
        os.path.join(os.path.dirname(os.path.dirname(BASE)), "tts", "GPT-SoVITS"),
        # 整理后的位置：<项目根>/other/dev/tts/GPT-SoVITS
        os.path.join(os.path.dirname(os.path.dirname(BASE)), "other", "dev", "tts", "GPT-SoVITS"),
        os.path.join(os.path.dirname(os.path.dirname(BASE)), "dev", "tts", "GPT-SoVITS"),
    ]
    for c in cands:
        if os.path.exists(os.path.join(c, "api_v2.py")):
            return c
    return cands[0]


GSV = _find_gsv()
DATA = os.path.join(os.path.dirname(GSV), "..", "语音训练集")
API_PY = os.path.join(GSV, "api_v2.py")
PY = os.path.join(GSV, "runtime", "python.exe")

HOST = "127.0.0.1"
PORT = 9880
T_PORT = 9881
# 等 GPT-SoVITS 起来的超时（第一次要加载模型，给足）；单句合成超时
READY_TIMEOUT_S = 120
SYNTH_TIMEOUT_S = 60
T_PY = os.path.join(os.path.dirname(GSV), "翻译服务.py")
_tproc = None
URL = "http://%s:%d" % (HOST, PORT)


def endpoint():
    """从 URL 解析出 (host, port) —— URL 是唯一事实来源。

    设置界面「语音」板块填的端点会写进 tts_client.URL（main.apply_model_cfg），
    所以探活也必须从 URL 算，不能写死 127.0.0.1：否则把语音服务放在另一台机器上时，
    程序会一直去摸本机，报“没有语音”或者“复用失败”。
    """
    try:
        from urllib.parse import urlparse
        u = urlparse(URL or "")
        host = u.hostname or HOST
        port = int(u.port or PORT)
        return host, port
    except Exception:
        return HOST, PORT


def is_remote():
    """语音服务在别的机器上？（127.0.0.1 / localhost / ::1 之外都算）"""
    return endpoint()[0] not in ("127.0.0.1", "localhost", "::1", "")


def bind_host():
    """本机启动 GPT-SoVITS 时监听的地址。

    默认只听本机（安全）；要给局域网/其他设备用，设环境变量 WA2_TTS_BIND=0.0.0.0。
    """
    return (os.environ.get("WA2_TTS_BIND") or HOST).strip() or HOST

# 本地 TTS 权重（由使用者自行准备并放入对应目录）
# 默认用预训练底模（零样本）：角色包里带权重的，切角色时再热切换过去
GPT_W = os.path.join(GSV, "GPT_SoVITS", "pretrained_models", "s1v3.ckpt")
SOVITS_W = os.path.join(GSV, "GPT_SoVITS", "pretrained_models", "gsv-v4-pretrained", "s2Gv4.pth")

_model_key = ""      # 合并版：当前已加载的角色语音配置签名


# 合成时临时指定的角色（多角色配音用）：空 = 用当前激活角色
_voice_char = ""
_last_ref = ""


def _active_dir():
    """当前该用哪个角色的目录（可能被 synthesize 的 char 参数临时覆盖）。"""
    if _voice_char:
        try:
            import characters
            root = characters.root()
            for cid in os.listdir(root):
                d = os.path.join(root, cid)
                if not os.path.isdir(d):
                    continue
                if cid == _voice_char:
                    return d
                try:
                    if characters.display_name(cid) == _voice_char:
                        return d
                except Exception:
                    pass
        except Exception:
            pass
    import characters
    return characters.active_dir()


def _char_json(name):
    """读当前角色文件夹里的可选配置文件；没有/坏了都返回 {}。"""
    try:
        import characters
        p = os.path.join(_active_dir() or "", name)
        if os.path.isfile(p):
            import json
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        pass
    return {}


def _pick_weights(vm):
    """voice_model/ 里的 (.ckpt, .pth) 配对，**确定性**取一对（按文件名排序取第一个）。

    2026-11-22 查「声音很粗」时注意到的隐患：原来是直接取 listdir 的第 0 个 ——
    目录里同时躺着 2025-07 和 2026-10 两批权重，哪对生效取决于目录顺序；
    语音是「一个角色一个子进程」的，理论上可能各挑到不同的一对（音色突然就变了）。
    现在固定按文件名排序取第一个（和以前实际生效的那对一致），并在切换时记日志。
    """
    try:
        if not os.path.isdir(vm):
            return {}
        ckpt = sorted(f for f in os.listdir(vm) if f.lower().endswith(".ckpt"))
        pth = sorted(f for f in os.listdir(vm) if f.lower().endswith(".pth"))
        if not (ckpt and pth):
            return {}
        return {"gpt": os.path.join(vm, ckpt[0]), "sovits": os.path.join(vm, pth[0])}
    except Exception:
        return {}


def _character_tts():
    """角色自己的语音权重：

    1. 角色包里的 voice_model/ —— 有 .ckpt + .pth 就直接用（推荐，权重跟着角色走）；
    2. 老办法 tts.json —— {gpt, sovits}，相对路径按 GPT-SoVITS 根目录解析；
    3. 都没有 → 返回 {}，走预训练底模（零样本，只靠参考音频）。
    """
    try:
        import characters
        vm = os.path.join(_active_dir() or "", "voice_model")
        if os.path.isdir(vm):
            m = _pick_weights(vm)
            if m:
                return m
    except Exception:
        pass
    d = _char_json("tts.json")
    g = (d.get("gpt") or "").strip()
    s = (d.get("sovits") or "").strip()
    if not g or not s:
        return {}
    if not os.path.isabs(g):
        g = os.path.join(GSV, g)
    if not os.path.isabs(s):
        s = os.path.join(GSV, s)
    return {"gpt": g, "sovits": s}

# 参考音频：按情绪准备（语气由参考决定，音色由模型决定）
# 现在放在当前角色文件夹的 voice/<情绪>/ 下；老版本的 refs_touma 只当兜底
LEGACY_REFS_DIR = os.path.join(os.path.dirname(GSV), "refs_touma")

# 参考音频「音色门」（2026-11-22）：太闷 / 太轻的参考会把整句带成又粗又糊。
# 实测和纱 `委屈巴巴/` 5 条里有 3 条频谱重心只有 1400~1800 Hz（正常说话 3500~4400），
# 拿它当参考合成就「声音很粗、语调怪」；而情绪迟滞会让这个情绪连着出现好几句。
# 数据来自 tools/ref_tone_scan.py 生成的 `_reftone.json`（重心 Hz / 响度 dBFS）。
DARK_HZ = 2400              # 频谱重心低于这个 = 闷
QUIET_DB = -28.0            # 响度低于这个 = 太轻
# 这些情绪本来就是气声 / 呼吸，不能拿"亮度"卡它们
TONE_EXEMPT = ("睡觉时的呼吸", "气喘吁吁")
# 跨情绪借音色时只许借「以说话为主」的组：绝不从气声 / 呼吸 / 喊叫组里借
SAFE_BORROW = ("calm", "soft", "问句", "调侃吐槽", "自怨自艾", "轻快", "故作轻松", "激动")
# 合成结果「静音」门槛（2026-11-22）：正常台词峰值 2 万+；出问题的那两条只有 300 / 439。
# 低于这个就当合成失败：换参考重试，且不写缓存（否则这句永远哑）。
SILENT_PEAK = 1500
_REFS_OVERRIDE = ""      # 自测用：把参考音频目录指到临时位置

_proc = None
_ready = False
_lock = threading.Lock()
_synth_lock = threading.Lock()      # 合成串行：GPT-SoVITS 的 api 不是并发安全的
_last_err = ""
_starting = False


# ===== 情绪 → TTS 参数（你筛完音频后可以在这里微调）=====
EMOTION_PARAMS = {
    "neutral": {"speed_factor": 1.00, "temperature": 0.62, "top_k": 5,  "top_p": 0.90},
    "calm":    {"speed_factor": 0.98, "temperature": 0.55, "top_k": 4,  "top_p": 0.88},
    "soft":    {"speed_factor": 0.92, "temperature": 0.50, "top_k": 3,  "top_p": 0.85},
    "cold":    {"speed_factor": 1.02, "temperature": 0.35, "top_k": 2,  "top_p": 0.80},
    "angry":   {"speed_factor": 1.14, "temperature": 0.75, "top_k": 8,  "top_p": 0.95},
    "shy":     {"speed_factor": 0.90, "temperature": 0.70, "top_k": 6,  "top_p": 0.92},
    "surprised": {"speed_factor": 1.12, "temperature": 0.80, "top_k": 9, "top_p": 0.95},
    "毒舌":     {"speed_factor": 1.02, "temperature": 0.55, "top_k": 4,  "top_p": 0.88},
    "撒娇":     {"speed_factor": 0.94, "temperature": 0.70, "top_k": 6,  "top_p": 0.92},
    "哭腔":     {"speed_factor": 0.90, "temperature": 0.55, "top_k": 4,  "top_p": 0.88},
    "调侃吐槽": {"speed_factor": 1.05, "temperature": 0.72, "top_k": 7,  "top_p": 0.93},
    "问句":     {"speed_factor": 1.00, "temperature": 0.60, "top_k": 5,  "top_p": 0.90},
    "沉重":     {"speed_factor": 0.88, "temperature": 0.40, "top_k": 3,  "top_p": 0.82},
    "紧张":     {"speed_factor": 1.08, "temperature": 0.78, "top_k": 8,  "top_p": 0.94},
    "激动":     {"speed_factor": 1.12, "temperature": 0.82, "top_k": 9,  "top_p": 0.95},
    "委屈巴巴": {"speed_factor": 0.90, "temperature": 0.58, "top_k": 4,  "top_p": 0.88},
    "自怨自艾": {"speed_factor": 0.86, "temperature": 0.45, "top_k": 3,  "top_p": 0.84},
    "故作轻松": {"speed_factor": 0.98, "temperature": 0.62, "top_k": 5,  "top_p": 0.90},
    "气喘吁吁": {"speed_factor": 1.10, "temperature": 0.85, "top_k": 10, "top_p": 0.96},
    "睡觉时的呼吸": {"speed_factor": 0.80, "temperature": 0.40, "top_k": 3, "top_p": 0.82},
}

# 情绪分组：条数少的合并到主情绪（只影响读取，不移动文件）
REF_GROUPS = {
    "calm":  ["calm"],
    "soft":  ["soft", "轻快"],
    "毒舌":  ["毒舌", "回嘴"],
    "撒娇":  ["撒娇"],
    "哭腔":  ["哭腔", "悲伤"],
    "调侃吐槽": ["调侃吐槽"],
    "问句":  ["问句"],
    # 以下与提示词词表一一对应：模型能输出，才可能选到这些文件夹
    # 2026-11-22：紧张 不再借「争执」（那是吵架喊叫的参考，拿来念紧张台词又粗又冲）；
    # 沉重 借「自怨自艾」（低声沉重）而不是吵架的。
    # 2026-12-09：不再借「紧张」—— 麻理/千晶这类没有「自怨自艾」的角色会落到紧张的
    # 短感叹参考上，念长句时随机吐出 16~45 秒乱说（用户报「停顿太长/吞后半句」）。
    # 空了就交给 borrow 兜底借 calm/soft，音色稳。
    "沉重":  ["自怨自艾"],
    # 2026-12-03：紧张自己的两条参考一条 8.9 秒（太长会掉字）、一条频谱重心 1916Hz（闷），
    # 全被音色门剔掉 → 兜底去 SAFE_BORROW 里**随机**借 calm/soft/轻快…，同一情绪每句音色都不一样，
    # 听起来就是「没感情、没抑扬顿挫」（用户报现在比 11 月差）。改成借「激动」（兴奋/上扬的
    # 说话参考，不是吵架），音色固定、有起伏；争执仍然不给紧张用。
    "紧张":  ["紧张", "激动"],
    "激动":  ["激动", "争执"],
    "委屈巴巴": ["委屈巴巴"],
    "自怨自艾": ["自怨自艾"],
    "故作轻松": ["故作轻松"],
    "气喘吁吁": ["气喘吁吁"],
    "睡觉时的呼吸": ["睡觉时的呼吸"],
}

# 2026-12-11：小春的参考音频是按语义整理的目录（叹气 / 温柔地安慰的语气 / …），
# 这些名字不在模型的情绪词表里，按语义借到标准情绪组，否则永远选不到。
_EXTRA_REF_DIRS = {
    "soft": ["温柔地安慰的语气"],
    "毒舌": ["气势汹汹"],
    "调侃吐槽": ["说教"],
    "沉重": ["叹气"],
    "紧张": ["着急", "底气不足的语气"],
    "委屈巴巴": ["抱怨"],
    "撒娇": ["嗯"],
    "气喘吁吁": ["吸气声"],
}
for _emo, _dirs in _EXTRA_REF_DIRS.items():
    REF_GROUPS.setdefault(_emo, []).extend(_dirs)
del _emo, _dirs

# 别名：模型可能输出的近义词 → 上面的主情绪
EMOTION_ALIAS = {
    "neutral": "calm", "平静": "calm", "冷静": "calm", "cold": "calm",
    "温柔": "soft", "轻快": "soft", "happy": "soft", "warm": "soft", "开心": "soft",
    "angry": "毒舌", "生气": "毒舌", "冷淡": "毒舌", "冷嘲": "毒舌",
    "shy": "撒娇", "害羞": "撒娇", "害羞撒娇": "撒娇",
    "悲伤": "哭腔", "委屈": "哭腔", "哽咽": "哭腔", "sad": "哭腔",
    "吐槽": "调侃吐槽", "调侃": "调侃吐槽",
    "疑问": "问句", "疑惑": "问句",
    # 新标签的英文/近义写法（模型偶尔会写英文）
    "nervous": "紧张", "nervousness": "紧张",
    "excited": "激动", "excitement": "激动",
    "委屈": "委屈巴巴", "受伤": "委屈巴巴",
    "自责": "悲伤", "selfblame": "自怨自艾",
    "awkward": "故作轻松", "装轻松": "故作轻松",
    "breathless": "气喘吁吁", "喘": "气喘吁吁",
    "呼吸": "睡觉时的呼吸", "睡觉": "睡觉时的呼吸",
}

def refs_dir():
    """参考音频根目录：当前角色 voice/ 里有情绪子目录就用它，否则回落到自带的 refs_touma。

    「查看文件」也打开这里，所以两边是同一个地方。自测可以用 `_REFS_OVERRIDE` 指到临时目录。
    """
    if _REFS_OVERRIDE:
        return _REFS_OVERRIDE
    # 多角色合成：这次指定了角色，参考音频也要用他的
    if _voice_char:
        try:
            d = os.path.join(_active_dir() or "", "voice")
            if d and os.path.isdir(d):
                return d
        except Exception:
            pass
    try:
        d = char_res.voice_dir()
    except Exception:
        d = ""
    if d and os.path.isdir(d):
        try:
            if any(os.path.isdir(os.path.join(d, n)) for n in os.listdir(d)):
                return d
        except OSError:
            pass
    return LEGACY_REFS_DIR


def _has_refs():
    """参考音频根目录里有没有 wav（递归，情绪子目录也算）"""
    for _dp, _dn, files in os.walk(refs_dir()):
        for f in files:
            if f.lower().endswith(".wav"):
                return True
    return False


_ref_cache = {}
_REF_RATIO = {}          # {(文件夹, 文件名): 人声占比 0~1}，tools/ref_vad_scan.py 生成
_REF_DUR = {}            # {(文件夹, 文件名): 时长秒}
_REFCER = {}             # {(文件夹, 文件名): 平均 CER（越低越清楚）}
_REF_TONE = {}           # {(文件夹, 文件名): (频谱重心 Hz, 响度 dBFS)}，tools/ref_tone_scan.py 生成
# 特别模式导入的参考音频（角色 voice/ 顶层的散装 wav）：优先于按情绪分组的
_IMPORTED = {"global": [], "by_emo": {}}
_refs_sig = ""


def _char_voice_sig():
    """参考音频目录的 mtime 签名：导入/删除了文件、或者换了角色，缓存都跟着失效"""
    sig = []
    for d in (refs_dir(), char_res.voice_dir()):
        try:
            sig.append(os.path.getmtime(d) if d and os.path.isdir(d) else 0)
        except Exception:
            sig.append(0)
    try:
        import characters
        cid = characters.active_id()
    except Exception:
        cid = ""
    return "%s|%.0f/%.0f" % (cid, sig[0], sig[1])


_JUNK_PHRASES = ("ご視聴", "お疲れ様でした", "ありがとうございます", "チャンネル登録",
                 "高評価", "字幕", "opening", "ending")


# 拟声/喘息里常见的字符（长音、促音、省略号、以及几个元音假名）
_MOAN_CHARS = set("あぁいうえおんっはひふへほー…、。！？ んあぁっ")


def _looks_like_moan(text):
    """这句是不是几乎全是拟声/喘息（「あ…っ…はぁ…」这种）。

    模型打情绪标签不可靠：只有拟声和喘息的句子常被标成 calm/soft，结果用平静参考音频，
    听起来完全不对。这种句子适合挑拟声/喘息类的参考音频。

    判据是**字符集合占比**（不是"汉字少"）：整句 ≥75% 的字符来自拟声集合才算，
    这样「やめて」「あぁ。…ちょっと、指、な…」这类有实义假名的句子不会被误判。
    """
    s = (text or "").strip()
    if not s or len(s) > 20:
        return False
    kana = sum(1 for ch in s if "\u3041" <= ch <= "\u30ff")
    kanji = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")
    if kana < 3 or kanji > 1:
        return False
    hit = sum(1 for ch in s if ch in _MOAN_CHARS)
    return hit / max(1, len(s)) >= 0.75


def _ref_wordiness(txt):
    """这段参考文本"有多像正常台词"（0~1）。

    气声目录里很多参考是「はぁー、はぁ、はぁ……ハルキ……」这种，拟声字符占绝大多数。
    拿它当参考去念正常台词，GPT-SoVITS 会被气声条件带跑，念到实词就退化。
    所以按"非拟声字符占比"给参考分级，正常台词优先用分数高的。
    """
    s = (txt or "").strip()
    if not s:
        return 0.0
    hit = sum(1 for ch in s if ch in _MOAN_CHARS)
    return 1.0 - hit / len(s)


def _clean_prompt(txt):
    """参考音频的 prompt_text 清一下（2026-11-22）。

    数据里有 25 条是从台词库直接抄来的脏值，中间夹着**字面反斜杠 n**（不是换行）：
        `'すぐそうやって…！\\n大人げないのはどっちだ！'`
    这种文本送进 GPT-SoVITS 当 prompt_text，会和参考音频的发音对不上 ——
    症状就是「语调好奇怪」。这里统一把字面 `\\n` / `\\t` / 真换行 / 连续空白压成一个空格。
    """
    x = (txt or "").replace("\r", " ")
    x = x.replace("\\n", " ").replace("\\t", " ").replace("\t", " ")
    return re.sub(r"\s+", " ", x).strip()


def _text_ok(txt):
    """这段文本够不够当 prompt_text（现在只要求非空）。

    历史（2026-11-06）：这里曾经按"ASR 噪声特征"过滤，把气声目录里 21 条参考音频
    判成不合格 —— 但用户逐个试听确认那些就是正确的语调，是**判定过严**。
    真正的问题是当时 draft 文本来自视频转录（含幻觉「ご視聴ありがとうございました」），
    已经逐条重新转写并人工整理过，所以过滤退化为"非空即可"。
    """
    s = (txt or "").strip()
    return bool(s)


def _emo_from_filename(path):
    """文件名里带情绪就用它（angry_01.wav / 毒舌.wav / soft-2.wav）"""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    for emo, keys in REF_GROUPS.items():
        for k in keys:
            if k and k.lower() in stem:
                return emo
    for alias, emo in EMOTION_ALIAS.items():
        if alias and alias.lower() in stem:
            return emo
    return ""


def _load_imported():
    """扫 char/voice/*.wav → {global:[...], by_emo:{情绪:[...]}}

    多角色合成时必须扫**这次的角色**，否则「导入的参考音频」会一直是激活角色的，
    于是出现「雪菜的权重念和纱的参考」。
    """
    out = {"global": [], "by_emo": {}}
    if _voice_char:
        try:
            d = os.path.join(_active_dir() or "", "voice")
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if not f.lower().endswith(".wav"):
                        continue
                    wav = os.path.join(d, f)
                    tp = os.path.join(d, os.path.splitext(f)[0] + ".txt")
                    txt = ""
                    try:
                        if os.path.isfile(tp):
                            txt = io.open(tp, encoding="utf-8").read().strip()
                    except Exception:
                        txt = ""
                    out["global"].append((wav, txt))
                return out
        except Exception:
            pass
    try:
        for wav, txt in char_res.voice_refs():
            emo = _emo_from_filename(wav)
            if emo:
                out["by_emo"].setdefault(emo, []).append((wav, txt))
            else:
                out["global"].append((wav, txt))
    except Exception:
        pass
    return out


def load_refs():
    """扫描参考音频目录：<emotion>/*.wav + 同名 .txt（prompt_text）

    返回 {emotion: [(wav_path, prompt_text), ...]}
    顶层散放的 wav 归入 neutral。
    另外把特别模式导入的 char/voice/*.wav 读进 _IMPORTED（合成时优先用）。
    """
    global _ref_cache, _IMPORTED, _refs_sig, _REF_RATIO, _REF_DUR, _REFCER
    out = {}
    _dropped = []
    root = refs_dir()
    try:
        if not os.path.isdir(root):
            return out
        for name in os.listdir(root):
            p = os.path.join(root, name)
            if os.path.isdir(p):
                emo = name.lower()
                items = []
                for f in os.listdir(p):
                    if f.lower().endswith(".wav"):
                        base = os.path.splitext(f)[0]
                        tpath = os.path.join(p, base + ".txt")
                        txt = ""
                        if os.path.exists(tpath):
                            try:
                                txt = _clean_prompt(io.open(tpath, encoding="utf-8").read())
                            except Exception:
                                txt = ""
                        if txt and not _text_ok(txt):
                            _dropped.append((os.path.basename(p), os.path.basename(f), txt[:24]))
                            txt = ""      # 当无文本处理：排到最后、只做兜底
                        items.append((os.path.join(p, f), txt))
                        if items:
                            out[emo] = items
            elif name.lower().endswith(".wav"):
                base = os.path.splitext(name)[0]
                tpath = os.path.join(root, base + ".txt")
                txt = ""
                if os.path.exists(tpath):
                    try:
                        txt = _clean_prompt(io.open(tpath, encoding="utf-8").read())
                    except Exception:
                        txt = ""
                if txt and not _text_ok(txt):
                    txt = ""
                out.setdefault("neutral", []).append((p, txt))
    except Exception as e:
        log_err = str(e)
    # 有 prompt_text 的排前面：pick_ref 用 random.choice 均匀抽，
    # 但把无文本的排在后面并单独计数，抽的时候优先从「有文本」的里面抽。
    _transcribed = 0
    _plain = 0
    for _emo, _items in list(out.items()):
        _has = [x for x in _items if x[1]]
        _no = [x for x in _items if not x[1]]
        _transcribed += len(_has)
        _plain += len(_no)
        if _has:
            out[_emo] = _has + _no        # 有文本的在前，无文本的垫底
    if _dropped:
        try:
            import applog
            applog.log("参考音频：%d 条文本被判为空（只做兜底），例如 %s"
                       % (len(_dropped), "、".join("%s/%s" % (a, b) for a, b, _ in _dropped[:3])),
                       "TTS")
        except Exception:
            pass
    if _plain:
        try:
            import applog
            applog.log("参考音频：%d 个有文本、%d 个没有文本（没有的只在兜底时用）"
                       % (_transcribed, _plain), "TTS")
        except Exception:
            pass
    # 参考音频的「人声占比」（tools/ref_vad_scan.py 生成）：选参考要用它
    global _REF_RATIO, _REF_TONE
    _REF_RATIO = {}
    _REF_DUR = {}
    _REFCER = {}
    _REF_TONE = {}
    # 音色侧车（tools/ref_tone_scan.py 生成）：重心 Hz / 响度 dBFS，用来剔除「闷 / 太轻」的参考
    for _emo in list(out.keys()):
        _d = os.path.join(root, _emo)
        if not os.path.isdir(_d):
            for _n in os.listdir(root):
                if _n.lower() == _emo and os.path.isdir(os.path.join(root, _n)):
                    _d = os.path.join(root, _n)
                    break
        _tone_side = os.path.join(_d, "_reftone.json")
        if not os.path.isfile(_tone_side):
            continue
        try:
            for _r in json.loads(io.open(_tone_side, encoding="utf-8").read()):
                _k = (_emo, (os.path.basename(_r.get("wav") or "")).lower())
                _REF_TONE[_k] = (float(_r.get("cent") or 0), float(_r.get("db") or 0))
        except Exception:
            pass
    for _emo, _items in out.items():
        _side = os.path.join(root, _emo, "_refaudio.json")
        if not os.path.exists(_side):
            # 目录名可能是原样大小写；再试一次原名
            for _n in os.listdir(root):
                if _n.lower() == _emo and os.path.isdir(os.path.join(root, _n)):
                    _side = os.path.join(root, _n, "_refaudio.json")
                    break
        if not os.path.exists(_side):
            continue
        try:
            _dir = os.path.basename(os.path.dirname(_side)).lower()
            _cer_side = os.path.join(os.path.dirname(_side), "_refcer.json")
            if os.path.isfile(_cer_side):
                try:
                    for _w, _c in json.loads(io.open(_cer_side, encoding="utf-8").read()).items():
                        _REFCER[(_dir, _w.lower())] = float(_c)
                except Exception:
                    pass
            for _r in json.loads(io.open(_side, encoding="utf-8").read()):
                # 用「文件夹/文件名」小写做键：Windows 大小写不敏感，
                # 直接拼路径可能大小写对不上
                _k = (_dir, (os.path.basename(_r.get("wav") or "")).lower())
                _REF_RATIO[_k] = float(_r.get("ratio") or 0)
                _REF_DUR[_k] = float(_r.get("dur") or 0)
        except Exception:
            pass
    _ref_cache = out
    _IMPORTED = _load_imported()
    _refs_sig = _char_voice_sig()
    return out


def pick_ref(emo="neutral", target=""):
    """按情绪挑参考音频：特别模式导入的优先，其次 refs_touma 的分组，最后兜底"""
    import random
    emo = EMOTION_ALIAS.get(emo, emo)
    # 指定了角色时每次都重扫（角色来回切换时，靠签名比较不可靠）：
    # 目录很小，重扫成本可以忽略，换来的是「谁的参考音频绝不会串」。
    if _voice_char or _char_voice_sig() != _refs_sig:
        load_refs()
    if _IMPORTED["by_emo"].get(emo):        # 文件名带情绪的，只在对应情绪里用
        return random.choice(_IMPORTED["by_emo"][emo])
    if _IMPORTED["global"]:                 # 没带情绪的就是通用参考，优先于自带素材
        return random.choice(_IMPORTED["global"])
    refs = _ref_cache or load_refs()
    names = REF_GROUPS.get(emo, [emo])
    # 目录名在 load_refs 里可能被 lower() 过，REF_GROUPS 写的是原样
    # —— 统一大小写，否则带大写字母的情绪目录永远选不到
    _lower = {k.lower(): v for k, v in refs.items()}
    items = []
    for n in names:
        items.extend(refs.get(n) or _lower.get(str(n).lower()) or [])
    if not items:
        # 兜底（2026-11-22 收紧）：**只从「以说话为主」的情绪里借**。
        # 以前这里 `for v in refs.values()` 全抓 —— 未知情绪（比如 气喘吁吁 目录是空的）
        # 会随机抓到气声 / 呼吸类的参考，念出来又粗又糊、语调还怪。
        for _e, v in refs.items():
            if str(_e).lower() in SAFE_BORROW:
                items.extend(v)
    if not items:                     # 还是空（极少见）：退回任意非气声组
        for _e, v in refs.items():
            if str(_e).lower() in ("睡觉时的呼吸", "气喘吁吁"):
                continue
            items.extend(v)
    if not items:
        return None, ""
    # 同情绪下随机抽，但按质量分层：
    #   1) 有正常台词（不是纯拟声、长度够）的优先 —— 气声目录里混着「はぁ…はぁ…」这种
    #      纯呼吸参考，抽到它去念正常台词会念得怪
    #   2) 没有才用其它有文本的
    #   3) 再没有才用无文本的
    with_text = [x for x in items if x[1]]
    # 目标句本身是纯拟声 → 呼吸参考正合适，随便抽
    if _looks_like_moan(target):
        # 2026-11-22：优先挑「参考文本本身也是拟声/喘息」的那几条。
        # 模型经常直接吐静音（用户报「拟声词没有语音了」）。
        moany = [x for x in with_text if _looks_like_moan(x[1])]
        return random.choice(moany or with_text or items)

    # 正常台词：**音频里得真有人声**，否则模型只出气声不出字（VAD 实测部分气声参考 74/151 是 0）。
    def _key(path):
        return (os.path.basename(os.path.dirname(path)).lower(),
                os.path.basename(path).lower())

    def _ratio(path):
        # 没侧车信息 = 未知，按「不优先」处理（默认 1.0 会让没扫过的目录压过有数据的）
        return _REF_RATIO.get(_key(path), 0.0)

    def _dur(path):
        return _REF_DUR.get(_key(path), 0.0)

    def _tone(path):
        return _REF_TONE.get(_key(path), (0.0, 0.0))

    def _good(pairs, lo=3.5, hi=7.5, min_ratio=0.5):
        """念正常台词用的参考：有人声、时长适中、文本不是纯拟声、**音色不闷不轻**。

        实测：>8 秒的长参考会掉字；2~3 秒的气声参考会把整句带成气声
        （ka1625「はぁっ、はっ、はっ…」被抽中就整句念不清）。
        2026-11-22 补：频谱重心 < DARK_HZ 的参考会让整句变「闷/粗」，
        响度 < QUIET_DB 的容易合成出气声 —— 都要剔掉（气声/呼吸类目录本来就是气声的不卡）。
        """
        out = []
        for x in pairs:
            d = _dur(x[0])
            if _ratio(x[0]) < min_ratio:
                continue
            if d and not (lo <= d <= hi):
                continue
            if _looks_like_moan(x[1]):
                continue
            # 豁免按**这条参考自己所在的情绪目录**算，不是按请求的情绪算：
            # 借来的 calm/soft 参考照样要过音色门（不然给「气喘吁吁」借到一条闷的也能过）。
            if str(os.path.basename(os.path.dirname(x[0]))).lower() not in TONE_EXEMPT:
                cent, db = _tone(x[0])
                if cent and cent < DARK_HZ:      # 闷：频谱重心太低
                    continue
                if db and db < QUIET_DB:         # 太轻：合成容易变成气声
                    continue
            c = _REFCER.get(_key(x[0]))
            if c is not None and c > 0.5:      # 实测念不清的参考不用
                continue
            out.append(x)
        return out

    local = _good(with_text)
    # 实测：有些情绪最好的一条 CER 也超过门槛（念字不可靠）。
    # 若本情绪最好的一条也超过门槛，就借其它情绪「念得清」的参考，
    # 语速/温度仍用本情绪的，语气不至于跑掉。
    if local:
        _cs = [ _REFCER.get(_key(x[0])) for x in local ]
        _cs = [ c for c in _cs if c is not None ]
        if _cs and min(_cs) > 0.45:
            try:
                import applog
                applog.log("参考音频：%s 最好的一条 CER=%.2f 偏含糊，改借音色参考"
                           % (emo, min(_cs)), "TTS")
            except Exception:
                pass
            local = []
    if local:
        # 有 CER 分数的：只在「最好的那一档」里随机（保留多样性，但不抽到念不清的）
        scored = [(x, _REFCER.get(_key(x[0]))) for x in local]
        scored = [(x, c) for x, c in scored if c is not None]
        if scored:
            best = min(c for _, c in scored)
            pool = [x for x, c in scored if c <= best + 0.12]
            if pool:
                return random.choice(pool)
        _pick = random.choice(local)
        try:
            import applog
            applog.log("参考：%s → %s（CER=%s）" %
                       (emo, os.path.basename(_pick[0]),
                        _REFCER.get(_key(_pick[0]))), "TTS")
        except Exception:
            pass
        return _pick
    # 本情绪里没有能说话的参考 → 跨情绪借（只借「以说话为主」的组），参数仍用本情绪的
    borrow = []
    for _e, _v in refs.items():
        # 不要从本情绪自己的目录里「借」：这里要的是**别的**情绪的音色
        if str(_e).lower() == str(emo).lower():
            continue
        # 2026-11-22：别从气声 / 呼吸 / 喊叫（争执、回嘴）里借 —— 借来的音色又粗又冲
        if str(_e).lower() not in SAFE_BORROW:
            continue
        for x in _good([y for y in _v if y[1]]):
            borrow.append(x)
    if borrow:
        try:
            import applog
            applog.log("参考音频：%s 里没有足够「人声」的参考（VAD <0.5），改借其它情绪的" % emo, "TTS")
        except Exception:
            pass
        return random.choice(borrow)
    # 都没有 → 退回按文本分的选法
    wordy = [x for x in with_text if _ref_wordiness(x[1]) >= 0.5 and len(x[1]) >= 6]
    return random.choice(wordy or with_text or items)


def _port_taken(port, timeout=0.6):
    """端口上已经有东西在听？（上次崩溃留下的孤儿进程也会占着）"""
    if not port:
        return False
    try:
        import socket
        with socket.create_connection((bind_host(), port), timeout=timeout):
            return True
    except Exception:
        return False


def _http_ok_port(port, timeout=2.0):
    """对**指定端口**发轻请求：TCP 连得上不代表服务真的在干活
    （孤儿进程/半死的子进程照样能 accept）。所以健康检查走 HTTP。

    注意：api_v2 的根路径返回 404 会**抛 HTTPError**，那不是"服务没起"，
    404/405 一样说明它已经在跑 —— 只把 5xx 和连接失败当没起。
    """
    url = "http://%s:%d/" % (bind_host(), port)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:
        return False


def _http_ok(timeout=2.0):
    """对当前 URL 发一个轻请求，看服务在不在（远程模式用）"""
    try:
        with urllib.request.urlopen(URL + "/", timeout=timeout) as r:
            return r.status < 500
    except Exception:
        try:
            h, p = endpoint()
            import socket
            with socket.create_connection((h, p), timeout=timeout):
                return True
        except Exception:
            return False


def available():
    """能不能用语音。

    · 本地模式：权重 / 运行时 / 参考音频都要在（原来就有的检查）。
    · 远程模式（URL 指向别的机器）：本机没有权重是正常的，只看那头通不通。
    """
    if is_remote():
        return _http_ok()
    if not all(os.path.exists(p) for p in (API_PY, PY, GPT_W, SOVITS_W)):
        return False
    if _has_refs():
        return True
    try:
        return bool(char_res.voice_refs())
    except Exception:
        return False


def _post(path, timeout=30, port=0):
    """POST 到语音服务；port 非 0 时走进程池里的指定端口"""
    base = URL
    if port:
        base = "http://%s:%d" % (bind_host(), port)
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return r.read()


def state():
    """当前语音状态：给 /api/voice/state 和排查串音用。

    gpt/sovits 是**本进程最后一次真正加载**的权重（_model_key 里记着），
    active_* 才是当前激活角色应该用的 —— 两者不一致就说明串了。
    """
    m = _character_tts() or {}
    loaded = (_model_key or "").split("|")
    return {
        "gpt": os.path.basename(loaded[0]) if len(loaded) == 2 else "",
        "sovits": os.path.basename(loaded[1]) if len(loaded) == 2 else "",
        "active_char": os.path.basename(_active_dir() or ""),
        "active_gpt": os.path.basename(m.get("gpt") or GPT_W),
        "active_sovits": os.path.basename(m.get("sovits") or SOVITS_W),
        "refs_owner": os.path.basename(os.path.dirname(refs_dir() or "")),
        "pool": {k: {"port": v.get("port"), "ready": bool(v.get("ready")),
                     "starting": bool(v.get("starting")), "adopted": bool(v.get("adopted"))}
                 for k, v in _SERVERS.items()},
        "last_ref": os.path.basename(_last_ref or ""),
        "last_ref_dir": os.path.basename(os.path.dirname(_last_ref or "")),
        "ready": bool(_ready),
        "error": _last_err,
    }


def _ensure_char_model():
    """合并版：切到当前角色 tts.json 里的 GPT/SoVITS 权重（同一进程，不重启）"""
    global _model_key, _last_err
    m = _character_tts()
    if not m:
        # 这个角色没有自己的权重：开机就是底模时不用切；
        # 如果之前加载过别的角色的权重，才切回底模。
        if not _model_key:
            return True
        m = {"gpt": GPT_W, "sovits": SOVITS_W}
    key = m["gpt"] + "|" + m["sovits"]
    if key == _model_key:
        return True
    try:
        _post("/set_gpt_weights?weights_path=" + urllib.parse.quote(m["gpt"]))
        _post("/set_sovits_weights?weights_path=" + urllib.parse.quote(m["sovits"]))
        _model_key = key
        # 2026-11-22：把真正加载的权重写进日志（查「音色变了/很粗」时要能对账）
        try:
            import applog
            applog.log("TTS 权重：%s + %s"
                       % (os.path.basename(m["gpt"]), os.path.basename(m["sovits"])), "TTS")
        except Exception:
            pass
        return True
    except Exception as e:
        _last_err = "切换角色权重失败: %s" % e
        return False


def _wait_ready(timeout=READY_TIMEOUT_S):
    import socket
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection(endpoint(), timeout=2):
                return True
        except Exception:
            time.sleep(1.0)
    return False


def _child_env():
    """给 GPT-SoVITS 子进程准备环境：runtime/ 里的 ffmpeg 进 PATH，TMP 指到 tts/tmp。"""
    env = os.environ.copy()
    rt = os.path.dirname(PY)
    if os.path.isdir(rt):
        env["PATH"] = rt + os.pathsep + env.get("PATH", "")
    tmp = os.path.join(os.path.dirname(GSV), "tmp")
    try:
        os.makedirs(tmp, exist_ok=True)
        env["TMP"] = tmp
        env["TEMP"] = tmp
    except Exception:
        pass
    return env


# ---------------------------------------------------------------- 进程池
# 每个角色一个常驻进程：端口 9881 起，各自加载自己的权重，互不干扰。
_SERVERS = {}            # dirname -> {"port": int, "proc": Popen|None, "ready": bool, "key": str}
_POOL_BASE_PORT = 9882
_POOL_MAX = 4            # 最多同时几个角色常驻进程（16G 显存实测 3~4 个就满了）
_POOL_SCAN = 16          # 扫描/清理的端口范围：9882 ~ 9897
# 踩过：这里原来写 9881，和 T_PORT（翻译服务）撞端口 —— 每个角色的语音进程
# 都绑不上，请求打到翻译服务上失败，于是永远退回共享进程切权重（3~7 秒），
# 回想重放看起来就像「重新加载」。端口要避开 PORT(9880) 和 T_PORT(9881)。


def _pool_enabled():
    # 2026-12-08：语音端点指向「别的机器/另一个进程」（is_remote）时，不要在本机拉角色池。
    # 否则会把 v4 的池进程拉起来跟远程服务抢显存/端口（试 v5 服务时踩过）。
    try:
        if is_remote():
            return False
    except Exception:
        pass
    return (os.environ.get("WA2_TTS_POOL", "1") or "1") != "0"


def _char_key(cid):
    """角色目录名当池的 key（空 = 当前激活角色）

    给了 cid 就直接用它 —— 以前无论传什么都取"当前激活角色"，
    只有在 synthesize() 里靠 _voice_char 临时切换才对得上；
    从外面直接问「雪菜用哪个端口」会拿到和纱的端口（串音排查时特别坑）。
    """
    if cid:
        name = os.path.basename(str(cid).rstrip("/\\"))
        if name:
            return name
    return os.path.basename(_active_dir() or "")


def _pool_log(msg):
    try:
        import applog
        applog.log(msg, "TTS")
    except Exception:
        pass


def _pool_cfg_path(port):
    return os.path.join(GSV, "GPT_SoVITS", "configs", "tts_infer_%d.yaml" % port)


def _pool_cfg_weights(port):
    """读某个端口对应的池配置里的 custom 权重，返回 (gpt, sovits)。

    yaml 里的路径是「带 \\uXXXX 转义的双引号字符串 + 反斜杠折行」，
    所以先去掉折行再按 JSON 字符串解转义（和当初写进去的格式对应）。
    """
    try:
        txt = io.open(_pool_cfg_path(port), encoding="utf-8").read()
    except Exception:
        return ("", "")
    m = re.search(r"(?ms)^custom:\s*\n(.*?)(?=^\S|\Z)", txt)
    seg = m.group(1) if m else ""
    # YAML 折行：反斜杠换行 + 下一行缩进都要去掉，否则路径中间会多出几个空格
    # （踩过：`DSH工作产生文    件` → 权重路径对不上 → 池进程永远无法复用）
    seg = re.sub(r"\\[ \t]*\r?\n[ \t]*", "", seg)
    def _grab(key):
        mm = re.search(key + r':\s*"((?:[^"\\]|\\.)*)"', seg)
        if not mm:
            return ""
        raw = mm.group(1)
        try:
            return json.loads('"' + raw + '"')
        except Exception:
            return raw
    return (_grab("t2s_weights_path"), _grab("vits_weights_path"))


def _norm_winpath(p):
    try:
        return os.path.normcase(os.path.abspath(str(p or "").replace("/", "\\")))
    except Exception:
        return ""


def _pid_on_port(port):
    """从 netstat 查监听某端口的进程；查不到返回 0（Windows only）"""
    if os.name != "nt" or not port:
        return 0
    try:
        out = subprocess.check_output(["netstat", "-ano", "-p", "tcp"],
                                      stderr=subprocess.DEVNULL).decode("mbcs", "ignore")
        pat = re.compile(r":%d\s+\S+\s+LISTENING\s+(\d+)" % int(port), re.I)
        for ln in out.splitlines():
            m = pat.search(ln)
            if m:
                return int(m.group(1))
    except Exception:
        pass
    return 0


def _kill_pid(pid):
    if not pid or pid == os.getpid():
        return False
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10)
        else:
            os.kill(pid, 9)
        return True
    except Exception:
        return False


def _kill_stale_pools():
    """清理上次崩溃遗留的角色常驻进程（只在「本次要新起共享进程」时调用）。

    为什么要清：端口池进程是子进程，正常退出由 stop() 收掉；进程被杀/崩溃时
    它们会变成孤儿一直占着显存。实测累积 4~5 个之后 16G 卡只剩 1~2G，
    合成从 1~3 秒掉到 10~20 秒，还经常返回空音频（用户报的「很多语句没声音」）。
    只杀「端口在池范围内 + 有我们自己写出的 tts_infer_<port>.yaml」的进程。
    """
    killed = []
    for port in range(_POOL_BASE_PORT, _POOL_BASE_PORT + _POOL_SCAN):
        cfg = _pool_cfg_path(port)
        if not os.path.exists(cfg):
            continue
        if _port_taken(port, timeout=0.4):
            pid = _pid_on_port(port)
            if pid and _kill_pid(pid):
                killed.append(pid)
            time.sleep(0.4)
        # 进程没了，配置文件也一起删：留着会让端口分配以为「这个端口还有主」
        # （实测残留 15 个 yaml 后新进程被挤到 9897，每次启动都往后跑）
        try:
            os.remove(cfg)
        except OSError:
            pass
    if killed:
        _pool_log("语音进程池：清理上次残留的进程 %d 个（%s）"
                  % (len(killed), ",".join(str(x) for x in killed)))
        time.sleep(1.5)
    return len(killed)


_ORPHAN_CLEANED = [False]


def _clean_orphans_once():
    """启动后第一次用到语音池时，回收上次崩溃/被强杀留下的孤儿语音进程。

    现代码只按 tts_infer_<port>.yaml 判断残留，配置被删/端口换了就漏；
    而且「本机还有服务」的分支根本不进清理，于是复用到半死的进程（2026-12-08
    用户报「语音服务突然下线」）。这里按**父进程是否还活着**判断：父进程已退出的
    才杀，父进程活着的（另一个正常实例）不碰，留给 _adopt_existing_pool 复用。
    """
    if _ORPHAN_CLEANED[0]:
        return 0
    _ORPHAN_CLEANED[0] = True
    try:
        import tts_orphan
    except Exception:
        return 0
    ports = list(range(_POOL_BASE_PORT, _POOL_BASE_PORT + _POOL_SCAN))
    try:
        ports += [int(endpoint()[1]), int(T_PORT)]
    except Exception:
        pass
    try:
        killed = tts_orphan.clean(ports, expect_exe=PY, log=_pool_log)
    except Exception:
        return 0
    for port, _pid, _ppid in killed:
        try:
            os.remove(_pool_cfg_path(port))
        except OSError:
            pass
    if killed:
        _pool_log("语音进程池：启动自清理，回收孤儿语音进程 %d 个" % len(killed))
        time.sleep(1.0)
    return len(killed)


def _adopt_existing_pool(key):
    """复用上一次运行/另一个实例已经拉起的同角色进程（权重对得上才算）。

    没有这一步时：进程崩溃后重开程序，池里 9882/9883 还活着，新进程却又从
    9884 起新的 —— 越开越多，最后把显存吃光。现在按配置文件里的权重反查。
    """
    _clean_orphans_once()           # 先收掉父进程已死的孤儿，再谈复用
    want = _character_tts_for(key)
    if not want:
        return 0
    wg = _norm_winpath(want.get("gpt"))
    ws = _norm_winpath(want.get("sovits"))
    if not wg or not ws:
        return 0
    used = {e.get("port") for e in _SERVERS.values()}
    for port in range(_POOL_BASE_PORT, _POOL_BASE_PORT + _POOL_SCAN):
        if port in used or not os.path.exists(_pool_cfg_path(port)):
            continue
        g, s = _pool_cfg_weights(port)
        if _norm_winpath(g) != wg or _norm_winpath(s) != ws:
            continue
        if not _port_taken(port, timeout=0.4) or not _http_ok_port(port, timeout=2.0):
            continue
        _SERVERS[key] = {"port": port, "proc": None, "ready": True,
                         "key": key, "adopted": True}
        _pool_log("语音进程池：复用已在运行的 %s 进程（端口 %d）" % (key, port))
        return port
    return 0


def _watch_pool(key, port, proc):
    """后台等池进程真正能干活：不阻塞播放请求（以前在合成锁里等 120 秒）。"""
    t0 = time.time()
    while time.time() - t0 < READY_TIMEOUT_S:
        ent = _SERVERS.get(key)
        if not ent or ent.get("port") != port:
            return
        if proc is not None and proc.poll() is not None:
            _SERVERS.pop(key, None)
            _pool_log("语音进程池：%s 的进程启动失败（退出码 %s）" % (key, proc.returncode))
            return
        if _http_ok_port(port, timeout=1.5):
            ent["ready"] = True
            ent.pop("starting", None)
            _pool_log("语音进程池：%s 就绪（端口 %d）" % (key, port))
            return
        time.sleep(0.8)
    ent = _SERVERS.get(key)
    if ent and ent.get("port") == port:
        ent["bad"] = True
        _pool_log("语音进程池：%s 启动超时，改用共享进程" % key)


def _server_for(cid):
    """拿到这个角色的常驻进程端口；**没就绪就返回 0**（本次先走共享进程）。

    2026-12-04：以前这里会阻塞到进程加载完（最多 120 秒），而且是在合成锁里等 ——
    进电子小说第一句时，后面所有语音请求都排队，前端 20 秒超时 → 整段没声音。
    现在改成后台加载 + 返回 0，播放请求先落到共享进程（切一次权重 3~7 秒），
    等池进程好了再用（稳态 1~3 秒一句）。
    """
    if not _pool_enabled():
        return 0
    key = _char_key(cid)
    if not key:
        return 0
    ent = _SERVERS.get(key)
    if ent:
        if ent.get("bad"):
            return 0            # 之前失败过：不再尝试，交给共享进程
        if ent.get("ready"):
            return ent["port"]
        return 0                # 正在后台加载：本次先走共享进程
    alive = [e for e in _SERVERS.values() if not e.get("bad")]
    if len(alive) >= _POOL_MAX:
        return 0
    port = _adopt_existing_pool(key)
    if port:
        return port
    # 分配端口：避开自己登记过的、**已经被占**的
    # （旧配置文件不再当作「占用」：启动时 _kill_stale_pools 已清掉残留 yaml）
    used = {e.get("port") for e in _SERVERS.values()}
    port = _POOL_BASE_PORT
    while port in used or _port_taken(port, timeout=0.3):
        port += 1
        if port > _POOL_BASE_PORT + _POOL_SCAN:
            return 0
    try:
        cfg = _write_pool_cfg(port, key)
        proc = subprocess.Popen(
            [PY, API_PY, "-a", bind_host(), "-p", str(port), "-c", cfg],
            cwd=GSV, env=_child_env(),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        _SERVERS[key] = {"port": port, "proc": proc, "ready": False,
                         "starting": True, "key": key}
        _pool_log("语音进程池：后台启动 %s 进程（端口 %d）" % (key, port))
        threading.Thread(target=_watch_pool, args=(key, port, proc),
                         daemon=True, name="tts-pool-watch").start()
        return 0
    except Exception:
        _SERVERS.pop(key, None)
        return 0


def warm(chars):
    """后台预启动这些角色的常驻进程（进电子小说/切换角色时调；不阻塞、不占合成锁）。"""
    if not _pool_enabled():
        return 0
    n = 0
    for c in (chars or []):
        try:
            k = _char_key(c)
            if not k:
                continue
            ent = _SERVERS.get(k)
            if ent and (ent.get("ready") or ent.get("starting") or ent.get("bad")):
                continue
            _server_for(c)
            n += 1
        except Exception:
            pass
    return n


def ready():
    return bool(_ready)


def pool_ready(char=""):
    """这个角色的常驻进程能直接合成吗（能的话就不需要等共享进程）。"""
    try:
        ent = _SERVERS.get(_char_key(char))
        return bool(ent and ent.get("ready") and not ent.get("bad"))
    except Exception:
        return False


def ready_for(char=""):
    """现在能合成这个角色的语音吗：共享进程或它的常驻进程任意一个就绪即可。"""
    # 远程端点（别的机器/另一个进程）：就绪与否只看那头通不通。
    # 否则程序启动后第一次走「剧本回放」路径会误报 503「语音加载中」。
    try:
        if is_remote():
            return _http_ok(timeout=2.0)
    except Exception:
        pass
    global _ready
    if _ready or pool_ready(char):
        return True
    # 共享进程「已经起来了、但主程序错过了它的就绪时刻」（加载超时之后进程才加载完）：
    # 只看 _ready 会永远报 503「语音进程加载中：」，把所有回放句子都吞掉
    # （2026-12-09 用户报「服务掉了」就是这种情况：9880 明明在跑、却一直 503）。
    # 这里补一次快速探活，通了就把 _ready 补上。
    try:
        if _http_ok(timeout=0.8):
            _ready = True
            return True
    except Exception:
        pass
    return False


def ensure_started_async():
    """后台拉起共享进程：池进程已经能干活时，别让请求卡在「等共享进程加载」上。"""
    if _ready or _starting:
        return
    try:
        threading.Thread(target=start, daemon=True, name="tts-start").start()
    except Exception:
        pass


def _write_pool_cfg(port, key):
    """给这个进程写一份配置：custom 段指向该角色的权重。"""
    base = os.path.join(GSV, "GPT_SoVITS", "configs", "tts_infer.yaml")
    src = io.open(base, encoding="utf-8").read()
    m = _character_tts_for(key) or {}
    gpt = m.get("gpt") or GPT_W
    sovits = m.get("sovits") or SOVITS_W
    import re as _re
    out = _re.sub(r'(?ms)^custom:\n(?:[ \t].*\n)+',
                  "custom:\n"
                  "  bert_base_path: GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large\n"
                  "  cnhuhbert_base_path: GPT_SoVITS/pretrained_models/chinese-hubert-base\n"
                  "  device: cuda\n"
                  "  is_half: true\n"
                  "  t2s_weights_path: \"%s\"\n"
                  "  version: v4\n"
                  "  vits_weights_path: \"%s\"\n" % (gpt.replace("\\", "/"), sovits.replace("\\", "/")),
                  src, count=1)
    dst = os.path.join(GSV, "GPT_SoVITS", "configs", "tts_infer_%d.yaml" % port)
    io.open(dst, "w", encoding="utf-8").write(out)
    return dst


def _character_tts_for(key):
    """按角色目录名取权重（不依赖 _voice_char）"""
    try:
        import characters
        d = os.path.join(characters.root(), key, "voice_model")
        m = _pick_weights(d)
        if m:
            return m
    except Exception:
        pass
    return {}


def start():
    """拉起 API 服务并切到我们的权重（幂等）。

    `_starting` 只在真正启动过程中是 True，任何失败路径都在 finally 里复位 ——
    否则一次「依赖缺失」就会让之后所有请求直接返回 False，再也拉不起来。
    """
    global _starting
    load_refs()
    # 已有线程在启动中: 不阻塞请求, 直接报告当前状态
    if _starting and not _ready:
        return False
    if _ready:
        return True
    with _lock:
        if _ready:
            return True
        _starting = True
        try:
            return _start_locked()
        finally:
            _starting = False


def _start_locked():
    """真正启动（调用方已持有 _lock）"""
    global _proc, _ready, _last_err
    if not available():
        _last_err = "语音依赖缺失"
        return False
    import socket
    in_use = False
    try:
        with socket.create_connection(endpoint(), timeout=1):
            in_use = True
    except Exception:
        pass
    if in_use:
        # 已有服务在跑: 直接复用（可能是上次残留）
        try:
            _post("/set_gpt_weights?weights_path=" + urllib.parse.quote(GPT_W))
            _post("/set_sovits_weights?weights_path=" + urllib.parse.quote(SOVITS_W))
            _ready = True
            return True
        except Exception:
            pass   # 复用失败就走重新启动
    else:
        # 本机没有服务 = 上次是崩溃/被杀退出的：先把残留的角色池进程清掉，
        # 否则它们占着显存，这次再拉新的会越积越多（合成从 1~3 秒掉到 10~20 秒）。
        try:
            _clean_orphans_once()       # 父进程已死的孤儿先收掉（含共享 9880 / 翻译 9881）
            _kill_stale_pools()
        except Exception:
            pass
    try:
        cfg = os.path.join(GSV, "GPT_SoVITS", "configs", "tts_infer.yaml")
        _proc = subprocess.Popen(
            [PY, API_PY, "-a", bind_host(), "-p", str(endpoint()[1]), "-c", cfg],
            cwd=GSV,
            env=_child_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
    except Exception as e:
        _last_err = "启动失败: %s" % e
        return False

    if not _wait_ready():
        _last_err = "服务未就绪"
        return False

    try:
        _post("/set_gpt_weights?weights_path=" + urllib.parse.quote(GPT_W))
        _post("/set_sovits_weights?weights_path=" + urllib.parse.quote(SOVITS_W))
    except Exception as e:
        _last_err = "加载权重失败: %s" % e
        return False

    _ready = True
    return True


def start_translate():
    """拉起翻译服务（Hy-MT2 + llama.cpp）"""
    global _tproc
    _clean_orphans_once()      # 先收掉上次残留的翻译服务，别借用到一个没人管的老进程
    if _tproc is not None:
        return True
    if not os.path.exists(T_PY):
        return False
    import socket
    try:
        with socket.create_connection(("127.0.0.1", T_PORT), timeout=1):
            return True
    except Exception:
        pass
    try:
        _tproc = subprocess.Popen(
            [PY, T_PY], cwd=GSV, env=_child_env(),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if os.name == "nt" else 0)
    except Exception:
        return False
    for _ in range(60):
        try:
            with socket.create_connection(("127.0.0.1", T_PORT), timeout=1):
                return True
        except Exception:
            time.sleep(0.5)
    return False


def translate_via_service(text, to="ja", timeout=30):
    """调用翻译服务; 失败返回空串"""
    try:
        q = urllib.parse.urlencode({"t": text, "to": to})
        with urllib.request.urlopen("http://127.0.0.1:%d/translate?%s" % (T_PORT, q),
                                    timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
        return (d.get("text") or "").strip() if d.get("ok") else ""
    except Exception:
        return ""


_TTS_CACHE_DIR = os.path.join(datadir.env_or("WA2_CACHE_DIR", "cache"), "tts")


# 合成行为（参数/参考挑选/切分）一变就 +1：否则会一直命中旧参数合成的音频。
_CACHE_VERSION = 4        # 4：把语音权重算进 key（换权重后不会再放旧音频）


def _model_sig():
    """当前角色用的权重签名（没有权重就是底模）。换权重后缓存必须失效。"""
    m = _character_tts()
    if not m:
        return os.path.basename(GPT_W) + "|" + os.path.basename(SOVITS_W)
    return os.path.basename(m["gpt"]) + "|" + os.path.basename(m["sovits"])


_LAST_CACHE_KEY = ""


def cache_path_for_key(key):
    """按缓存 key（文件名里的 hash）找 wav；非法/不存在返回 ""。

    用途：前端把「这句当初合成用的 key」存进历史（_he.voice.key），重放时直接按 key
    取文件 —— 不用再靠 emotion/参数去猜，重开程序后也能一次命中。
    """
    k = (key or "").strip()
    if not re.match(r"^[0-9a-f]{16,32}$", k):
        return ""
    p = os.path.join(_TTS_CACHE_DIR, k + ".wav")
    return p if os.path.exists(p) else ""


def last_cache_key():
    return _LAST_CACHE_KEY


_CACHE_EMO_VARIANTS = None


def _emo_variants():
    """缓存 key 里可能的情绪标签集合（用来找回「同一句、不同情绪标签」的旧文件）。

    为什么需要：存档里记的 emo 是**当时模型给的标签**（撒娇/哭腔…），而实际合成时
    api_tts 会把拟声句按别的情绪处理 —— 于是同一句音频可能躺在另一个 emo 的 key 下，
    重放却拿存档里的 emo 去算 key，永远不命中，只能重新合成（用户：重开程序最近十条还要等）。
    """
    global _CACHE_EMO_VARIANTS
    if _CACHE_EMO_VARIANTS is None:
        vs = set()
        try:
            vs.update(EMOTION_PARAMS.keys())
        except Exception:
            pass
        try:
            vs.update(EMOTION_ALIAS.keys())
            vs.update(EMOTION_ALIAS.values())
        except Exception:
            pass
        vs.update(["calm", "neutral", "soft", "撒娇", "哭腔", "紧张", "毒舌",
                   "傲娇", "温柔", "生气", "害羞", "平静"])
        vs.discard("")
        _CACHE_EMO_VARIANTS = sorted(vs)
    return _CACHE_EMO_VARIANTS


def find_alt_cache(text, lang, emo):
    """精确 key 没命中时，换各种情绪标签再算一遍 key，找同一句的已有音频。"""
    csig, msig = _cache_ctx()
    for e in _emo_variants():
        if e == emo:
            continue
        try:
            p = _tts_cache_path_ctx(text, lang, e, csig, msig)
        except Exception:
            continue
        if os.path.exists(p):
            return p, e
    return "", ""


def probe_cache(text, lang, emo):
    """**不加载模型、不拿合成锁**，直接按缓存找一段音频；找不到返回 b""。

    api_tts 在 speak_ja 已知时先调这里：重放/重开程序命中的句子立刻返回，
    不会因为另一句正在合成（合成锁被占）而排队等。情绪对不上时按变体找。
    """
    global _LAST_CACHE_KEY
    try:
        if lang == "ja":
            text = normalize_ja_names(text)
            text = _smooth_ja(text)
        if emo in ("calm", "soft", "neutral", "calm(平静)", "soft(温柔)", ""):
            if _looks_like_moan(text):
                emo = "气喘吁吁"
        seen = set()
        cands = [emo]
        try:
            cands += _emo_variants()
        except Exception:
            pass
        csig, msig = _cache_ctx()
        for e in cands:
            if e in seen:
                continue
            seen.add(e)
            try:
                p = _tts_cache_path_ctx(text, lang, e, csig, msig)
            except Exception:
                continue
            if os.path.exists(p):
                try:
                    with open(p, "rb") as f:
                        data = f.read()
                except Exception:
                    continue
                if data:
                    _LAST_CACHE_KEY = os.path.basename(p)[:-4]
                    return data
    except Exception:
        pass
    return b""


def _cache_ctx():
    """一次算出缓存 key 里的「参考音频/权重签名」，批量查 key 时复用（别每个 key 都去 stat/读配置）。"""
    return _char_voice_sig(), _model_sig()


def _tts_cache_path_ctx(text, lang, emo, csig, msig):
    import hashlib
    _prm = EMOTION_PARAMS.get(EMOTION_ALIAS.get(emo, emo)) or EMOTION_PARAMS["neutral"]
    # 有停顿标记的句子换一个 key：旧缓存是"去掉读点、整句 cut0"合成出来的，
    # 直接复用会还是没停顿；没停顿标记的句子 key 不变（重开程序仍能秒放最近十条）。
    _pace = "\u0001p" if _has_pause_mark(text) else ""
    _sig = "%s|%s|%s|%s|%s|%s|%s|%s|%s" % (
        text + _pace, lang, emo, csig, msig, _CACHE_VERSION,
        _prm.get("temperature"), _prm.get("top_k"), _prm.get("top_p"))
    h = hashlib.md5(_sig.encode("utf-8")).hexdigest()[:20]
    return os.path.join(_TTS_CACHE_DIR, h + ".wav")


def _tts_cache_path(text, lang, emo):
    """文本+语种+情绪+参考音频版本 唯一决定一段音频。

    参考音频版本算进 key：导入了新参考音频，旧的缓存就不再命中（否则换了音色
    还是播昨天那段）。
    """
    # 每次现算参考音频目录的签名（两次 stat，很便宜）：刚导入完的那一句也能立刻换新，
    # 不会先命中导入前的旧缓存
    csig, msig = _cache_ctx()
    return _tts_cache_path_ctx(text, lang, emo, csig, msig)


# 每个存档重启后保留的最近语音条数（用户 2026-12-02：3 → 10）。
# 只在「当前角色」的存档里算：缓存 key 里的参考音频 / 权重签名是按当前角色算的。
KEEP_PER_SAVE = 10


def _recent_keep_paths():
    """每个存档最近 KEEP_PER_SAVE 条台词对应的缓存文件（修剪时永远不删）。

    为什么按存档算：用户要求「关掉程序再打开，每个存档最近几句也能立刻重放」。
    以前只按全局最近 3 条保留 —— 那只能覆盖当前在玩的那一档，而且缓存一超 800MB
    就会被删掉一大片（实测一次启动删了 63 个文件），再点重播就变成重新合成。
    这里只读 messages 里的 ja/zh/emo 算 key，不碰存档。
    """
    import json
    keep = set()
    csig, msig = _cache_ctx()          # 目录里几百个候选 key，签名只算一次
    try:
        import characters
        active = characters.active_dir() or ""
        sd = os.path.join(active, "sessions") if active else ""
        if not sd or not os.path.isdir(sd):
            return keep
        for fn in os.listdir(sd):
            if not fn.endswith(".json"):
                continue
            p = os.path.join(sd, fn)
            try:
                if os.path.getsize(p) > 64 * 1024 * 1024:   # 单档异常大就不读
                    continue
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:
                continue
            msgs = d.get("messages") if isinstance(d, dict) else None
            if not isinstance(msgs, list):
                continue
            n = 0
            for m in reversed(msgs):
                if not isinstance(m, dict) or m.get("role") != "assistant":
                    continue
                txt = (m.get("ja") or "").strip()
                if not txt:
                    txt = (m.get("zh") or m.get("content") or "").strip()
                txt = txt.replace("「", "").replace("」", "").replace("『", "").replace("』", "").strip()
                if not txt:
                    continue
                has_kana = any("\u3040" <= c <= "\u30ff" for c in txt)
                if has_kana:
                    try:
                        txt = _smooth_ja(normalize_ja_names(txt))
                    except Exception:
                        pass
                    lang = "ja"
                else:
                    lang = "zh"
                emo = (m.get("emo") or "").strip() or "calm"
                # 1) 历史里存了「这句当初实际用的缓存 key」：直接按 key 保护（最准，
                #    重开程序后重放也按 key 命中，不用再按文字/情绪去猜）
                _v = m.get("voice")
                if isinstance(_v, dict) and _v.get("key"):
                    _kp = cache_path_for_key(_v.get("key"))
                    if _kp:
                        keep.add(_kp)
                # 2) 旧存档没存 key：按参数算，并把**所有已存在的情绪变体**都保护上
                #    （同一句可能因为情绪纠正存在别的 emo key，存档 emo 却是 撒娇/哭腔 → 只算 raw 会漏）
                _emos = {emo}
                try:
                    _emos.update(_emo_variants())
                except Exception:
                    pass
                for _e in _emos:
                    try:
                        _p = _tts_cache_path_ctx(txt, lang, _e, csig, msig)
                        # 精确情绪：即使文件还没写也加（调用方可能随后补写）
                        # 其它变体：只保护真实存在的，避免保护集虚胖
                        if _e == emo or os.path.exists(_p):
                            keep.add(_p)
                    except Exception:
                        continue
                n += 1
                if n >= KEEP_PER_SAVE:
                    break
    except Exception:
        pass
    return keep


def prune_tts_cache(max_mb=800, max_days=45):
    """修剪语音缓存：超过总量按最近使用删，超过天数的也删。

    为什么不再「启动即清空」：合成一句要 3~7 秒，而 key 里已经带了
    「文本 + 语种 + 情绪 + 参考音频版本」—— 换音色、改台词天然不会命中旧档，
    用清空来保证正确性是过度保守，代价是每次开程序后回想重放都要重新合成。
    """
    import time as _t
    try:
        if not os.path.isdir(_TTS_CACHE_DIR):
            return 0
        files = []
        total = 0
        for fn in os.listdir(_TTS_CACHE_DIR):
            p = os.path.join(_TTS_CACHE_DIR, fn)
            if not os.path.isfile(p):
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            files.append((st.st_atime or st.st_mtime, st.st_size, p))
            total += st.st_size
        now = _t.time()
        limit = max(0, int(max_mb)) * 1024 * 1024
        days = max(0, int(max_days)) * 86400
        removed = 0
        # 每个存档最近 KEEP_PER_SAVE 条：按存档算好，后面无论按年龄还是按总量都不删
        protected = set()
        try:
            protected = _recent_keep_paths()
        except Exception:
            protected = set()
        # 先按年龄删
        keep = []
        for atime, size, p in files:
            if p in protected:
                keep.append((atime, size, p))
                continue
            if days and (now - atime) > days:
                try:
                    os.remove(p)
                    removed += 1
                    total -= size
                except OSError:
                    pass
            else:
                keep.append((atime, size, p))
        # 再按总量删（最久没用的先删），但**永远保留**：
        #   ① 每个存档最近 KEEP_PER_SAVE 条；② 全局最近 3 个（兜底）。
        if limit and total > limit:
            keep.sort()
            _n = len(keep)
            for _i, (atime, size, p) in enumerate(keep):
                if total <= limit:
                    break
                if p in protected:
                    continue
                if _i >= _n - 3:          # 最后 3 个（最新用过的）不删
                    continue
                try:
                    os.remove(p)
                    removed += 1
                    total -= size
                except OSError:
                    pass
        if removed:
            try:
                import applog
                applog.log("语音缓存修剪：删了 %d 个文件（每个存档保留最近 %d 条），剩 %.1f MB"
                           % (removed, KEEP_PER_SAVE, total / 1048576.0), "TTS")
            except Exception:
                pass
        return removed
    except Exception:
        return 0


def clear_tts_cache():
    """清空语音缓存（清理面板会调它；启动时不再自动调用，改 prune_tts_cache）"""
    try:
        import shutil
        if os.path.isdir(_TTS_CACHE_DIR):
            shutil.rmtree(_TTS_CACHE_DIR, ignore_errors=True)
    except Exception:
        pass


def _gain_path(wav_path):
    """增益侧车：wav 旁边一个 .gain.json，wav 本身永远不改。"""
    return wav_path + ".gain.json"


def _compress_silences(data, max_gap=0.45, keep=0.32):
    """把句间过长的静音剪短（2026-12-09）。

    用户报「句子之间的停顿太长」：GPT-SoVITS 每段结尾自己会吐一段静音，
    加上我们自己的 fragment_interval，三个短句连起来中间能空 0.8 秒。
    这里只处理 **>= max_gap 的静音段**，压到 keep 秒（保留一点呼吸感），
    首段静音压到 0.25s、尾段压到 0.35s。音频本身不动（只删静音样本）。
    """
    try:
        import array
        import wave
        with wave.open(io.BytesIO(data), "rb") as w:
            sr = w.getframerate()
            ch = w.getnchannels()
            sw = w.getsampwidth()
            params = (ch, sw, sr, w.getnframes(), w.getcomptype(), w.getcompname())
            if sw != 2:
                return data
            raw = w.readframes(w.getnframes())
        a = array.array("h")
        a.frombytes(raw[:len(raw) - (len(raw) % 2)])
        n = len(a) // ch
        if n <= 0:
            return data
        # 每 10ms 一帧求峰值，判静音
        win = max(1, int(sr * 0.01))
        nf = n // win
        peak = max((abs(v) for v in a), default=0)
        if peak <= 0:
            return data
        thr = max(160.0, peak * 0.02)
        quiet = []
        for i in range(nf):
            seg = a[i * win * ch:(i + 1) * win * ch]
            if not seg:
                quiet.append(True)
                continue
            s2 = 0.0
            for v in seg:
                s2 += float(v) * float(v)
            quiet.append((s2 / len(seg)) ** 0.5 < thr)
        # 找静音段（帧索引）
        runs = []
        i = 0
        while i < nf:
            if quiet[i]:
                j = i
                while j < nf and quiet[j]:
                    j += 1
                runs.append((i, j))
                i = j
            else:
                i += 1
        if not runs:
            return data
        keep_frames = max(1, int(keep * sr) // win)
        lead_frames = max(1, int(0.25 * sr) // win)
        tail_frames = max(1, int(0.35 * sr) // win)
        pieces = []
        pos = 0
        changed = False
        for idx, (s, e) in enumerate(runs):
            seg_len = e - s
            if seg_len * win / float(sr) < (max_gap if 0 < idx < len(runs) - 1 else
                                            (0.30 if idx == 0 else 0.40)):
                continue
            want = lead_frames if (idx == 0 and s == 0) else (tail_frames if e == nf else keep_frames)
            if want >= seg_len:
                continue
            changed = True
            pieces.append(a[pos * win * ch:s * win * ch])
            pieces.append(array.array("h", [0]) * (want * win * ch))
            pos = e
        if not changed:
            return data
        pieces.append(a[pos * win * ch:])
        out = array.array("h")
        for p in pieces:
            out.extend(p)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(ch)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(out.tobytes())
        return buf.getvalue()
    except Exception:
        return data


def _wav_peak(data):
    """WAV 字节的峰值（0~32767）。不是 16bit PCM / 解析失败返回 None。

    用来判「这句是不是合成出静音了」（2026-11-22）：正常台词峰值 2 万+，
    坏的那两条只有 300 / 439 —— 播放时就是没声音。
    """
    try:
        import array
        import wave
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getsampwidth() != 2:
                return None
            raw = w.readframes(w.getnframes())
            ch = w.getnchannels() or 1
        a = array.array("h")
        a.frombytes(raw[:len(raw) - (len(raw) % 2)])
        if ch > 1:
            a = a[0::ch]
        return max((abs(v) for v in a), default=0)
    except Exception:
        return None


def _wav_implausible(data, text, speed=1.0):
    """合成结果是不是明显不对（超长 / 大段静音）——2026-12-09。

    用户报「句子之间停顿太长、有时候后半句被吞」。实测同一个「麻理」参考
    （紧张/2021_0079）念同一句 29 字，随机 seed 下 8 次里有 5 次吐出 16~45 秒的
    乱说/拖长音频（正常 5.7~9.6 秒），听起来就是"停顿巨长 + 后半句没了"。
    GPT-SoVITS 偶尔会这样抽风，程序以前只看峰值（不静音就收下并进缓存），
    于是坏音频被永久缓存、每次重播都坏。

    这里按「字数 → 合理时长上限」和「静音占比」把关，返回 (bad, reason)。
    """
    try:
        import array
        import wave
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getsampwidth() != 2:
                return False, ""
            sr = w.getframerate() or 32000
            ch = w.getnchannels() or 1
            raw = w.readframes(w.getnframes())
        a = array.array("h")
        a.frombytes(raw[:len(raw) - (len(raw) % 2)])
        if ch > 1:
            a = a[0::ch]
        dur = len(a) / float(sr)
        if dur <= 0:
            return False, ""
        peak = max((abs(v) for v in a), default=0)
        # 每 20ms 一帧的 RMS，算静音占比（相对峰值）
        win = max(1, int(sr * 0.02))
        nf = len(a) // win
        thr = max(200.0, peak * 0.04)
        quiet = 0
        for i in range(nf):
            seg = a[i * win:(i + 1) * win]
            if max((abs(v) for v in seg), default=0) < thr:
                quiet += 1
        sil = quiet / float(nf) if nf else 0.0
    except Exception:
        return False, ""
    # 合理时长：正常日语约 3~4 字/秒；拟声/喘息句可以慢很多，放宽
    clean = re.sub(r"[\s、。，,.!?！？…「」『』（）()\-—〜~♪☆★]+", "", text or "")
    n = max(1, len(clean))
    exp = n * 0.35 / max(speed or 1.0, 0.5) + 1.5
    if _looks_like_moan(text):
        exp *= 2.5
    if dur > max(8.0, exp):
        return True, "时长异常 %.1fs（%d 字上限约 %.1fs）" % (dur, n, max(8.0, exp))
    if dur > 45.0:
        return True, "时长异常 %.1fs" % dur
    if sil > 0.45:
        return True, "静音占比 %.0f%%" % (sil * 100)
    return False, ""


def _record_gain(wav_path, data):
    """量一次响度，把「到 -16 LUFS 要几个 dB」记在侧车 json 里。

    同一段音频（字节数没变、目标没变）就沿用旧记录，不重复量。
    量不出来（格式不认识 / 静音 / 出错）就返回 None，不影响播放。
    """
    if not wav_path or not data:
        return None
    side = _gain_path(wav_path)
    try:
        old = cache_io.read_json(side, None)
    except Exception:
        old = None
    if (isinstance(old, dict) and old.get("target") == audio_gain.TARGET_LUFS
            and old.get("bytes") == len(data)):
        return old
    try:
        info = dict(audio_gain.probe(data))
    except Exception as e:
        applog.log("响度测量失败：%s" % e, "WARN")
        return None
    info["bytes"] = len(data)
    info["at"] = int(time.time())
    try:
        diag.note("tts", lufs=info.get("lufs"), peak_db=info.get("peak_db"),
                  gain_db=info.get("gain_db"), target=info.get("target"),
                  secs=round(len(data) / 2.0 / max(1, info.get("rate") or 32000), 2))
    except Exception:
        pass
    try:
        os.makedirs(os.path.dirname(side), exist_ok=True)
        with open(side, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False)
    except Exception:
        pass
    try:
        applog.log("TTS 响度：%.1f LUFS / 峰值 %.1f dBFS → 增益 %+.1f dB"
                   % (info.get("lufs") or -99.0, info.get("peak_db") or -99.0,
                      info.get("gain_db") or 0.0), "TTS")
    except Exception:
        pass
    return info


def gain_of_cache(wav_path):
    """读侧车（没有就 None）；给自测 / 调试用。"""
    try:
        d = cache_io.read_json(_gain_path(wav_path), None)
        return d if isinstance(d, dict) else None
    except Exception:
        return None



# 角色名的中文写法 → 日文读音。优先读当前角色文件夹的 pronunciation.json，
# 没有该文件时用下面这份**内置默认表**（WA2 主要人名）。
#
# 2026-12-08：以前「没有 pronunciation.json 就原样送 TTS」——新角色（千晶/小春/麻理）
# 都没这个文件，于是她们台词里的「春希」被 GPT-SoVITS 的 G2P 读错（和纱当年是加了这个
# 文件才对的）。现在默认表兜底，角色文件只用来覆盖/补充自家写法。
_DEFAULT_NAME_PAIRS = {
    "春希": "はるき", "雪菜": "せつな", "冬馬": "とうま", "冬马": "とうま",
    "和紗": "かずさ", "和纱": "かずさ", "千晶": "ちあき", "小春": "こはる",
    "麻理": "まり", "曜子": "ようこ", "武也": "たけや",
    "依緒": "いお", "依绪": "いお", "小木曽": "おぎそ", "小木曾": "おぎそ",
    "美穂子": "みほこ",
}
_NAME_CACHE = {"path": "", "mtime": 0, "pairs": []}


def _name_pairs():
    try:
        import characters
        p = os.path.join(_active_dir() or "", "pronunciation.json")
        mt = os.path.getmtime(p) if os.path.isfile(p) else 0
        if _NAME_CACHE["path"] == p and _NAME_CACHE["mtime"] == mt:
            return _NAME_CACHE["pairs"]
        table = dict(_DEFAULT_NAME_PAIRS)
        if mt:
            import json
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                table.update({str(k): str(v) for k, v in d.items()})
            elif isinstance(d, list):
                for it in d:
                    if isinstance(it, (list, tuple)) and len(it) >= 2:
                        table[str(it[0])] = str(it[1])
                    elif isinstance(it, dict) and it.get("from") and it.get("to"):
                        table[str(it["from"])] = str(it["to"])
        pairs = sorted(table.items(), key=lambda x: -len(x[0]))
        _NAME_CACHE.update({"path": p, "mtime": mt, "pairs": pairs})
        return pairs
    except Exception:
        return sorted(_DEFAULT_NAME_PAIRS.items(), key=lambda x: -len(x[0]))


def _has_pause_mark(text):
    """这句里有没有**必须切段才停得住**的停顿：只认「结巴读点」。

    2026-12-03 修（用户报「现在语音比 11 月差好多，没有抑扬顿挫、没感情了」）：
    12-02 那次为了让「……老、老公大人」有停顿，把「…」也算成停顿标记 ——
    但语料里 96% 的台词都带「…」（和纱 save 40：2300 句里 2206 句），
    结果几乎所有句子都走 cut5 + 0.28 秒切段：一句话被剁成几段、
    每段单独合成、段间塞静音，句子级的语调弧线全没了 —— 听起来就是平、没感情。
    现在只把「结巴/重复的读点」（_smooth_ja 保留下来的「、」）当停顿标记，
    省略号交回模型自己处理（模型本来就会在…处停）；普通句子回到 11 月的 cut5/0.15。
    """
    return bool(text and "、" in text)


def sanitize_ja(text):
    """合成前的字符级兜底（2026-12-04）。

    GPT-SoVITS 对 **U+301C「〜」（波浪线）** 会直接吐空 body（HTTP 200 但 0 字节 →
    上层当失败、这句没声音）。剧本原文里有 281 处这种波浪线，是「很多语句没成功
    合成语音」的主要来源之一。换成同形的全角 U+FF5E「～」就能正常念（实测）。
    界面显示的原文不动，只改送进模型的这一份。
    """
    if not text:
        return text
    return str(text).replace("\u301c", "\uff5e")


def _smooth_ja(text):
    """日语朗读前的「去读点」清理（2026-11-24 用户报「一句词一段词地吐」）。

    模型写的日语几乎每个词后面都带「、」（"宝物、ね。……そう、呼べるのは、まだ、先の話だろ"），
    GPT-SoVITS 把「、」当停顿、cut5 又会按标点切段 —— 于是一句话被切成十几个碎片，
    每段之间还插 fragment_interval 的静音，听起来就是"一顿一顿地吐词"。
    实测同一句（32 字）：
        原句 cut5  → 12.9 秒，11 段长停顿（共 5.6 秒）
        去读点 cut5 → 6.3 秒，3 段停顿（共 1.2 秒）
    所以合成前把**词间读点**去掉；句末「。！？」和「……」留着（那是句间停顿，正常）。

    2026-12-02 补充：结巴 / 重复里的「、」是**真停顿**（读点前后同一个字，例如「そ、そう」），
    不能一起去 —— 去了就变成"老老公"，用户报「这种句子中间本来应该有停顿，结果完全没有」。
    这里只保留「读点前后是同一个字」的那种（重复/结巴），其余词间读点照旧去掉。
    """
    if not text:
        return text
    text = sanitize_ja(text)
    # 1) 先给「停顿型读点」打保护标记：前面一个字和后面一个字相同（老、老 / だ、だ）
    s = re.sub(r"(.)[、，,](?=\1)", lambda m: m.group(1) + "\u0001", text)
    # 2) 其余词间读点去掉（2026-11-24 的"一顿一顿"就是它们造成的）
    s = s.replace("、", "").replace("，", "").replace(",", "")
    # 3) 标记还原成读点，让模型在这里停
    s = s.replace("\u0001", "、")
    # 连续句子标点收敛（"。。。！"→"。"），别让模型在那里拖长
    s = re.sub(r"[。．!?！？]{2,}", lambda m: m.group(0)[0], s)
    # 日文里的空格会让模型断词，去掉（换行也同样处理）
    s = re.sub(r"[ \t\r\n]+", "", s)
    return s


def normalize_ja_names(text):
    """按角色 pronunciation.json 把名字换成假名；界面文字不变。"""
    if not text:
        return text
    for a, b in _name_pairs():
        if a in text:
            text = text.replace(a, b)
    return text


def _ref_by_name(ref):
    """逐句指定参考音频：'情绪/文件名.wav'（相对当前角色 voice/）→ (wav 路径, prompt 文本)。"""
    if not ref:
        return "", ""
    root = refs_dir()
    parts = [x for x in str(ref).replace("\\", "/").split("/") if x and x not in (".", "..")]
    if len(parts) != 2:
        return "", ""
    p = os.path.abspath(os.path.join(root, parts[0], parts[1]))
    if not p.startswith(os.path.abspath(root) + os.sep) or not p.lower().endswith(".wav") or not os.path.isfile(p):
        return "", ""
    txt = p[:-4] + ".txt"
    pt = ""
    if os.path.isfile(txt):
        try:
            pt = io.open(txt, encoding="utf-8", errors="ignore").read().strip()
        except Exception:
            pt = ""
    return p, pt


def synthesize(text, lang="zh", timeout=SYNTH_TIMEOUT_S, emo="neutral", char="", ref=""):
    """返回 wav 字节；失败返回 None

    合成串行：GPT-SoVITS 的 api 同时来两个请求会抢模型，这里排队；
    排队时先看缓存，同一句重复播不会重复合成。
    """
    global _ready, _voice_char, _refs_sig
    # 注意：这里不再要求「共享进程已就绪」——角色的常驻进程（池）自己就能合成。
    # 共享进程只是 fallback，起来之前/没起来的角色走 _ensure_char_model 会返回失败。
    # 整段（覆盖角色 → 切权重 → 选参考 → 合成）都放在同一把锁里，
    # 否则两个角色并发合成时会串成「和纱的权重 + 雪菜的参考」。
    with _synth_lock:
        _prev_char = _voice_char
        if char and char != _prev_char:
            _voice_char = char
            _refs_sig = ""          # 强制重扫该角色的参考音频
        # 进程池：这个角色有常驻服务就直接用，不用切权重
        _port = 0
        if char:
            try:
                _port = _server_for(char) or 0
            except Exception:
                _port = 0
        try:
            data = _synthesize_inner(text, lang, timeout, emo, port=_port, ref_override=ref)
            if not data and _port:
                # 这个角色的常驻进程不可用（显存不够 / 加载失败）：
                # 标记它，之后这个角色一律走共享进程（切权重）。
                try:
                    _SERVERS[_char_key(char)]["bad"] = True
                    import applog
                    applog.log("语音进程池：%s 的进程不可用，改用共享进程" % char, "WARN")
                except Exception:
                    pass
                data = _synthesize_inner(text, lang, timeout, emo, port=0)
            return data
        finally:
            if char:
                _voice_char = _prev_char
                _refs_sig = ""


def _synthesize_inner(text, lang, timeout, emo, port=0, ref_override=""):
    global _last_err, _ready, _LAST_CACHE_KEY
    if lang == "ja":
        text = normalize_ja_names(text)
        text = _smooth_ja(text)          # 去词间读点：不然一句被切成十几段（见函数注释）
    if emo in ("calm", "soft", "neutral", "calm(平静)", "soft(温柔)", ""):
        if _looks_like_moan(text):
            emo = "气喘吁吁"
            try:
                import applog
                applog.log("情绪纠正：纯拟声句按 气喘吁吁 选参考音频（原标签 %s）" % (emo,), "TTS")
            except Exception:
                pass
    try:
        _cp = None if ref_override else _tts_cache_path(text, lang, emo)
    except Exception:
        _cp = None
    try:
        _LAST_CACHE_KEY = os.path.basename(_cp)[:-4] if _cp else ""
    except Exception:
        _LAST_CACHE_KEY = ""
    if True:      # 锁已经在 synthesize() 外层拿过（Lock 不可重入）
        # **先看缓存**：key 里已经有参考音频/模型/参数的签名，不需要加载权重就能算出来。
        # 以前是先 _ensure_char_model() 再看缓存 —— 进程池不可用（某角色进程挂了）时，
        # 回想里点一句已经合成过的台词，也要先把共享进程的权重切过来（3~7 秒），
        # 用户看到的就是「重放又要重新加载」。
        if _cp:
            try:
                if os.path.exists(_cp):
                    with open(_cp, 'rb') as _f:
                        _cached = _f.read()
                    if _cached:
                        diag.count("tts.hit")
                        try:
                            import applog
                            applog.log("TTS 缓存命中：len=%d emo=%s key=%s"
                                       % (len(text), emo, os.path.basename(_cp)[:8]), "TTS")
                        except Exception:
                            pass
                        _record_gain(_cp, _cached)      # 侧车缺了就补一份，下次直接读
                        return _cached
            except Exception:
                pass
        # 精确没命中：同一句可能躺在别的情绪标签下（拟声句纠正 / 旧存档标签不一致）。
        # 只多算几个 hash，能省掉 3~15 秒重新合成。
        try:
            if ref_override:
                raise ValueError("ref override")
            _alt_p, _alt_e = find_alt_cache(text, lang, emo)
        except Exception:
            _alt_p, _alt_e = "", ""
        if _alt_p:
            try:
                with open(_alt_p, 'rb') as _f:
                    _cached = _f.read()
                if _cached:
                    diag.count("tts.hit_alt")
                    _LAST_CACHE_KEY = os.path.basename(_alt_p)[:-4]
                    try:
                        import applog
                        applog.log("TTS 缓存命中（情绪变体 %s→%s）len=%d key=%s"
                                   % (emo, _alt_e, len(text), _LAST_CACHE_KEY[:8]), "TTS")
                    except Exception:
                        pass
                    _record_gain(_alt_p, _cached)
                    return _cached
            except Exception:
                pass
        # 没有缓存才需要权重：没走进程池时要先把当前角色的权重切过来
        if not port and not _ensure_char_model():
            return None
        diag.count("tts.miss")
        prm = EMOTION_PARAMS.get(EMOTION_ALIAS.get(emo, emo)) or EMOTION_PARAMS["neutral"]
        # 按情绪挑参考音频；参数也跟着情绪走（一条都没有就别合成，交给上层回报）
        # 2026-11-22：拟声/喘息句有时会合成出**静音**（实测两条 0.68 秒、峰值 300/439，
        # 正常台词峰值 2 万+）。原因多是用「一句完整台词」的参考去念拟声句 ——
        # 模型直接摆烂吐静音。所以这里：静音不算成功，换一条参考重试（最多 3 条），
        # 三次都静音就返回 None（前端只显示文字），并且**不写缓存** —— 否则这句永远哑。
        _tried = set()
        _last_silent = None
        _last_bad = ""
        for _attempt in range(4):
            if ref_override:
                ref_path, ref_text = _ref_by_name(ref_override)
            elif _attempt >= 3:
                # 最后兜底：本情绪挑出来的参考连续抽风时，换 calm 参考再试一次
                # （2026-12-09：紧张的参考念长句时随机吐出 16~45 秒乱说，见 _wav_implausible）
                ref_path, ref_text = pick_ref("calm", target=text)
            else:
                ref_path, ref_text = pick_ref(emo, target=text)
            if not ref_path:
                return None
            if ref_path in _tried and len(_tried) >= 3:
                break
            _tried.add(ref_path)
            try:
                global _last_ref
                _last_ref = ref_path
            except Exception:
                pass
            try:
                import applog
                _mdl = _character_tts() or {}
                applog.log("TTS 合成请求：%d 字，角色=%s 权重=%s 参考=%s/%s（%s）"
                           % (len(text), os.path.basename(_active_dir() or "?"),
                              os.path.basename(_mdl.get("gpt") or "(底模)"),
                              os.path.basename(os.path.dirname(ref_path)),
                              os.path.basename(ref_path), (ref_text or "")[:16]), "TTS")
            except Exception:
                pass
            q = urllib.parse.urlencode({
                "text": text,
                "text_lang": lang,
                "ref_audio_path": ref_path,
                "prompt_text": ref_text,
                "prompt_lang": "ja",
                "top_k": prm["top_k"],
                "top_p": prm["top_p"],
                "temperature": prm["temperature"],
                # 短句整句合成：cut5 会把「〜して、〜」从词中间切开，被切断的实词会丢。
                # 2026-11-24：日语已经在上游去掉词间读点（_smooth_ja），这里只剩句末标点，
                # 用 cut5 按句子切、再配 0.15 的句间停顿，比原来 0.3 的一顿一顿更连贯。
                # 2026-12-02：省略号 / 保留下来的结巴读点要切段才会真的停（cut0 会连读）。
                "text_split_method": (
                    "cut5" if (lang == "ja" and _has_pause_mark(text))
                    else ("cut5" if (lang == "ja" and re.search(r"[。！？]", text))
                          else ("cut0" if len(text) <= 40 else "cut5"))),
                # 句间静音：省略号/结巴停顿给长一点（0.28s），普通句间 0.15 保持连贯
                "fragment_interval": (0.28 if (lang == "ja" and _has_pause_mark(text)) else 0.15),
                "batch_size": 1,
                "speed_factor": prm["speed_factor"],
            })
            try:
                # 第一次合成要加载模型，给足时间
                # port=0 时保持老调用形状（自测里 _post 是被替换的桩函数，不接受新参数）
                if port:
                    _data = _post("/tts?" + q, timeout=timeout, port=port)
                else:
                    _data = _post("/tts?" + q, timeout=timeout)
            except Exception as e:
                _last_err = "合成失败: %s" % e
                # 连不上 / 超时 = 服务像是挂了：标记未就绪，下次请求会重新拉起。
                # （HTTP 4xx/5xx 说明服务还活着，只是这句没合成出来，不重拉）
                if isinstance(e, urllib.error.HTTPError):
                    pass
                elif isinstance(e, (urllib.error.URLError, OSError)):
                    _ready = False
                return None
            if not _data:
                # GPT-SoVITS 出错/被挤爆时返回的是**空 body**（不是 HTTP 错误）。
                # 以前这里直接 return None → 这一句永远没声音；现在换一条参考再试，
                # 并记日志（排查「很多语句没合成出来」时能对上是哪一句）。
                _last_err = "语音服务返回空响应"
                try:
                    import applog
                    applog.log("TTS 合成返回空（参考 %s/%s，第 %d 次），换参考重试"
                               % (os.path.basename(os.path.dirname(ref_path)),
                                  os.path.basename(ref_path), _attempt + 1), "WARN")
                except Exception:
                    pass
                if _attempt < 3:
                    continue
                return None
            _peak = _wav_peak(_data)
            if _peak is None or _peak >= SILENT_PEAK:
                # 峰值正常不代表没问题：GPT-SoVITS 偶尔会吐「十几到几十秒」的乱说/拖长，
                # 听起来就是句间停顿巨长、后半句像被吞了。这种也换参考重试、且不进缓存。
                _bad, _why = _wav_implausible(_data, text, prm.get("speed_factor") or 1.0)
                if _bad:
                    _last_bad = _why
                    try:
                        import applog
                        applog.log("TTS 合成结果异常：%s（参考 %s/%s，第 %d 次），换参考重试"
                                   % (_why, os.path.basename(os.path.dirname(ref_path)),
                                      os.path.basename(ref_path), _attempt + 1), "WARN")
                    except Exception:
                        pass
                    if _attempt < 3:
                        continue
                    _last_err = "合成结果异常（%s）" % _why
                    return None
                _last_bad = ""
                _last_silent = None
                break
            # 静音：换一条参考再来一次（不进缓存）
            _last_silent = _peak
            try:
                import applog
                applog.log("TTS 合成出来是静音（峰值 %d，参考 %s/%s），换参考重试（第 %d 次）"
                           % (_peak, os.path.basename(os.path.dirname(ref_path)),
                              os.path.basename(ref_path), _attempt + 1), "WARN")
            except Exception:
                pass
        if _last_silent is not None:
            _last_err = "合成出来是静音（换了几条参考都不行）"
            try:
                import applog
                applog.log("TTS 放弃合成：连续静音（峰值 %d），这句先只显示文字" % _last_silent, "WARN")
            except Exception:
                pass
            return None
        if _last_bad:
            try:
                import applog
                applog.log("TTS 放弃合成：结果异常（%s），这句先只显示文字" % _last_bad, "WARN")
            except Exception:
                pass
            return None
        # 句间长静音剪短（用户报「句子之间停顿太长」）
        try:
            if _data:
                _data = _compress_silences(_data)
        except Exception:
            pass
        try:
            if _data and _cp:
                diag.count("tts.render")
                os.makedirs(os.path.dirname(_cp), exist_ok=True)
                with open(_cp, 'wb') as _f:
                    _f.write(_data)
                _record_gain(_cp, _data)            # 增益记在侧车，wav 不动
        except Exception:
            pass
        return _data


def stop():
    global _proc, _ready
    if _proc is not None:
        try:
            _proc.terminate()
        except Exception:
            pass
        _proc = None
    # 进程池里的角色进程也要收掉：以前只 terminate 共享进程，
    # 池子里的子进程会一直挂着占端口，下次启动又撞端口（实测 9882 留下过孤儿）
    for _k, _ent in list(_SERVERS.items()):
        _p = _ent.get("proc")
        if _p is not None:
            try:
                _p.terminate()
                _p.wait(timeout=5)
            except Exception:
                try:
                    _p.kill()
                except Exception:
                    pass
        elif _ent.get("adopted"):
            # 复用的旧进程（proc 为 None）：按端口找 pid 收掉，否则下次启动又留一堆
            try:
                _pid = _pid_on_port(_ent.get("port") or 0)
                if _pid and _pid != os.getpid():
                    _kill_pid(_pid)
            except Exception:
                pass
    _SERVERS.clear()
    _ready = False


atexit.register(stop)


def status():
    return {"available": available(), "ready": _ready, "error": _last_err}

