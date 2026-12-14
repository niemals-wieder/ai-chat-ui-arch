/* voice.js —— 从 game.js 搬出的功能块（逻辑未改）
 * 挂载：WA2.voice；同时同步到 window 以兼容旧调用。
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = (WA2.util && WA2.util.$) || function (id) { return document.getElementById(id); };
  /* 桥接：emoOf 还在 game.js（全局函数），语音对象由本模块持有 */
  var emoOf = function (t) { return window.emoOf ? window.emoOf(t) : "calm"; };
  var ttsAudio = null;
  function _tts(v) { if (v !== undefined) ttsAudio = v; return ttsAudio; }

  /* ---------- 播放代次 / 请求去重 ----------
     「上一句没说完下一句就开始」的根因（2026-12-04 修）：
     fetchVoice 是异步的，A 句请求发出去后服务端要合成几秒；用户已经点到 B 句时，
     stopSpeak 只能停「已经拿到的 audio」，A 的请求晚一秒回来仍会 new Audio + play ——
     于是 A、B 两句一起响。现在每次 stopSpeak/换句都 ++_speechGen，
     异步回来的结果 gen 对不上就直接丢弃（不播）。
     同一条 URL 同时只发一次请求（预取和正式播放共用），避免重复合成。 */
  var _speechGen = 0;
  var _playCtrls = [];          /* 正在进行的「要播」请求，停的时候 abort */
  var _blobCache = {};          /* url -> {p: Promise<Blob>, at: ms}，同一条音频不重复合成 */
  var _BLOB_TTL = 180000, _BLOB_MAX = 40;

  function _cacheGet(url) {
    var c = _blobCache[url];
    if (c && (Date.now() - c.at) < _BLOB_TTL) return c.p;
    if (c) delete _blobCache[url];
    return null;
  }

  function _cacheSet(url, p) {
    _blobCache[url] = { p: p, at: Date.now() };
    var ks = Object.keys(_blobCache);
    if (ks.length > _BLOB_MAX) {
      for (var i = 0; i <= ks.length - _BLOB_MAX; i++) delete _blobCache[ks[i]];
    }
    return p;
  }

  function _cacheDel(url) { try { delete _blobCache[url]; } catch (e) {} }

  function _fetchBlob(url, ctrl) {
    return fetch(url, ctrl ? { signal: ctrl.signal } : {})
      .then(function (r) {
        if (!r.ok) throw new Error("tts " + r.status);
        var key = "";
        try { key = r.headers.get("X-TTS-Cache-Key") || ""; } catch (e) {}
        return r.blob().then(function (blob) { return { blob: blob, key: key, url: url }; });
      });
  }

  function _makeAudio(blob) {
    var u = URL.createObjectURL(blob);
    var a = new Audio(u);
    a.onended = function () { try { URL.revokeObjectURL(u); } catch (e) {} };
    return a;
  }

  function _abortPlayCtrls() {
    var list = _playCtrls.slice();
    _playCtrls.length = 0;
    list.forEach(function (c) { try { c.abort(); } catch (e) {} });
  }

  function currentVoiceLang() {
    /* 每次都用最新设置（环境设置 → 配音语言，切换后下一句立即生效）。
       默认 ja（贴近原版声线）；只有明确选「中文」才走中文字幕合成。 */
    try {
      var v = localStorage.getItem("app_voiceLang") || window.voiceLang || "ja";
      return v === "zh" ? "zh" : "ja";
    } catch (e) {
      return "ja";
    }
  }

  /* 读档 / 外部需要重置情绪时走这里，别再直接写全局 */
  function setEmotion(e) {
    window.__lastEmo = (e || '') + '';
    return window.__lastEmo;
  }

  function stopSpeak() {
    _speechGen++;                 /* 之前发出去的合成请求全部作废（回来也不播） */
    _abortPlayCtrls();
    try { if (_voiceResolve) { _voiceResolve(false); _voiceResolve = null; } } catch (e) {}
    if (ttsAudio) { try { ttsAudio.pause(); } catch (e) {} ttsAudio = null; }
    _devState = null;
  }

  /* ---------- 音频设备变化（#7）----------
     拔耳机 / 切蓝牙之后，正在播的 <audio> 还挂在已经不存在的设备上：
     记下位置、暂停；设备重建完再从原位置续播。续不上由调用方提示「重播这句」。 */
  var _devState = null;

  function suspendForDevice() {
    if (!ttsAudio) return false;
    try {
      _devState = { t: ttsAudio.currentTime || 0, playing: !ttsAudio.paused };
      ttsAudio.pause();
    } catch (e) {
      _devState = null;
      return false;
    }
    return !!(_devState && _devState.playing);
  }

  function resumeAfterDevice() {
    var st = _devState;
    _devState = null;
    if (!st || !ttsAudio) return Promise.resolve(false);
    var a = ttsAudio;
    return new Promise(function (resolve) {
      try {
        if (st.t > 0) { try { a.currentTime = st.t; } catch (e) {} }
        try { a.volume = voiceVolume(); } catch (e) {}
        var p = a.play();
        if (p && p.then) p.then(function () { resolve(true); }).catch(function () { resolve(false); });
        else resolve(true);
      } catch (e) {
        resolve(false);
      }
    });
  }

  /** 合成语音并返回 Audio（失败或超时返回 null） */
  /* 这次合成该用哪个情绪参考：只用**这一行自己的**情绪标签，前端不自己升级情绪。 */
  function emoFor(text) {
    var e = (window.__lastEmo || (window.emoOf ? window.emoOf(text) : "") || "").trim();
    return e;
  }

  /* 这句该按什么语言合成：
     · 有日文原文（speak_ja）→ ja；
     · 传进来的本身就是日语原文（单角色对话）→ ja；
     · 只有中文字幕、没有日语原文 → zh（以前这里见到 speaker 就返回 ja，
       「中文字幕」被当成日语念，出来就是胡言乱语）。 */
  function voiceLangFor(text, speaker, jaText) {
    /* 菜单「配音语言 = 中文」优先：用中文字幕合成，不再优先日语原文。
       （以前这里先判 __speakJa，导致菜单切中文永远不生效：用户 2026-12-05 报） */
    if (currentVoiceLang() === "zh") return "zh";
    if (window.__speakJa) return "ja";
    if (jaText) return "ja";
    if (WA2.util && WA2.util.hasKana && WA2.util.hasKana(text)) return "ja";
    if (speaker) return "zh";
    return "ja";
  }

  /* 说话人 → &char=xxx（队列里别人的台词要用他自己的音色） */
  function charQ(speaker) {
    var s = (speaker || "").trim();
    return s ? "&char=" + encodeURIComponent(s) : "";
  }

  function fetchVoice(text, timeoutMs, speaker, jaOverride) {
    if (!ttsOn) return Promise.resolve(null);
    var _lang = voiceLangFor(text, speaker, jaOverride);
    var _emo = emoFor(text);
    /* 把这次真正用到的参数记下来：回想重放要原样复用，否则参数一漂就缓存未命中
       （用户报「同一句话重放还要等加载」）。 */
    var _req = { t: text, l: _lang, e: _emo, c: speaker || "",
                 ref: String(window.__voiceRef || "").trim() };
    try { window.__lastVoiceReq = _req; } catch (e) {}
    var _spJa = (jaOverride !== undefined ? jaOverride : window.__speakJa);
    if (_lang === "zh") _spJa = "";
    /* 逐句匹配里指定的参考音频（没指定就是空，走原来的按情绪挑） */
    var _refQ = "";
    try { if (window.__voiceRef) _refQ = "&ref=" + encodeURIComponent(String(window.__voiceRef)); } catch (e) {}   /* 中文配音：后端见到 speak_ja 会强制改回日语，必须去掉 */
    var _url = "/api/tts?text=" + encodeURIComponent(text) + "&lang=" + _lang +
               "&emotion=" + encodeURIComponent(_emo) + charQ(speaker) +
               _refQ +
               (_spJa ? "&speak_ja=" + encodeURIComponent(_spJa) : "");
    var gen = _speechGen;
    return new Promise(function (resolve) {
      var tries = 0, finished = false, timer = null, retrying = false;
      function finish(a) {
        if (finished) return;
        finished = true;
        if (timer) { clearTimeout(timer); timer = null; }
        resolve(a);
      }
      function go() {
        retrying = false;
        if (gen !== _speechGen) return finish(null);   /* 已经换句：这个请求作废 */
        /* 超时预算：稳态 1~3 秒一句，但服务端排队/冷启动时要等；别无限等 */
        var budget = (tries > 0) ? 45000
          : (timeoutMs && timeoutMs > 0) ? timeoutMs
          : Math.min(30000, 8000 + (text || "").length * 400);
        var shared = _cacheGet(_url);
        var ctrl = null, p;
        if (shared) {
          p = shared;                                  /* 预取/上一次已发出：共用，不重复合成 */
        } else {
          ctrl = (typeof AbortController !== "undefined") ? new AbortController() : null;
          if (ctrl) _playCtrls.push(ctrl);
          p = _cacheSet(_url, _fetchBlob(_url, ctrl));
        }
        timer = setTimeout(function () {
          timer = null;
          if (ctrl) { try { ctrl.abort(); } catch (e) {} }
          if (gen !== _speechGen) return finish(null);
          if (tries === 0) {
            /* 第一次超时：服务端多半还在合成（长句 10~20 秒）。再请求一次，
               它会排在合成锁后面，等前一次写进缓存后立刻命中 —— 通常这一下就有声了。
               （旧代码这里 done 已经置 true，于是重试分支永远进不去 —— 白写了。） */
            tries = 1;
            retrying = true;
            _cacheDel(_url);
            console.warn("[voice] 合成超时，重试一次：", (text || "").slice(0, 20));
            setTimeout(go, 700);
            return;
          }
          finish(null);
        }, budget);
        p.then(function (rec) {
          if (ctrl) { var _i = _playCtrls.indexOf(ctrl); if (_i >= 0) _playCtrls.splice(_i, 1); }
          if (timer) { clearTimeout(timer); timer = null; }
          if (!rec || !rec.blob) return finish(null);
          if (gen !== _speechGen) return finish(null);   /* 旧句的音频：丢弃，绝不播 */
          if (rec.key) { try { _req.key = rec.key; } catch (e) {} }
          var a = _makeAudio(rec.blob);
          try { a.volume = voiceVolume(); } catch (e) {}
          finish(a);
        }, function () {
          if (ctrl) { var _j = _playCtrls.indexOf(ctrl); if (_j >= 0) _playCtrls.splice(_j, 1); }
          if (retrying) return;                          /* 超时重试进行中，别把 Promise 提前结掉 */
          if (timer) { clearTimeout(timer); timer = null; }
          if (gen !== _speechGen) { _cacheDel(_url); return finish(null); }
          _cacheDel(_url);                               /* 失败的不留在缓存里，下一次可以重试 */
          finish(null);
        });
      }
      go();
    }).then(function (a) {
      /* 请求失败时别静默：语音服务没起来提示一次（同一局里不反复弹） */
      if (!a && !window.__voiceWarned) {
        window.__voiceWarned = true;
        if (window.__saveHint) window.__saveHint("语音暂时不可用，先显示文字");
      }
      return a;
    });
  }

  /* 语音预热出口（wt-replay 用）：只把音频合成进浏览器缓存，不播放。
     和 fetchVoice 共用同一个 URL 缓存 —— 预取和正式播放不会重复请求、重复合成。 */
  function prefetchUrl(url) {
    if (!url) return Promise.resolve(null);
    var shared = _cacheGet(url);
    if (shared) return shared;
    var p = _cacheSet(url, _fetchBlob(url));
    /* 预取失败（网络/服务 5xx）：把失败的 Promise 从缓存里摘掉，别让正式播放拿到它 */
    p.catch(function () { _cacheDel(url); });
    return p;
  }


  /* ---------- 开场白语音 ---------- */
  function waitTtsReady(cb, tries) {
    if (!ttsOn) return;
    fetch("/api/voice/ok", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d && d.ready) cb();
        else if (tries > 0) setTimeout(function () { waitTtsReady(cb, tries - 1); }, 1000);
      })
      .catch(function () {
        if (tries > 0) setTimeout(function () { waitTtsReady(cb, tries - 1); }, 1000);
      });
  }

  /* Promise 版「等语音服务就绪」：重演/自动播放开始前用。

     2026-12-08 用户报「从某一句开始重播，点自动播放播到后面就没声音了」：
     语音进程刚重启时要加载 30~60 秒，这期间 /api/tts 返回 503（语音进程加载中），
     重演不等它 —— 一句接一句地翻，全都没声。这里先等就绪再开始播，
     宁可多等一会儿，也别让整段剧情静音；超时（默认 90 秒）也放行，不卡死。
  */
  function whenReady(maxSec) {
    var ms = Math.max(1000, (maxSec || 90) * 1000);
    var t0 = Date.now();
    var f = (typeof fetch !== "undefined") ? fetch : null;
    return new Promise(function (resolve) {
      if (!ttsOn || !f) return resolve(false);
      var hinted = false;
      (function poll() {
        f("/api/voice/ok", { cache: "no-store" })
          .then(function (r) { return r.json(); })
          .then(function (d) {
            if (d && d.ready) return resolve(true);
            if (!hinted) {
              hinted = true;
              try {
                if (window.__toast) window.__toast("语音进程加载中，就绪后自动开始（约 30~60 秒）", 3200);
              } catch (e) {}
            }
            if (Date.now() - t0 > ms) return resolve(false);
            setTimeout(poll, 1200);
          })
          .catch(function () {
            if (Date.now() - t0 > ms) return resolve(false);
            setTimeout(poll, 1200);
          });
      })();
    });
  }

  /* zh：这一句的中文字幕（配音语言 = 中文时念它；不传就退回日语原文） */
  function speakLineJa(ja, emo, speaker, zh) {
    if (!ttsOn) return;
    var clean = (ja || "").replace(/^[「『]|[」』]$/g, "").trim();
    var zhClean = (zh || "").replace(/^[「『]|[」』]$/g, "").trim();
    if (!clean && !zhClean) return;
    window.__speakJa = clean;
  window.__lastEmo = emo || window.__lastEmo || "soft";
    var txt = (currentVoiceLang() === "zh" && zhClean) ? zhClean : clean;
    waitTtsReady(function () { speakReply(txt, null, speaker); }, 60);
  }

  /* 播放并**等它真正播完**再 resolve —— 自动播放靠这个避免"语音没说完就下一句"。
      onStart：音频真正开始播放时回调一次，文字/立绘要跟它同时出，
     不能等播完（否则就是「语音响了，字还没出」）。
     以前这里监听 pause 就收尾：长句被浏览器暂停/切走时会提前 resolve，
     自动播放就会在上一句没播完时开下一句（用户 2026-12-03 报）。
     现在只在 ended / error / stopSpeak / 兜底超时（时长+3 秒）时收尾。 */
  function speakReply(text, onStart, speaker) {
    stopSpeak();
    return fetchVoice(text, 0, speaker).then(function (a) {
      return new Promise(function (resolve) {
        if (!a) { resolve(false); return; }
        ttsAudio = a;
        var done = false, timer = null;
        function fin(ok) {
          if (done) return;
          done = true;
          if (timer) { clearTimeout(timer); timer = null; }
          if (_voiceResolve === fin) _voiceResolve = null;
          try { if (ttsAudio === a) ttsAudio = null; } catch (e) {}
          resolve(ok);
        }
        _voiceResolve = fin;          /* stopSpeak 里用它收尾，别让 Promise 挂着 */
        try { a.volume = voiceVolume(); } catch (e) {}
        var fired = false;
        function fire() {
          if (fired) return;
          fired = true;
          try { onStart && onStart(); } catch (e) {}
        }
        /* 兜底：拿到时长就按「时长+3 秒」；还没拿到先给 180 秒的宽松上限 */
        function arm(sec) {
          if (timer) clearTimeout(timer);
          timer = setTimeout(function () { fin(true); }, Math.max(5, sec) * 1000);
        }
        arm(180);
        if (isFinite(a.duration) && a.duration > 0) arm(a.duration + 3);
        else a.addEventListener("loadedmetadata", function () {
          if (isFinite(a.duration) && a.duration > 0) arm(a.duration + 3);
        }, { once: true });
        a.addEventListener("playing", fire, { once: true });   /* 真正开始出声 */
        a.addEventListener("ended", function () { fin(true); }, { once: true });
        a.addEventListener("error", function () { fin(false); }, { once: true });
        try {
          var pr = a.play();
          if (pr && pr.then) pr.then(fire, function () { fin(false); });
        } catch (e) { fin(false); }
      });
    });
  }

  /* 长句按句读切成几段分别合成、中间留一点静音：GPT-SoVITS 对整段长句经常一口气念完，
     逗号处没有停顿（用户 2026-12-03 报「句子中间完全没有停顿」）。
     只给导入剧本回放用（聊天短句不切）。
     2026-12-03 二改：用户又说「比 11 月差、没有抑扬顿挫」——切太碎会把句子语调拆散，
     所以**短句不切**（<24 字整句合成），长句最多切 2 段（原来是 4 段）。 */
  function splitChunks(text) {
    var s = String(text || "").replace(/^[「『]+|[」』]+$/g, "").trim();
    if (!s) return [];
    if (s.length < 24) return [s];                 /* 短句：保住整句语调 */
    var parts = [], cur = "";
    for (var i = 0; i < s.length; i++) {
      var ch = s.charAt(i);
      cur += ch;
      if ("、，,；;".indexOf(ch) >= 0) { parts.push(cur); cur = ""; }
    }
    if (cur) parts.push(cur);
    var out = [];
    parts.forEach(function (p) {
      if (out.length && p.length < 8) out[out.length - 1] += p;   /* 太短的段并进前一段 */
      else out.push(p);
    });
    while (out.length > 2) {                                      /* 最多 2 段 */
      var bi = 0;
      for (var k = 1; k < out.length - 1; k++) if (out[k].length < out[bi].length) bi = k;
      out.splice(bi, 2, out[bi] + out[bi + 1]);
    }
    return out;
  }

  /* 按句读分段播放；每段之间停 170ms。整句 = 一段时退回 speakReply。
     流水线：第 N 段开始播时就去合成第 N+1 段，段间不会卡出一个合成时长。
     只给导入剧本回放用（聊天短句不切）。 */
  function speakReplyChunks(text, onStart, speaker) {
    var chunks = splitChunks(text);
    if (chunks.length <= 1) return speakReply(text, onStart, speaker);
    stopSpeak();
    return new Promise(function (resolve) {
      var done = false, idx = 0;
      var audios = [];              /* 下标 → Audio / "PENDING" / null */
      function fin(ok) {
        if (done) return;
        done = true;
        if (gapTimer) { clearTimeout(gapTimer); gapTimer = null; }
        if (chunkTimer) { clearTimeout(chunkTimer); chunkTimer = null; }
        if (_voiceResolve === fin) _voiceResolve = null;
        try { if (ttsAudio) ttsAudio.pause(); } catch (e) {}
        ttsAudio = null;
        resolve(ok);
      }
      _voiceResolve = fin;
      var fired = false;
      function fire() {
        if (fired) return;
        fired = true;
        try { onStart && onStart(); } catch (e) {}
      }
      function prefetch(k) {
        if (done || k >= chunks.length) return;
        if (audios[k] !== undefined) return;
        audios[k] = "PENDING";
        fetchVoice(chunks[k], 0, speaker, chunks[k]).then(function (a) {
          if (done) return;
          audios[k] = a || null;
          if (a) { try { a.volume = voiceVolume(); } catch (e) {} }
        }).catch(function () { if (!done) audios[k] = null; });
      }
      function playFrom(k) {
        if (done) return;
        if (k >= chunks.length) return fin(true);
        prefetch(k);
        prefetch(k + 1);            /* 边播边合成下一段 */
        var a = audios[k];
        if (a === "PENDING" || a === undefined) { setTimeout(function () { playFrom(k); }, 60); return; }
        if (!a) return playFrom(k + 1);     /* 这一段合成失败：跳过，别把整句卡住 */
        audios[k] = null;
        ttsAudio = a;
        if (chunkTimer) clearTimeout(chunkTimer);
        function arm(sec) {
          if (chunkTimer) clearTimeout(chunkTimer);
          chunkTimer = setTimeout(function () {
            try { a.pause(); } catch (e) {}
            if (!done) playFrom(k + 1);
          }, Math.max(5, sec) * 1000);
        }
        arm(120);
        if (isFinite(a.duration) && a.duration > 0) arm(a.duration + 4);
        else a.addEventListener("loadedmetadata", function () {
          if (isFinite(a.duration) && a.duration > 0) arm(a.duration + 4);
        }, { once: true });
        a.addEventListener("playing", fire, { once: true });
        a.addEventListener("ended", function () {
          if (chunkTimer) { clearTimeout(chunkTimer); chunkTimer = null; }
          if (done) return;
          gapTimer = setTimeout(function () { if (!done) playFrom(k + 1); }, 170);
        }, { once: true });
        a.addEventListener("error", function () { if (!done) playFrom(k + 1); }, { once: true });
        try {
          var pr = a.play();
          if (pr && pr.then) pr.then(fire, function () { if (!done) playFrom(k + 1); });
        } catch (e) { if (!done) playFrom(k + 1); }
      }
      playFrom(0);
    });
  }
  /* 固定语音：直接播文件，不经过 TTS（没有语音模型也能出声）。 */
  function playFixed(url, onStart) {
    stopSpeak();
    return new Promise(function (resolve) {
      var done = false, timer = null;
      var a = new Audio(url);
      ttsAudio = a;
      try { a.volume = voiceVolume(); } catch (e) {}
      function fin(ok) {
        if (done) return;
        done = true;
        if (timer) { clearTimeout(timer); timer = null; }
        if (_voiceResolve === fin) _voiceResolve = null;
        try { if (ttsAudio === a) ttsAudio = null; } catch (e) {}
        resolve(ok);
      }
      _voiceResolve = fin;
      var fired = false;
      function fire() {
        if (fired) return;
        fired = true;
        try { onStart && onStart(); } catch (e) {}
      }
      timer = setTimeout(function () { fin(true); }, 180 * 1000);
      if (isFinite(a.duration) && a.duration > 0) {
        clearTimeout(timer);
        timer = setTimeout(function () { fin(true); }, (a.duration + 3) * 1000);
      } else {
        a.addEventListener("loadedmetadata", function () {
          if (isFinite(a.duration) && a.duration > 0) {
            if (timer) clearTimeout(timer);
            timer = setTimeout(function () { fin(true); }, (a.duration + 3) * 1000);
          }
        }, { once: true });
      }
      a.addEventListener("playing", fire, { once: true });
      a.addEventListener("ended", function () { fin(true); }, { once: true });
      a.addEventListener("error", function () { fin(false); }, { once: true });
      try {
        var pr = a.play();
        if (pr && pr.then) pr.then(fire, function () { fin(false); });
      } catch (e) { fin(false); }
    });
  }
  var _voiceResolve = null;
  /* 分句播放的计时器放模块级：check_split 的「未定义引用」只认模块级声明 */
  var chunkTimer = null, gapTimer = null;
  var _exp = {};
  var _names = ["setEmotion", "emoFor", "_tts", "currentVoiceLang", "fetchVoice", "prefetchUrl", "speakLineJa", "speakReply", "speakReplyChunks", "splitChunks", "stopSpeak",
                "suspendForDevice", "resumeAfterDevice", "waitTtsReady", "whenReady", "playFixed"];
  for (var _i = 0; _i < _names.length; _i++) {
    try { var _f = eval(_names[_i]); if (typeof _f === "function") { _exp[_names[_i]] = _f; window[_names[_i]] = _f; } } catch (e) {}
  }
  WA2.voice = _exp;
  WA2.register("voice", _exp);
  /* __export_all__ */
  ["emoFor", "_tts", "currentVoiceLang", "fetchVoice", "prefetchUrl", "speakLineJa", "speakReply", "speakReplyChunks", "splitChunks", "stopSpeak", "waitTtsReady", "whenReady", "WA2", "_exp", "_names", "a", "clean", "ctrl", "done", "emoOf", "timer", "ttsAudio", "url"].forEach(function (n) {
    try { var v = eval(n); if (v !== undefined) { window[n] = v; } } catch (e) {}
  });
})();
