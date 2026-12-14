/* backlog.js —— 从 game.js 搬出的功能块（逻辑未改）
 * 挂载：WA2.backlog；同时同步到 window 以兼容旧调用。
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = (WA2.util && WA2.util.$) || function (id) { return document.getElementById(id); };

  /* 回想里的语音图标：
       icon_her.png       白气泡「…」（可重播）
       icon_her_hover.png 白气泡+绿色播放三角（悬停 / **正在播放**）
     2026-11-24：用户要求「播放期间左边这个符号要持续显示为绿色播放符号」——
     以前只在鼠标悬停时换成播放图标，一移开就变回「…」，看不出这句正在放。 */
  var ICON_HER = "assets/ui/history/icon_her.png";
  var ICON_PLAY = "assets/ui/history/icon_her_hover.png";

  function _setRowIcon(row, src) {
    try {
      var im = row && row.querySelector(".ico img");
      if (im && im.getAttribute("src") !== src) im.src = src;
    } catch (e) {}
  }

  /* 把「这句当初合成语音用的参数」记到最后一条她的行上。
   调用方（wt-chat）在语音请求发出后调用一次即可。 */
  function setVoiceOnLast(req) {
    if (!req || !req.t) return false;
    try {
      const list = $("historyList");
      if (!list) return false;
      const rows = list.querySelectorAll(".hline.her");
      const row = rows[rows.length - 1];
      if (!row) return false;
      row.dataset.voice = JSON.stringify({ t: req.t, l: req.l || "", e: req.e || "",
                                           ref: req.ref || "" });
      return true;
    } catch (e) { return false; }
  }

  function addHistory(role, text, raw, emo, speaker, narr, cid, ja, idx) {
    const d = document.createElement("div");
    d.className = "hline " + (role === "user" ? "me" : "her");
    /* 这句在 history 里的下标：回想里点「▶ 重演」要从这里开始。
       没传下标（老调用/动态长句）就不挂重演按钮。 */
    if (idx !== undefined && idx !== null) d.dataset.idx = idx;
    /* 重播要用**日语原文**：新数据由调用方明确给（队列路径的 raw 是中文字幕）；
       老数据没有 ja，就沿用 raw —— 那时 raw 确实是日语原文。 */
    if (ja) d.dataset.ja = ja;
    else if (raw) d.dataset.ja = raw;
    /* 中文字幕：环境设置 → 配音语言选「中文」时，回想重播要念这段 */
    if (text) d.dataset.zh = String(text);
    /* 这句当时的情绪：重播要用它算缓存 key。
       以前重播写死 emotion=neutral，而当时合成用的是 calm/毒舌 → 缓存永远不命中，
       每次重播都要重新合成 2~5 秒（用户报「重放不像重放，像重新加载」）。 */
    if (emo) d.dataset.emo = emo;
    if (speaker) d.dataset.sp = speaker;      /* 这句是谁说的（多角色时不能都写当前角色） */
    if (cid) d.dataset.cid = cid;             /* 重播要按 id 找音色：显示名可能重复 / 改过 */
    if (narr) d.dataset.narr = "1";           /* 旁白：不加「」、不写名字 */
    /* 纯旁白没有任何语音：左边那个回放图标/点击区整个不要（用户 2026-12-05 要求）。
       注意只去掉「旁白」的；没配语音模型的角色台词（灰气泡）保持原样不动。 */
    const ico = document.createElement("div");
    ico.className = "ico";
    const ic = document.createElement("img");
    ic.alt = "";
    /* 图标取自 sys_00031：灰气泡=用户（无语音）、白气泡=和纱、白气泡+播放三角=悬停 */
    /* 旁白没有语音、也不该有播放入口（以前旁白也挂了播放键，点了会把中文当日语念） */
    /* 2026-12-02 修：**不要再看 window.__voiceOk**。它是页面加载时问一次的标志，
       程序刚起来那几秒 TTS 权重还没加载完就容易是 false，之后永远不变 ——
       结果整局回想里所有台词都变成灰气泡、点了连请求都不发（用户报「重播语音没反应」）。
       服务真没就绪时 /api/tts 会返回 503，下面 catch 里给提示就行。 */
    /* 2026-12-03：**只有带日语原文的台词才给白色「可重播」气泡**。
       导入剧本里没有语音模型的角色（春希 / 武也 / 依绪 …）和旁白一样没有日语原文，
       以前图标还是白的、点了没声；用户要求跟玩家句子一样默认灰掉。 */
    var _kana = function (s) {
      try { return !!(WA2.util && WA2.util.hasKana && WA2.util.hasKana(s)); }
      catch (e) { return false; }
    };
    var _jaText = String(ja || "").trim();
    var _rawText = String(raw || "").trim();
    var _voiceText = _jaText || _rawText;
    const canReplay = (role === "assistant") && !narr && !!_voiceText && _kana(_voiceText);
    ic.src = "assets/ui/history/" + (canReplay ? "icon_her" : "icon_me") + ".png";    ico.appendChild(ic);
    const body = document.createElement("div");
    body.className = "body";
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = role === "user" ? "你" : (narr ? "" : (d.dataset.sp || CHAR_NAME));
    /* 和纱的话统一加「」：存档里的 zh 是翻译原文（不带括号），实时消息带括号，这里统一 */
    if (role === "assistant" && !narr) {
      text = "「" + String(text).replace(/^[「『]/, "").replace(/[」』]$/, "") + "」";
    }
    /* 玩家的话在回想里也用「」括起来（和角色台词同一格式） */
    if (role === "user") {
      text = "「" + String(text).replace(/^[「『]/, "").replace(/[」』]$/, "") + "」";
    }
    /* 长句按面板宽度折行：每行最多 26 个全角字（游戏里也是这个宽度） */
    const CH = 26;
    const lines = [];
    for (let i = 0; i < text.length; i += CH) lines.push(text.slice(i, i + CH));
    const txt = document.createElement("div");
    txt.className = "txtwrap";
    lines.forEach(function (ln) {
      const row = document.createElement("div");
      row.className = "txt";
      row.dataset.uitxtPerLine = "26";   /* 回想面板一行 26 字，和游戏一致 */
      row.textContent = ln;
      txt.appendChild(row);
    });
    body.appendChild(who);
    body.appendChild(txt);
    if (!narr) d.appendChild(ico);            /* 旁白不放左边的回放图标 */
    d.appendChild(body);
    /* 入口就用回想里这一行本身（**不新增按钮/UI**）：点某一句 = 从这句开始重演。
       左侧语音图标上的点击会 stopPropagation，仍然是「重播这一句的语音」。 */
    if (d.dataset.idx !== undefined) {
      d.style.cursor = "pointer";
      d.title = "点这一句，从这里重演";
      d.addEventListener("click", function () {
        const i = parseInt(d.dataset.idx, 10);
        if (isNaN(i)) return;
        try {
          var ok = false;
          if (window.__storyLines && window.__storyLines.length && window.__storyJump) {
            ok = window.__storyJump(i);
          } else if (window.__storyLines && window.__storyLines.length
              && WA2.replay && WA2.replay.startWith) {
            ok = WA2.replay.startWith(window.__storyLines, i);
          } else if (WA2.replay && WA2.replay.start) {
            ok = WA2.replay.start(i);
          }
          if (ok) toggleBacklog(false);
        } catch (err) {}
      });
    }
    /* 悬停高亮 + 点击重播（只有和纱且有日文原句、且语音可用时才挂） */
    if (canReplay) {
      ico.style.cursor = "pointer";
      ico.title = "重播这句的语音";
      ico.addEventListener("mouseenter", function () {
        _setRowIcon(d, ICON_PLAY);
        setRowHighlight(d, true);
      });
      ico.addEventListener("mouseleave", function () {
        /* 正在播放：保持绿色播放图标 + 高亮，别因为鼠标移开就变回「…」 */
        if (d.dataset.playing !== "1") {
          _setRowIcon(d, ICON_HER);
          setRowHighlight(d, false);
        }
      });
      ico.addEventListener("click", function (e) {
        e.stopPropagation();
        replayBacklogVoice(d);
      });
    }
    $("historyList").appendChild(d);
    $("historyList").scrollTop = $("historyList").scrollHeight;
    return d;
  }

  /* 高亮色：取游戏原图里黄字字芯的颜色 RGB(250,246,164) = #FAF6A4 */
  const HL_COLOR = "faf6a4";
  function setRowHighlight(row, on) {
    if (!row) return;
    /* 只切 class；黄色由 CSS 滤镜给（参数按游戏原图黄字字芯色反解出来的） */
    row.classList.toggle("hl", !!on);
  }

  /* 重播某一行：把这条记录的日文原句重新丢给语音模型。
     并发规则（用户 2026-12-02）：
       · 同一时间只播「最后点的那一条」；
       · 点新的一条时立刻停掉当前正在放的（不等它放完）；
       · 新的一条如果还没加载出来，就等它加载出来再开始（中间保持安静），
         期间又点了别的，就以更新的那次为准。
     实现：每次点击 ++voiceGen；异步回来的旧结果 gen 对不上就丢弃（含 abort 的 fetch）。 */
  let backlogPlayingRow = null;
  var voiceGen = 0;
  var voiceAudio = null;
  var voiceUrl = "";
  var voiceAbort = null;

  function _stopBacklogAudio() {
    try { if (voiceAbort) { voiceAbort.abort(); } } catch (e) {}
    voiceAbort = null;
    var a = voiceAudio;
    voiceAudio = null;
    if (a) {
      try { a.onended = null; a.onerror = null; a.pause(); } catch (e) {}
    }
    if (voiceUrl) {
      try { URL.revokeObjectURL(voiceUrl); } catch (e) {}
      voiceUrl = "";
    }
  }

  function replayBacklogVoice(row) {
    const ja = (row.dataset.ja || "").trim();
    const zhLine = (row.dataset.zh || "").trim();
    var _zhMode = false;
    try { _zhMode = !!(WA2.voice && WA2.voice.currentVoiceLang && WA2.voice.currentVoiceLang() === "zh"); } catch (e) {}
    /* 以前这里还要 window.__voiceOk —— 那是页面加载时查一次的标志，
       语音服务中途重启/没就绪就永远 false，点了回想一点反应都没有（连请求都不发）。
       现在不拦：真没就绪服务端会返回 503，界面会给出提示。 */
    if (!ja) return;
    if (WA2.perf && !WA2.perf.can("REPLAYING")) return;   // 切角色 / 流式输出中不许重播
    if (WA2.perf) { WA2.perf.interrupt("REPLAYING"); WA2.perf.begin("REPLAYING"); }

    var gen = ++voiceGen;
    _stopBacklogAudio();
    try { stopSpeak(); } catch (e) {}

    if (backlogPlayingRow && backlogPlayingRow !== row) {
      delete backlogPlayingRow.dataset.playing;
      setRowHighlight(backlogPlayingRow, false);
      _setRowIcon(backlogPlayingRow, ICON_HER);
    }
    backlogPlayingRow = row;
    row.dataset.playing = "1";
    /* 播放期间一直显示绿色播放图标（悬停图标同款），播完再恢复「…」 */
    _setRowIcon(row, ICON_PLAY);
    setRowHighlight(row, true);
    const clean = ja.replace(/<[^>]*>/g, "")
                    .replace(/^[「『]/, "").replace(/[」』]$/, "").trim();
    /* 这段到底是日语还是中文？
       多角色刚上线那阵子，历史里存的是**中文字幕**（日语原文在另一个字段，没存下来），
       重播又把中文字符串当 speak_ja 发出去 —— 后端见到 speak_ja 就强制 lang=ja，
       于是拿中文喂日语模型，听起来就是"胡言乱语"。
       现在按文字本身判断：有假名才当日语念，否则按中文念（老档也不炸）。 */
    const _useJa = !_zhMode && !!(WA2.util && WA2.util.hasKana && WA2.util.hasKana(clean));
    /* 用这句当时的情绪（dataset.emo）算缓存 key，才能命中原来那段音频；
       老存档没有 emo 才退回按文本猜。 */
    /* 优先用「当初合成时」的参数（dataset.voice）：同一句重放必须命中同一段缓存。
       没有记录（老存档 / 老行）才退回按当前语言与情绪推算。 */
    let voiceReq = null;
    try { voiceReq = row.dataset.voice ? JSON.parse(row.dataset.voice) : null; } catch (e) { voiceReq = null; }
    /* 剧本回放里这一行可能刚在匹配面板换过参考音频：以当前剧本行的 dbg_ref 为准，
       否则回想重播会用当初的缓存/参考，听起来还是旧声音。 */
    var _ref = "";
    var _fixedAudio = "";
    try {
      if (window.__storyLines && row.dataset.idx !== undefined &&
          WA2.replay && WA2.replay.isStory && WA2.replay.isStory()) {
        var _lm = window.__storyLines[parseInt(row.dataset.idx, 10)];
        if (_lm && _lm.dbg_ref) _ref = String(_lm.dbg_ref);
        if (_lm && _lm.audio) _fixedAudio = String(_lm.audio);
      }
    } catch (e) {}
    if (!_ref && voiceReq && voiceReq.ref) _ref = String(voiceReq.ref);
    const emo = (voiceReq && voiceReq.e) ? String(voiceReq.e)
              : ((row.dataset.emo || "").trim() ||
                 (window.emoOf ? window.emoOf(clean) : "calm"));
    const vLang = _useJa ? "ja" : "zh";
    const done = function (g) {
      if (g !== voiceGen) return;                 /* 已经被更新的点击取代 */
      try {
        if (WA2.perf) WA2.perf.end("REPLAYING");
        delete row.dataset.playing;
        setRowHighlight(row, false);
        _setRowIcon(row, ICON_HER);               /* 播完恢复白气泡「…」 */
        if (backlogPlayingRow === row) backlogPlayingRow = null;
      } catch (e) {}
    };
    const vText = (_zhMode && zhLine) ? zhLine
                : ((voiceReq && voiceReq.t) ? String(voiceReq.t) : clean);
    /* 多角色：这一行是谁说的就用谁的音色（id 优先，老存档只有名字） */
    var _sp = (row.dataset.cid || row.dataset.sp || "").trim();
    var _charQ = _sp ? ("&char=" + encodeURIComponent(_sp)) : "";
    /* 不是日语就别带 speak_ja：后端见到它会强制 lang=ja，中文会被当日语念；
       中文配音模式下永远不带（否则一定被改回日语） */
    var _spkJaq = (!_zhMode && _useJa) ? ("&speak_ja=" + encodeURIComponent(clean)) : "";
    function normalUrl() {
      return "/api/tts?text=" + encodeURIComponent(vText) + "&lang=" + encodeURIComponent(vLang) +
             "&emotion=" + encodeURIComponent(emo) + _spkJaq + _charQ +
             (_ref ? ("&ref=" + encodeURIComponent(_ref)) : "");
    }
    function keyUrl() {
      /* 换过参考音频就不能再按旧缓存 key 取，否则还是旧声音 */
      if (_ref) return "";
      /* 只按「当初那次的缓存 key」取；语言和当前设置不一致（比如当时是中文、现在是日语）
         就不用了，免得切了语言重播还是旧语言 */
      var _ok = voiceReq && voiceReq.key && (voiceReq.l || "ja") === vLang;
      return _ok ? ("/api/tts?key=" + encodeURIComponent(voiceReq.key)) : "";
    }
    function fetchAudio(url) {
      if (gen !== voiceGen) return Promise.reject(new Error("stale"));
      var ctrl = (typeof AbortController !== "undefined") ? new AbortController() : null;
      voiceAbort = ctrl;
      return fetch(url, ctrl ? { signal: ctrl.signal } : {})
        .then(function (r) {
          /* 按 key 取：文件被清理了就退回按参数请求（会重新合成） */
          if (url.indexOf("/api/tts?key=") === 0 && r.status === 404) {
            return fetch(normalUrl());
          }
          if (!r.ok) throw new Error("tts " + r.status);
          return r;
        })
        .then(function (r) { return r.blob(); });
    }
    /* 已经固定语音的行：直接播文件，不走 TTS/缓存 key；
       中文配音：不能用「当初日语合成」的缓存 key，否则重播还是日语 */
    var p0;
    if (_fixedAudio) {
      var _fu = /^[\/]/.test(_fixedAudio) ? _fixedAudio : ("/game/" + _fixedAudio);
      p0 = fetchAudio(_fu);
    } else {
      p0 = (!_zhMode && keyUrl()) ? fetchAudio(keyUrl()) : fetchAudio(normalUrl());
    }
    p0.then(function (b) {
      if (gen !== voiceGen) return;
      voiceAbort = null;
      var u = URL.createObjectURL(b);
      voiceUrl = u;
      var a = new Audio(u);
      voiceAudio = a;
      WA2.voice._tts(a);
      try { a.volume = voiceVolume(); } catch (e) {}
      a.onended = function () {
        if (gen !== voiceGen) return;
        _stopBacklogAudio();
        done(gen);
      };
      a.onerror = function () {
        if (gen !== voiceGen) return;
        _stopBacklogAudio();
        done(gen);
      };
      a.play().catch(function () {
        if (gen !== voiceGen) return;
        _stopBacklogAudio();
        done(gen);
      });
    }).catch(function (e) {
      if (gen !== voiceGen) return;
      voiceAbort = null;
      if (e && (e.name === "AbortError" || String(e.message || "").indexOf("stale") >= 0)) return;
      /* 503 / 合成失败别再一声不响了：提示一次，让用户知道是服务问题不是没点中 */
      if (!window.__ttsReplayWarned) {
        window.__ttsReplayWarned = 1;
        try { (window.__toast || function () {})("语音没出来：语音服务未就绪或合成失败", 3200); } catch (e2) {}
      }
      done(gen);
    });
  }
  /* 回想的数据源：正常是 history；导入剧本回放中换成剧本（只给到当前进度，不提前透剧） */
  function backlogSource() {
    var sl = window.__storyLines;
    if (sl && sl.length) {
      var idx = 0;
      try { idx = (WA2.replay && WA2.replay.index) ? WA2.replay.index() : 0; } catch (e) { idx = 0; }
      return sl.slice(0, Math.max(0, Math.min(idx + 1, sl.length)));
    }
    return window.__history || (typeof history !== "undefined" ? history : []) || [];
  }

  /* 用「当前数据源」重建回想列表（读档 / 自动恢复 / 开新游戏 / 剧本回放时用） */
  function rebuildBacklog() {
    const list = $("historyList");
    if (!list) return;
    /* 行要整批重建：先断掉上一批的懒烘焙观察者，别让它攒着已删节点 */
    try { if (window.__uiTextReset) window.__uiTextReset(); } catch (e) {}
    list.innerHTML = "";
    backlogSource().forEach(function (m, i) {
      if (!m) return;
      const isHer = m.role === "assistant";
      /* 中日显示切换：日文模式优先用这条记录里的日语原文（m.ja），没有才退回中文 */
      const _ja = isHer ? (m.ja || "") : "";
      const _jaMode = !!(WA2.lang && WA2.lang.isJa && WA2.lang.isJa());
      const shown = isHer ? ((_jaMode && _ja) ? _ja : (m.zh || m.content || "")) : (m.content || "");
      if (!shown) return;
      var _row = addHistory(m.role, shown, isHer ? (m.content || "") : "",
                 isHer ? (m.emo || "") : "", isHer ? (m.speaker || "") : "",
                 isHer ? !!m.narr : false, isHer ? (m.cid || "") : "",
                 isHer ? (m.ja || "") : "", i);
      /* 读档后把当初合作用的参数（含参考音频）还给这条回想 */
      if (isHer && m.voice && _row) {
        try { _row.dataset.voice = JSON.stringify(m.voice); } catch (e) {}
      }
    });
  }

  function toggleBacklog(force) {
    backlogOpen = force !== undefined ? force : !backlogOpen;
    $("historyPanel").classList.toggle("show", backlogOpen);
    document.body.classList.toggle("histOpen", backlogOpen);
    if (backlogOpen) {
      /* 剧本回放：列表不是逐句 addHistory 攒的，打开时按当前进度重建一次 */
      if (window.__storyLines && window.__storyLines.length) {
        try { rebuildBacklog(); } catch (e) {}
      }
      const list = $("historyList");
      const toBottom = function () {
        if (!list) return;
        list.scrollTop = list.scrollHeight;      // 最新一句在最底部
        try { syncHistThumb(); } catch (e) {}
      };
      // 面板刚显示时高度还没算出来，分几拍滚到底
      requestAnimationFrame(function () {
        toBottom();
        requestAnimationFrame(toBottom);
      });
      // 布局稳定前多试几次（面板刚显示时高度为 0）
      [40, 80, 140, 220, 320, 480, 700].forEach(function (t) {
        setTimeout(toBottom, t);
      });
      // 历史面板里的文字同样走 /api/text 渲染（面板显示后才有尺寸）
      if (window.__uiTextScan) window.__uiTextScan(document.getElementById("historyList"));
    }
    playSE(backlogOpen ? "click" : "cancel");
  }

  /* ---------- 选项 ---------- */
  var _exp = {};
  var _names = ["addHistory", "rebuildBacklog", "replayBacklogVoice", "setRowHighlight", "setVoiceOnLast", "toggleBacklog"];
  for (var _i = 0; _i < _names.length; _i++) {
    try { var _f = eval(_names[_i]); if (typeof _f === "function") { _exp[_names[_i]] = _f; window[_names[_i]] = _f; } } catch (e) {}
  }
  WA2.backlog = _exp;
  WA2.register("backlog", _exp);
  /* __export_all__ */
  ["addHistory", "rebuildBacklog", "replayBacklogVoice", "setRowHighlight", "setVoiceOnLast", "toggleBacklog", "CH", "HL_COLOR", "WA2", "_exp", "_names", "a", "backlogPlayingRow", "body", "canReplay", "clean", "d", "done", "ic", "ico", "isHer", "ja", "lines", "list", "prevIc", "row", "shown", "toBottom", "txt", "u", "who"].forEach(function (n) {
    try { var v = eval(n); if (v !== undefined) { window[n] = v; } } catch (e) {}
  });
})();

/* 兼容：读档/切换角色后可能直接调 window.__rebuildBacklog */
if (typeof window.__rebuildBacklog !== "function") {
  window.__rebuildBacklog = function () { try { return rebuildBacklog(); } catch (e) {} };
}
