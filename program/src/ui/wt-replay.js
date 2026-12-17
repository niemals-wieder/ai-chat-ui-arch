/* wt-replay.js —— 存档内剧情重演（galgame 式回放）
 *
 * 用户需求（2026-12-02）：
 *   · 在一个存档内回到之前的一个点，从那里开始**重演已经发生过的剧情**；
 *   · 点一下放一句（不是实时调模型），自动播放 = 自动往下翻，快进 = 快速翻；
 *   · 每一句都按存档里记的 CG / 服装 / 表情 / BGM 还原；
 *   · 语音模型一直工作，直到把「当前点 → 存档末尾」的语音都合成完。
 *
 * 语义（用户选定）：**纯回看**。只显示，不写 history、不自动存档；
 * 退出（Esc / 右键 / 再点 ▶ 重演入口）就回到原来的最新进度。
 * 入口：回想面板每行的「▶ 重演」（wt-backlog.js 生成）。
 *
 * 依赖：WA2.chat.renderLine（wt-chat 的 applyServerReply，带 replay 选项）、
 *       全局 setBg / setBgm / setSpriteByScene / showReply / stopReveal。
 * 挂载：WA2.replay
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = (WA2.util && WA2.util.$) || function (id) { return document.getElementById(id); };

  /* 节奏参数：测试里可以改小（不要写死在调用处） */
  var C = {
    gapMs: 1000,       /* 自动播放：一句播完（语音+字+翻页都结束）后停 1 秒再切下一句 */
    ffMs: 70,          /* 快进：每句停留 */
    readCharMs: 500,   /* 没语音的句子：每个字的阅读时间（和 wt-play 同一口径） */
    readMinMs: 2000,
    readMaxMs: 30000,
    prefetch: true,    /* 语音预热：按顺序把后面的句子合成进服务端缓存 */
    prefetchAhead: 1   /* 只预热后面这 1 句：以前预 3 句会和当前句抢合成锁，
                          播放请求排在预热后面 → 前端超时 → 整句没声音（2026-12-04 修） */
  };

  var state = {
    active: false,
    idx: -1,            /* 当前显示到 history 的第几条 */
    auto: false,
    ff: false,
    timer: null,        /* 自动 / 快进的下一拍 */
    pending: null,      /* 当前这句「演完」的 Promise */
    pendingDone: true,
    voiceBusy: false,   /* 当前这句正在等语音：预热先让路，别抢 TTS 合成锁 */
    prefetching: false,
    buildId: 0,
    prefetched: {},
    storyLines: null      /* 外部剧本（P0 导入的剧本回放）；有值时优先于 window.__history */
  };
  var snap = null;

  function lines() {
    if (state.storyLines) return state.storyLines;
    var l = window.__history;
    if (l && l.length !== undefined) return l;
    try { if (typeof history !== "undefined" && history) return history; } catch (e) {}
    return [];
  }

  function toast(msg, ms) {
    try { if (window.__toast) window.__toast(msg, ms || 2200); } catch (e) {}
  }

  function isTyping() {
    try { return (typeof typing !== "undefined") ? !!typing : false; } catch (e) { return false; }
  }

  function cleanText(s) {
    return String(s || "").replace(/^[「『]|[」』]$/g, "").trim();
  }

  function hasKana(s) {
    try { return !!(WA2.util && WA2.util.hasKana && WA2.util.hasKana(s)); } catch (e) { return false; }
  }

  /* 这一句的日语原文（能配音才返回）：旧存档里 content 可能是中文，不能当日语念 */
  function jaOf(m) {
    var ja = cleanText(m && m.ja);
    /* 剧本原文里有的行是「『台词』＋叙述尾巴」（例：‘『今から練習するから…』と…’）：
       配音只念引号里的那句，别把「』と…」这种叙事尾巴也念出来
       （否则 TTS 末尾会多出莫名其妙的「と…」）。引号里的内容不够念时才用整串。 */
    var q = String((m && m.ja) || "").match(/^[「『]([\s\S]*?)[」』]/);
    if (q && q[1] && hasKana(q[1])) ja = cleanText(q[1]);
    if (!ja && hasKana(cleanText(m && m.content))) ja = cleanText(m.content);
    return (ja && hasKana(ja)) ? ja : "";
  }

  /* ---------- 快照 / 还原（只碰画面，不碰 history） ---------- */
  function snapshot() {
    var box = $("msgText"), plate = $("namePlate");
    snap = {
      msgHTML: box ? box.innerHTML : "",
      msgClass: box ? box.className : "",
      plateHTML: plate ? plate.innerHTML : "",
      plateVis: plate ? plate.style.visibility : "",
      bg: (document.body.dataset && document.body.dataset.bg) || "",
      outfit: (WA2.state && WA2.state.outfit) || "",
      items: ((WA2.state && WA2.state.items) || []).slice(),
      collar: !!(WA2.state && WA2.state.collar),
      bgm: (WA2.audio && WA2.audio.current) || "",
      emo: window.__lastEmo || "",
      speakJa: window.__speakJa || "",
      nextScene: window.__nextScene || "",
      nextOutfit: window.__nextOutfit || "",
      lastAction: window.__lastAction || "",
      lastThinking: window.__lastThinking || ""
    };
  }

  function restore() {
    var s = snap;
    snap = null;
    if (!s) return;
    try { if (WA2.text && WA2.text.stopReveal) WA2.text.stopReveal(); else if (window.stopReveal) window.stopReveal(); } catch (e) {}
    try {
      var box = $("msgText");
      if (box) { box.innerHTML = s.msgHTML; box.className = s.msgClass; }
      var plate = $("namePlate");
      if (plate) { plate.innerHTML = s.plateHTML; plate.style.visibility = s.plateVis; }
    } catch (e) {}
    try { document.body.dataset.bg = s.bg; } catch (e) {}
    try { if (s.bg && window.setBg) window.setBg(s.bg); } catch (e) {}
    try {
      if (WA2.state) {
        WA2.state.outfit = s.outfit;
        WA2.state.items = (s.items || []).slice();
        WA2.state.collar = s.collar;
      }
    } catch (e) {}
    try {
      if (window.setSpriteByScene) {
        window.setSpriteByScene(s.bg || "classroom", s.emo || "calm", true, s.outfit);
      }
    } catch (e) {}
    try { if (s.bgm && window.setBgm) window.setBgm(s.bgm, 600); } catch (e) {}
    /* 全局量也回到「最新一句」的状态，否则退出后第一次存档 / 下一轮请求会带着回放的残留。
       写归 wt-chat（这些 window.__xxx 的归属在那边），这里只传快照。 */
    try {
      if (WA2.chat && WA2.chat.restorePendingState) WA2.chat.restorePendingState(s);
      /* 动作区按还原后的 __lastAction/__lastThinking 重画一次（不然还停在回放的最后一幕） */
      if (window.renderThinking) window.renderThinking();
    } catch (e) {}
  }

  /* ---------- 把一条历史消息变成「像后端回复」的数据 ---------- */
  function toD(m) {
    var ja = jaOf(m);
    return {
      reply: ja,
      reply_zh: String(m.zh || m.content || "").trim(),
      ja: ja,
      ref: String(m.dbg_ref || ""),        /* 逐句匹配：指定的 TTS 参考音频 */
      audio: String(m.audio || ""),        /* 已固定的语音文件；有它就不再走 TTS */
      emotion: String(m.emo || "").trim(),
      speaker: m.narr ? "" : String(m.speaker || ""),
      cid: m.narr ? "" : String(m.cid || ""),
      line_type: m.narr ? "narr" : "her",
      /* 这一句当时的动作描写（存档里记了 act 才有；旧档没有就空着） */
      action_zh: String(m.act || m.action_zh || ""),
      bg: String(m.bg || ""),
      outfit: String(m.outfit || ""),
      bgm: String(m.bgm || ""),
      /* 导入剧本里「有台词但原作没给说话人」的行：显示「」但不挂名字牌。
         没有 speaker 的台词必须标 noName，否则渲染层会退回当前角色名
         （用户 2026-12-12 报「匹配时名字变成设置里的角色名」）。 */
      noName: (m.noName !== undefined) ? !!m.noName : (!m.narr && !m.speaker),
      /* 逐句演出：不在 step() 里先改画面，交给渲染层在「文字/语音真的出现」那一刻应用 */
      fx: m.fx || null
    };
  }

  /* 玩家消息里用（）/() 包起来的动作句子：重演时显示到动作文本区，显示时去掉括号 */
  function playerActions(text) {
    var out = [];
    var s = String(text || "");
    var re = /[（(]([^）)]*)[）)]/g;
    var m;
    while ((m = re.exec(s))) {
      var inner = String(m[1] || "").trim();
      if (inner) out.push(inner);
    }
    return out;
  }

  /* 整条消息只有（动作描写）时（如「（我推开门）」）：当旁白式动作句**只显示在对话框**，
     去掉括号、不包「」、不显示名字牌，也不写进左上角动作区（用户 2026-12-02 要求）。 */
  function playerOnlyAction(text) {
    var s = String(text || "").trim();
    if (!/[（(【\[]/.test(s)) return false;
    var rest = s.replace(/[（(【\[][^）)】\]]*[）)】\]]/g, "")
                .replace(/[\s，。！？…、；：,.!?;:～~—\-]/g, "");
    return rest === "";
  }

  /* 纯动作消息显示用：去掉成对括号，只留里面的动作文字 */
  function stripActionParens(text) {
    var s = String(text || "").replace(/[（(【\[]([^）)】\]]*)[）)】\]]/g, "$1");
    return s.replace(/\s+/g, " ").trim();
  }

  function showPlayerLine(m, instant) {
    var text = String(m.content || "").trim();
    try {
      var onlyAct = playerOnlyAction(text);
      /* 玩家的（动作描写）放到左上角动作文本区；显示时不带括号。
         纯动作消息例外：它只显示在对话框，动作区清空（不然同一句会出现两遍）。
         写演出量归 wt-chat（别在别处写 window.__xxx，会多出同名全局告警） */
      var acts = onlyAct ? [] : playerActions(text);
      try {
        if (WA2.chat && WA2.chat.setPendingAction) WA2.chat.setPendingAction(acts.join("　"), "");
      } catch (e) {}
      try { if (window.renderThinking) window.renderThinking({ noParen: true }); } catch (e) {}
      /* 纯动作消息：去括号后当旁白显示在对话框里，不显示「你」这个名字 */
      if (onlyAct) {
        var plate0 = $("namePlate");
        if (plate0) { plate0.textContent = ""; plate0.style.visibility = "hidden"; }
        var plain = stripActionParens(text);
        if (window.showReply) window.showReply(plain);
        else if ($("msgText")) $("msgText").textContent = plain;
        if (instant) {
          var stop0 = (WA2.text && WA2.text.stopReveal) || window.stopReveal;
          if (stop0) stop0();
          while (WA2.text && WA2.text.nextPage && WA2.text.nextPage()) { if (stop0) stop0(); }
        }
        return Promise.resolve(true);
      }
      /* 玩家的话也用和角色台词同一套格式：名字牌在左上角写「你」，台词用「」括起来 */
      var plate = $("namePlate");
      if (plate) {
        plate.style.visibility = "";
        if (window.gdiRenderName) window.gdiRenderName("你", plate);
        else plate.textContent = "你";
      }
      var shown = "「" + text.replace(/^[「『]+/, "").replace(/[」』]+$/, "") + "」";
      if (window.showReply) window.showReply(shown);
      else if ($("msgText")) $("msgText").textContent = shown;
      if (instant) {
        var stop = (WA2.text && WA2.text.stopReveal) || window.stopReveal;
        if (stop) stop();
        while (WA2.text && WA2.text.nextPage && WA2.text.nextPage()) { if (stop) stop(); }
      }
    } catch (e) {}
    return Promise.resolve(true);
  }

  function renderHistoryLine(m, opt) {
    var chat = WA2.chat || {};
    if (!chat.renderLine) return Promise.resolve(false);
    var p = chat.renderLine(toD(m), {
      replay: true,
      mute: !!(opt && opt.mute),
      instant: !!(opt && opt.instant)
    });
    return Promise.resolve(p);
  }

  /* ---------- 阅读时间 / 打字完成 ---------- */
  function waitRead(text) {
    var n = String(text || "").length;
    var ms = Math.min(C.readMaxMs, Math.max(C.readMinMs, Math.round(n * C.readCharMs)));
    return new Promise(function (res) {
      clearTimer();
      state.timer = setTimeout(function () { state.timer = null; res(true); }, ms);
    });
  }

  function waitTyping() {
    return new Promise(function (res) {
      var tries = 0;
      var t = setInterval(function () {
        if (!isTyping() || ++tries > 120) { clearInterval(t); res(true); }
      }, 50);
    });
  }

  /* 自动播放时把这一句剩下的页也翻完。
     2026-12-04 修「突然跳过一大段」：renderPage() 要先等字模图生成/加载，
     nextPage() 却立刻返回 true、此时 typing 还是 false，waitTyping 马上通过 →
     自动模式会在图片还没出来时连续 nextPage，整句剩下的页全被跳过。
     现在每翻一页都等新页真正开始出字（wt-text 提供 pageBusy / nextPageAsync 时用它们，
     没提供就退化成短暂轮询）。 */
  function pageSettling() {
    return new Promise(function (res) {
      var t0 = Date.now();
      (function poll() {
        var busy = false;
        try { busy = !!(WA2.text && WA2.text.pageBusy && WA2.text.pageBusy()); } catch (e) { busy = false; }
        if (busy) {
          if (Date.now() - t0 > 2500) return res(true);
          return setTimeout(poll, 25);
        }
        /* 新页要么已经开始打字，要么给了 220ms 还没动静（极短页 / 退化情况） */
        if (isTyping() || Date.now() - t0 > 220) return res(true);
        setTimeout(poll, 25);
      })();
    });
  }

  function nextPageWait() {
    try {
      if (WA2.text && typeof WA2.text.nextPageAsync === "function") {
        return Promise.resolve(WA2.text.nextPageAsync()).then(function (r) { return !!r; });
      }
      var more = !!(WA2.text && WA2.text.nextPage && WA2.text.nextPage());
      if (!more) return Promise.resolve(false);
      return pageSettling().then(function () { return true; });
    } catch (e) {
      return Promise.resolve(false);
    }
  }

  function turnPages() {
    return new Promise(function (res) {
      var guard = 0;
      (function loop() {
        nextPageWait().then(function (more) {
          if (!more || ++guard > 30) return res(true);
          waitTyping().then(loop);
        });
      })();
    });
  }

  function clearTimer() {
    if (state.timer) { clearTimeout(state.timer); state.timer = null; }
  }

  /* ---------- 一跳 / 一句 ---------- */
  function finish() {
    if (!state.active) return;
    toast("重演结束", 1600);
    stop();
  }

  function schedule(ms) {
    clearTimer();
    if (!state.active) return;
    state.timer = setTimeout(function () {
      state.timer = null;
      if (!state.active) return;
      step(state.ff ? { instant: true, mute: true } : { instant: false, mute: false });
    }, (ms === undefined) ? C.gapMs : ms);
  }

  /* 自动播放：等这一句「真正播完」（语音结束→字打完→页翻完），再停 C.gapMs 才切下一句。
     以前是 pending 一 resolve 就转页/排下一拍，语音还没落字就跳，显得太快。 */
  function autoNext(i) {
    waitTyping().then(function () {
      if (!state.active || !state.auto || state.ff || state.idx !== i) return;
      turnPages().then(function () {
        if (state.active && state.auto && !state.ff && state.idx === i) schedule(C.gapMs);
      });
    });
  }

  function step(opt) {
    if (!state.active) return false;
    var list = lines();
    var i = state.idx + 1;
    if (i >= list.length) { finish(); return false; }
    state.idx = i;
    var m = list[i] || {};
    /* 导入剧本的逐句演出（背景/CG/立绘/BGM）：**不在这里应用**。
       step() 一进来就换立绘，但文字/语音要等 TTS 合成完才出，看起来就是「立绘先跳、文本后到」。
       现在交给 wt-chat 的 renderNow（文字和语音一起出的那一刻）按 d.fx 应用。 */
    var p;
    var _needVoice = !!(m.role === "assistant" && !(opt && opt.mute) && jaOf(m));
    if (m.role === "user") p = showPlayerLine(m, opt && opt.instant);
    else if (m.role === "assistant") {
      /* 语音服务还没就绪（刚重启、正在加载）时，等它就绪再播这一句。
         否则 /api/tts 全返回 503，一句接一句翻下去整段都没声音
         （用户 2026-12-08 报「自动播放播到后面没声音」）。
         超时（90 秒）自动放行，不会卡死。 */
      if (_needVoice && WA2.voice && WA2.voice.whenReady) {
        p = WA2.voice.whenReady(90).then(function () {
          if (!state.active || state.idx !== i) return false;
          return renderHistoryLine(m, opt);
        });
      } else {
        p = renderHistoryLine(m, opt);
      }
    } else p = Promise.resolve(false);
    /* 这一句要出语音：预热先停手，免得它占着 TTS 合成锁、当前句反而卡在队列里等 */
    state.voiceBusy = !!(m && m.role === "assistant" && !(opt && opt.mute) && jaOf(m));
    state.pending = p;
    state.pendingDone = false;
    /* 预热窗口跟着当前句前进（只预后面 1 句）；晚 1.2 秒再发，让当前句的语音请求
       先排进 TTS 队列（以前 600ms 就开始预 3 句，当前句反而排在后面等）。 */
    if (state._pfTimer) { clearTimeout(state._pfTimer); state._pfTimer = null; }
    if (!state.ff && m && m.role === "assistant" && !(opt && opt.mute) && jaOf(m)) {
      state._pfTimer = setTimeout(function () {
        state._pfTimer = null;
        if (!state.active || state.ff || state.idx !== i) return;
        try { prefetchStart(i); } catch (e) {}
      }, 1200);
    }
    Promise.resolve(p).then(function () {
      state.voiceBusy = false;
      state.pendingDone = true;
      if (!state.active || state.idx !== i) return;
      if (state.ff) { schedule(C.ffMs); return; }
      if (state.auto) autoNext(i);
    });
    return true;
  }

  /* 点画面 / 空格：先结束打字，再翻页，最后才下一句（galgame 手感） */
  function advance() {
    if (!state.active) return false;
    if (state.ff) { setFF(false); return true; }
    if (state.auto) { setAuto(false); return true; }
    if (isTyping()) {
      try { (WA2.text && WA2.text.stopReveal) ? WA2.text.stopReveal() : window.stopReveal(); } catch (e) {}
      return true;
    }
    var paged = false;
    try { paged = !!(WA2.text && WA2.text.nextPage && WA2.text.nextPage()); } catch (e) {}
    if (paged) return true;
    try { if (WA2.voice && WA2.voice.stopSpeak) WA2.voice.stopSpeak(); } catch (e) {}
    return step({ instant: false, mute: false });
  }

  /* ---------- 自动 / 快进 ---------- */
  function paint() {
    try {
      var play = document.querySelector('#toolbar .tb[data-act="play"]');
      var ff = document.querySelector('#toolbar .tb[data-act="ff"]');
      if (play) play.classList.toggle("is-on", !!state.auto);
      if (ff) ff.classList.toggle("is-on", !!state.ff);
      document.body.classList.toggle("autoOn", !!state.auto);
      document.body.classList.toggle("ffOn", !!state.ff);
    } catch (e) {}
  }

  function setAuto(on) {
    if (!state.active) return false;
    if (on && state.ff) setFF(false);
    state.auto = !!on;
    clearTimer();
    paint();
    if (state.auto) {
      if (state.pendingDone) autoNext(state.idx);
      else Promise.resolve(state.pending).then(function () {
        if (state.active && state.auto && !state.ff) autoNext(state.idx);
      });
    }
    return state.auto;
  }

  function setFF(on) {
    if (!state.active) return false;
    if (on && state.auto) { state.auto = false; }
    state.ff = !!on;
    clearTimer();
    paint();
    if (state.ff) {
      /* 快进：当前这句的语音先掐掉，然后立即连翻 */
      try { if (WA2.voice && WA2.voice.stopSpeak) WA2.voice.stopSpeak(); } catch (e) {}
      try { if (WA2.text && WA2.text.stopReveal) WA2.text.stopReveal(); } catch (e) {}
      schedule(C.ffMs);
    }
    return state.ff;
  }

  /* ---------- 语音预热：按顺序把后面的句子合成进服务端缓存 ---------- */
  function voiceUrl(m, ja, text) {
    var t = (text === undefined) ? ja : text;
    var zhText = String(m.zh || m.content || "").trim();
    var zhMode = false;
    try { zhMode = !!(WA2.voice && WA2.voice.currentVoiceLang && WA2.voice.currentVoiceLang() === "zh"); } catch (e) {}
    var emo = String(m.emo || "").trim();
    if (!emo) { try { emo = window.emoOf ? String(window.emoOf(ja) || "") : ""; } catch (e) { emo = ""; } }
    var who = String(m.cid || m.speaker || "");
    if (zhMode) {
      /* 配音语言 = 中文：念中文字幕；不能带 speak_ja（后端见到会强制改回日语） */
      var zt = zhText || t;
      var qz = "text=" + encodeURIComponent(zt) + "&lang=zh" +
               "&emotion=" + encodeURIComponent(emo || "calm") +
               (m.dbg_ref ? "&ref=" + encodeURIComponent(m.dbg_ref) : "");
      if (who) qz += "&char=" + encodeURIComponent(who);
      return "/api/tts?" + qz;
    }
    var q = "text=" + encodeURIComponent(t) + "&lang=ja" +
            "&emotion=" + encodeURIComponent(emo || "calm") +
            /* 分句播放时 speak_ja 必须是**这一小段**：后端见到 speak_ja 就直接念它，
               传整句的话每段都会合成出整句、播三遍（用户 2026-12-03 报「上一句没说完下一句开始」） */
            "&speak_ja=" + encodeURIComponent(t);
    if (m && m.dbg_ref) q += "&ref=" + encodeURIComponent(m.dbg_ref);
    if (who) q += "&char=" + encodeURIComponent(who);
    return "/api/tts?" + q;
  }

  /* 从第 from 句开始往后预热；**当前句与其之前的句子不预热**（那些由播放自己请求）。
     优先级：当前句正在等语音（voiceBusy）时先别发预热请求 ——
     否则预热占着服务端的合成锁，播到的那句要排在它后面，用户看到的就是「点了没声音」。 */
  function prefetchStart(from) {
    if (!C.prefetch) return;
    state.prefetched = {};
    state.prefetching = true;
    state.buildId++;
    var bid = state.buildId;
    var _voiced = 0;              // 已经排队的「有语音」句数（只数有 ja 的）
    var _scan = 0;                // 扫描过的句数上限（旁白可能连续几十句）
    (function walk(i) {
      if (!state.prefetching || !state.active || bid !== state.buildId) return;
      var list = lines();
      if (i >= list.length) { state.prefetching = false; return; }
      /* 只预热当前句后面的「下一句有语音的台词」：
         剧本 85% 是旁白，按行数算窗口的话经常预到旁白上、真正要念的那句反而没预。
         往后最多扫 12 行、最多排 1 句（C.prefetchAhead），太多了会和当前句抢合成锁。 */
      if (_voiced >= (C.prefetchAhead || 1) || ++_scan > 12) { state.prefetching = false; return; }
      /* 已经播过的不用预热 */
      if (i <= state.idx) { setTimeout(function () { walk(i + 1); }, 0); return; }
      var m = list[i] || {};
      var ja = (m.role === "assistant") ? jaOf(m) : "";
      var _zhLine = String(m.zh || m.content || "").trim();
      var _zhMode = false;
      try { _zhMode = !!(WA2.voice && WA2.voice.currentVoiceLang && WA2.voice.currentVoiceLang() === "zh"); } catch (e) {}
      /* 中文配音：有中文字幕、是她的一句台词（带「」）才预热；
         日语模式仍只预热有日语原文的行；已固定语音的行不用再合成 */
      var _wanted = !m.audio && (_zhMode ? (!!_zhLine && !m.narr && /[「『]/.test(_zhLine)) : !!ja);
      if (!_wanted || state.prefetched[i]) { setTimeout(function () { walk(i + 1); }, 0); return; }
      state.prefetched[i] = 1;
      _voiced++;
      var f = window.fetch || (typeof fetch !== "undefined" ? fetch : null);
      if (!f) { state.prefetching = false; return; }
      /* 回放长句是按句读分段念的（wt-voice.speakReplyChunks）：这里只预第一段 ——
         它决定「这句话多久开始出声」；后面的段由 speakReplyChunks 边播边合成（流水线）。 */
      var _base = _zhMode ? _zhLine : ja;
      var chunks = [_base];
      try {
        if (WA2.voice && WA2.voice.splitChunks) {
          var _cs = WA2.voice.splitChunks(_base) || [];
          if (_cs.length) chunks = [_cs[0]];
        }
      } catch (e) { chunks = [_base]; }
      var ci = 0;
      (function nextChunk() {
        if (!state.prefetching || !state.active || bid !== state.buildId) return;
        if (ci >= chunks.length) { setTimeout(function () { walk(i + 1); }, 0); return; }
        var url;
        try { url = voiceUrl(m, ja, chunks[ci]); } catch (e) { url = ""; }
        ci++;
        var done = function () { setTimeout(nextChunk, 0); };
        try {
          /* 走 WA2.voice.prefetchUrl：和正式播放共用 URL 缓存，不会同一句合成两遍
             （以前这里直接 fetch，播放时 fetchVoice 不知道已经请求过，重复合成、重复排队）。 */
          var r = null;
          if (url) {
            if (WA2.voice && WA2.voice.prefetchUrl) r = WA2.voice.prefetchUrl(url);
            else r = f(url);
          }
          if (r && r.then) r.then(done, done);
          else done();
        } catch (e) { done(); }
      })();
    })(from + 1);
  }

  /* ---------- 开始 / 结束 ---------- */
  function start(fromIdx) {
    if (state.active) return false;
    var list = lines();
    if (!list.length) { toast("还没有可以重演的剧情", 2200); return false; }
    var busy = false;
    try { busy = !!(WA2.chat && WA2.chat.isBusy && WA2.chat.isBusy()); } catch (e) {}
    if (busy) { toast("正在输出，等这一句出来再重演", 2400); return false; }
    var i = parseInt(fromIdx, 10);
    if (isNaN(i)) i = 0;
    i = Math.max(0, Math.min(i, list.length - 1));

    snapshot();
    state.active = true;
    state.idx = i - 1;
    state.auto = false;
    state.ff = false;
    state.pending = null;
    state.pendingDone = true;
    try { if (WA2.auto && WA2.auto.isOn && WA2.auto.isOn()) WA2.auto.stop(); } catch (e) {}
    try { WA2.perf && WA2.perf.begin("REPLAYING"); } catch (e) {}
    try { document.body.classList.add("replayOn"); } catch (e) {}
    try { if (window.toggleBacklog) window.toggleBacklog(false); } catch (e) {}
    paint();
    /* 预热不在这里发：先让 step() 把当前句的语音请求排进 TTS 队列，
       再由 step() 的延时器预热后面几小句（以前先预热，当前句反而排到队尾）。 */
    step({ instant: false, mute: false });
    return true;
  }

  function stop() {
    if (!state.active) return false;
    state.active = false;
    state.auto = false;
    state.ff = false;
    state.prefetching = false;
    state.voiceBusy = false;
    state.buildId++;
    clearTimer();
    state.pending = null;
    state.pendingDone = true;
    try { if (WA2.voice && WA2.voice.stopSpeak) WA2.voice.stopSpeak(); } catch (e) {}
    try { document.body.classList.remove("replayOn"); document.body.classList.remove("ffOn"); } catch (e) {}
    paint();
    try { WA2.perf && WA2.perf.end("REPLAYING"); } catch (e) {}
    /* 先撤掉剧本自己的演出层（背景由 restore() 还原成快照里的那张） */
    try { if (WA2.storyfx) WA2.storyfx.clear(); } catch (e) {}
    restore();
    var _wasStory = !!state.storyLines;   /* 外部剧本回放：退出后回标题画面 */
    state.storyLines = null;
    if (_wasStory) { try { if (window.__onStoryStop) window.__onStoryStop(); } catch (e) {} }
    return true;
  }

  /* 电子小说匹配面板专用：原地跳到第 idx 句。
     不退出重演、不重新载入剧本，BGM 同一首继续播、背景按 0..idx 快进，
     避免以前每点一次「下一句」就走 __playStoryAt 导致 BGM 从头放、画面闪。 */
  function seekTo(idx) {
    if (!state.active || !state.storyLines) return false;
    var list = state.storyLines;
    idx = Math.max(0, Math.min(parseInt(idx, 10) || 0, list.length - 1));
    clearTimer();
    state.auto = false;
    state.ff = false;
    state.buildId++;
    state.pending = null;
    state.pendingDone = true;
    state.voiceBusy = false;
    try { if (WA2.voice && WA2.voice.stopSpeak) WA2.voice.stopSpeak(); } catch (e) {}
    try { if (WA2.storyfx && WA2.storyfx.seek) WA2.storyfx.seek(list, idx, true); } catch (e) {}
    state.idx = idx - 1;
    return step({ instant: true, mute: false });
  }

  /* 面板改了当前句的覆盖（立绘 / 名字 / 参考音频）：
     把补丁写进回放用的剧本快照，并立刻重画当前句，不用重新载入剧本。 */
  function patchLine(idx, patch, opts) {
    if (!state.active || !state.storyLines || !patch) return false;
    var m = state.storyLines[idx];
    if (!m) return false;
    function merge(dst) {
      if (!dst) return;
      if (patch.sprites !== undefined) {
        var multi = !!(dst.fx && dst.fx.cast && dst.fx.cast.length >= 2);
        var empty = !(patch.sprites || []).length;
        /* 多人场景：空覆盖 + clearScene 才是「收起整层」；没带 clearScene 的旧空覆盖忽略 */
        if (!(empty && multi && !patch.clearScene)) {
          dst.fx = dst.fx || {};
          dst.fx.sprites = patch.sprites;
          if (patch.clearScene && empty) dst.fx.clearScene = true;
          else delete dst.fx.clearScene;
        }
      }
      if (patch.speaker !== undefined) dst.speaker = patch.speaker;
      if (patch.cid !== undefined) dst.cid = patch.cid;
      if (patch.noName !== undefined) dst.noName = !!patch.noName;
      if (patch.ref !== undefined) dst.dbg_ref = patch.ref;
    }
    merge(m);
    try { if (window.__storyLines && window.__storyLines[idx]) merge(window.__storyLines[idx]); } catch (e) {}
    if (parseInt(idx, 10) !== state.idx) return true;
    clearTimer();
    state.pending = null;
    state.pendingDone = true;
    state.voiceBusy = false;
    try { if (WA2.voice && WA2.voice.stopSpeak) WA2.voice.stopSpeak(); } catch (e) {}
    try { if (WA2.storyfx && WA2.storyfx.seek) WA2.storyfx.seek(state.storyLines, state.idx, true); } catch (e) {}
    var cur = state.idx;
    state.idx = cur - 1;
    /* 参考音频改动要重合成语音，所以 mute:false；其它改动保持 mute，避免每改一个字就重念一遍 */
    return step({ instant: true, mute: !(opts && opts.voice) });
  }

  /* 匹配面板刚把一句的语音固定到 story JSON 后，把内存里的回放快照也标记好；
     这样紧接着进回想 / 重播不会还用旧的 TTS 路径。 */
  function setLineAudio(idx, audio) {
    if (!state.storyLines) return false;
    var m = state.storyLines[idx];
    if (!m) return false;
    m.audio = String(audio || "");
    try { if (window.__storyLines && window.__storyLines[idx]) window.__storyLines[idx].audio = m.audio; } catch (e) {}
    return true;
  }

  /* ---------- 事件：只在重演中接管（capture，早于 wt-nav / wt-auto） ---------- */
  function hiddenUI() {
    return document.body.classList.contains("uiHidden");
  }
  /* 回想面板开着时，键盘/点击/右键都交给回想面板自己处理：
     以前回放里按 Esc 会直接退出回放（面板还开着）、点面板外还会翻页（2026-12-03 报「点回想键直接退出」）。 */
  function backlogShowing() {
    try {
      var p = document.getElementById("historyPanel");
      if (p && p.classList.contains("show")) return true;
      return document.body.classList.contains("histOpen");
    } catch (e) { return false; }
  }
  function toggleHideUI() {
    document.body.classList.toggle("uiHidden");
  }
  function onDocClick(e) {
    if (!state.active) return;
    /* 隐藏 UI 状态下点一下 = 把界面叫回来（galgame 手感；以前这一下会直接翻到下一句） */
    if (hiddenUI()) {
      e.preventDefault();
      e.stopImmediatePropagation();
      toggleHideUI();
      return;
    }
    var t = e.target;
    var tb = (t && t.closest) ? t.closest("#toolbar .tb") : null;
    if (tb) {
      var a = tb.dataset ? tb.dataset.act : "";
      if (a === "play") { e.preventDefault(); e.stopImmediatePropagation(); setAuto(!state.auto); return; }
      if (a === "ff") { e.preventDefault(); e.stopImmediatePropagation(); setFF(!state.ff); return; }
      if (a === "rew") {
        /* 回想键：回放中**不能 stop()** —— 那样会走 __onStoryStop 直接回标题，
           用户看到的就是「点回想键直接退出」（2026-12-03 报）。
           回想的行本来就是从剧本来的（wt-backlog 的 backlogSource 认 __storyLines），
           点某一行会走 __storyJump 从那句重播。这里只把自动/快进停掉，
           免得面板开着的时候后面还在翻页。 */
        e.preventDefault(); e.stopImmediatePropagation();
        setAuto(false);
        setFF(false);
        try {
          if (window.toggleBacklog) window.toggleBacklog(!backlogShowing());
        } catch (err) {}
        return;
      }
      /* 右下角那个按钮 = 隐藏 UI（和聊天界面一致），**不是**退出回放；
         退出回放走 ESC / 右键。用户 2026-12-03 报「隐藏 UI 键变成了退出」。 */
      if (a === "close") { e.preventDefault(); e.stopImmediatePropagation(); toggleHideUI(); return; }
      return;   /* 其它工具栏按钮照常（存档 / 读档 / 设置 / 回想） */
    }
    if (t && t.closest && (t.closest("#inputBar") || t.closest("#menuBar") || t.closest(".choiceWrap")
        || t.closest("#historyPanel"))) return;   /* 回想面板自己处理（点行 = 从这句重演） */
    if (backlogShowing()) return;                /* 回想开着：点空白处不翻页 */
    var gs = document.getElementById("gameScreen");
    if (gs && t && gs.contains(t)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      advance();
    }
  }

  function onDocKey(e) {
    if (!state.active) return;
    if (backlogShowing()) return;      /* Esc 关回想（wt-nav 处理），别退出回放 */
    if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); stop(); return; }
    if (e.key === " " || e.key === "Enter") { e.preventDefault(); e.stopImmediatePropagation(); advance(); }
  }

  function onDocCtx(e) {
    if (!state.active) return;
    if (backlogShowing()) return;      /* 回想开着：右键先关回想（game.js 处理） */
    e.preventDefault();
    e.stopImmediatePropagation();
    /* 隐藏 UI 时右键 = 先把界面叫回来，再右键一次才退出回放 */
    if (hiddenUI()) { toggleHideUI(); return; }
    stop();
  }

  try {
    document.addEventListener("click", onDocClick, true);
    document.addEventListener("keydown", onDocKey, true);
    document.addEventListener("contextmenu", onDocCtx, true);
  } catch (e) {}

  var api = {
    start: start,
    /* P0：用外部剧本列表回放（不碰 window.__history / 存档） */
    startWith: function (list, fromIdx) {
      if (state.active) return false;
      if (!list || !list.length) { toast("这部还没导入", 2200); return false; }
      state.storyLines = list.slice();
      var r = start(fromIdx || 0);
      if (!r) state.storyLines = null;
      return r;
    },
    isStory: function () { return !!state.storyLines; },
    stop: stop,
    seek: seekTo,
    patchLine: patchLine,
    setLineAudio: setLineAudio,
    advance: advance,
    next: advance,
    setAuto: setAuto,
    toggleAuto: function () { return setAuto(!state.auto); },
    setFF: setFF,
    toggleFF: function () { return setFF(!state.ff); },
    isActive: function () { return state.active; },
    index: function () { return state.idx; },
    count: function () { return lines().length; },
    state: function () {
      return { active: state.active, index: state.idx, count: lines().length,
               auto: state.auto, ff: state.ff };
    },
    config: C
  };
  WA2.replay = api;
  if (WA2.register) WA2.register("replay", api);
  window.__replay = api;
})();
