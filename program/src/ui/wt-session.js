/* session.js —— 从 game.js 搬出的功能块（逻辑未改）
 * 挂载：WA2.session；同时同步到 window 以兼容旧调用。
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = (WA2.util && WA2.util.$) || function (id) { return document.getElementById(id); };

  function sessionSave() {
    try {
      /* 返回 promise：切角色前要等这一笔写完再换人，
         否则后端已经把存档目录切到新角色，这一笔会落到别人名下 */
      return fetch("/api/session/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          slot: "auto",
          messages: (window.__history || history || []),
          meta: (window.__saveMeta && window.__saveMeta()) ||
                { bg: (document.body.dataset.bg || ""), outfit: (WA2.state.outfit || ""),
                  items: (WA2.state.items || []).slice(),
                  collar: WA2.state.collar ? 1 : 0, at: Date.now() }
        })
      }).catch(function () {});
    } catch (e) { return null; }
  }

  /* 读档：存档里带着「当时还没选的分支」就原样摆回来，不再问模型。
     反过来，读的档里没有这一项时，手上还开着的旧选项也要收掉——
     否则会出现「读了个没分支的档，屏幕上还挂着上一个档的选项」。 */
  function restoreChoices(meta) {
    try {
      var c = meta && meta.choice;
      var has = !!(c && c.length);
      var ch = window.WA2 && WA2.choices;
      if (has && ch && ch.show) {
        ch.show(c);
        return true;
      }
      if (ch && ch.isOpen && ch.isOpen()) ch.hide();
    } catch (e) {}
    return false;
  }

  /* 读档：保持 history 是同一个数组（别的模块持有引用），只换内容 */
  function applyHistory(arr) {
    history.length = 0;
    (arr || []).forEach(function (m) { history.push(m); });
    window.__history = history;
  }

  /* 最后一句和纱的话（读档后要显示并重播）。
     原来两处各抄了一遍同样的 for 循环，合成一个。 */
  function lastAssistant() {
    for (var i = history.length - 1; i >= 0; i--) {
      var m = history[i];
      if (m && m.role === "assistant") {
        /* 整条原样带出来：以前只取 zh/ja/emo，丢了 narr（旁白）和 speaker（谁说的），
           于是读档时**不管最后一条是什么**都当"当前角色的台词"：
           旁白被包上「」、还被送进语音合成。 */
        return { zh: m.zh || m.content || "",
                 ja: m.content || m.ja || "",
                 emo: m.emo || "",
                 narr: !!m.narr,
                 speaker: m.speaker || "",
                 cid: m.cid || "",
                 act: m.act || m.action_zh || "" };
      }
    }
    return { zh: "", ja: "", narr: false, speaker: "", cid: "" };
  }

  /* 开头是不是括号（（ ( 【 [）——用字符比较而不是正则，
     多字节括号 + 方括号转义写正则容易在别的解析器里出岔子 */
  function startsParen(s) {
    s = String(s || "").trim();
    if (!s) return false;
    var c = s.charAt(0);
    return c === "（" || c === "(" || c === "【" || c === "[";
  }

  /* 这一行是不是旁白：显式标记优先，其次看开头是不是括号（老存档没标记） */
  function isNarrLine(line) {
    if (!line) return false;
    if (line.narr) return true;
    return startsParen(line.zh) || startsParen(line.ja);
  }

  /* 有没有日语假名：没有就说明存的是中文字幕，别拿去喂日语语音模型 */
  function hasKana(s) {
    s = String(s || "");
    for (var i = 0; i < s.length; i++) {
      var c = s.charCodeAt(i);
      if (c >= 0x3040 && c <= 0x30ff) return true;
    }
    return false;
  }

  /* 读档回显那一句：和平时一样，角色台词包「」，旁白不包 */
  function quoteLine(text) {
    var s = (text || "").trim();
    if (!s) return "";
    if (/^[（(【]/.test(s)) {                          /* 旁白：去括号、不加「」 */
      return s.replace(/^[（(【\[]+/, "").replace(/[）)】\]]+$/, "").trim();
    }
    return "「" + s.replace(/^[「『]+|[」』]+$/g, "") + "」";
  }

  /* 读档后重新问一次「多角色开着没 / 阵容有谁」（后端已按存档恢复，
     这里只是让前端的 __voiceMap 和 genOn 立刻跟上，不用等 5 秒轮询） */
  function refreshSceneFlags() {
    try {
      if (window.WA2 && WA2.play && WA2.play.refresh) WA2.play.refresh();
    } catch (e) {}
  }


  loadActiveId();

  /* 记住当前角色 id：存档要用它做绑定（别依赖 game.js 里的局部变量） */
  function loadActiveId() {
    return fetch("/api/character/list", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) { window.__activeCharId = (d && d.active) || ""; return window.__activeCharId; })
      .catch(function () { return ""; });
  }

  function sessionRestore() {
    return fetch("/api/session/load?slot=auto", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.ok) {
          /* 存档 schema 读不了的时候说清楚原因，别静默当没有存档 */
          var e = d && d.error, t = window.__toast || function () {};
          if (e === "save_too_new") t("存档来自更新版本，请先升级程序");
          else if (e === "corrupt") t("存档已损坏，读不出来");
          else if (e === "migrate_failed" || e === "migrate_missing") t("存档升级失败，原档已备份");
          return false;
        }
        if (!d.messages || !d.messages.length) return false;
        applyHistory(d.messages);
        refreshSceneFlags();          /* 后端已按 meta.scene 恢复阵容/导演开关 */
        const meta = d.meta || {};
        /* 存档绑定角色：后端读档时已按 meta.char 自动切换（2026-12-09 多角色存档互通），
           这里只需要把前端状态（名字/立绘/开场白）跟着换过来。 */
        if (d.switched) {
          try { window.__activeCharId = d.char || d.switched; } catch (e) {}
          try {
            if (window.afterCharacter) {
              window.afterCharacter({ ok: true, id: d.char || d.switched,
                                      name: d.char_name || d.char || d.switched });
            }
          } catch (e) {}
        }
        if (meta.bg) { setBg(meta.bg); }
        else if (!currentBgName()) { setBg("classroom"); }   /* 旧档没存背景：别让它是空的，否则之后存的档也空 */
        if (meta.outfit) { WA2.state.outfit = meta.outfit; }
        /* 已装备小物件（老存档没有这一项 → 清空，别把上一次会话的装备带进来） */
        WA2.state.items = Array.isArray(meta.items) ? meta.items.slice() : [];
        WA2.state.collar = !!(meta.collar === 1 || meta.collar === "1" || meta.collar === true);
        /* 立绘表情 / BGM 按存档还原（以前这里只还原背景，表情停在默认） */
        try {
          try { WA2.voice.setEmotion(meta.emo || "calm"); } catch (e) {}
          var _spriteEmo = meta.emo || "calm";
          setSpriteByScene(meta.bg || "classroom", _spriteEmo, true, meta.outfit || "");
          if (meta.bgm) setBgm(meta.bgm, 600);
        } catch (e) {}
        replayLastLine();
        if (meta.outfit) {
          try { setSpriteByScene(meta.bg || "classroom", "calm", true, meta.outfit); } catch (e) {}
        }
        console.log("[session] 已恢复", history.length, "条");
        try { rebuildBacklog(); } catch (e) {}
        restoreChoices(meta);
        return true;
      })
      .catch(function () { return false; });
  }

  /* 启动时问后端：上次是不是正常退出。不是就提示一句（存档本身仍走「继续」恢复） */
  function runStateCheck() {
    return fetch("/api/run/state", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d && d.ok && d.dirty_exit) {
          var t = window.__toast || function () {};
          t(d.has_autosave ? "上次没有正常退出，可从「继续」恢复" : "上次没有正常退出", 4000);
          console.log("[run] 上次异常退出", d.prev || {});
        }
        return d || null;
      })
      .catch(function () { return null; });
  }

  document.addEventListener("DOMContentLoaded", function () {
    setTimeout(runStateCheck, 1500);
  });

  /* 读档：把存档恢复到当前对话并进入游戏 */
  /* 当前背景名：真正的值由 game.js 的 setBg 写在 body.dataset.bg 上；
     这个文件里那个 currentBg 从来没被赋过值，别再读它 */
  function currentBgName() {
    try { return document.body.dataset.bg || ""; } catch (e) { return ""; }
  }

  /* 去掉首尾括号（旁白显示用）：只处理成对的（ ） ( ) 【 】 [ ] */
  function stripParens(text) {
    var s = String(text || "").trim();
    var pairs = [["（", "）"], ["(", ")"], ["【", "】"], ["[", "]"]];
    var changed = true;
    while (changed && s) {
      changed = false;
      for (var i = 0; i < pairs.length; i++) {
        var a = pairs[i][0], b = pairs[i][1];
        if (s.charAt(0) === a && s.charAt(s.length - 1) === b) {
          s = s.slice(1, -1).trim();
          changed = true;
        }
      }
    }
    return s;
  }

  /* 读档后回显最后一条，并只在"确实是她说的一句台词"时配音：
       · 旁白 → 只显示（不加「」、不配音）；
       · 别人说的 → 显示「名字：…」，不配音（那个角色的音色未必跟这个存档走）；
       · 当前角色说的 → 包「」，日语原文里有假名才配音。 */
  function replayLastLine() {
    var line = lastAssistant();
    if (!line.zh) return;
    var rawZh = String(line.zh || "").trim();
    var ja = String(line.ja || "").trim();
    var narr = isNarrLine(line);
    var speaker = String(line.speaker || "").trim();
    var cid = String(line.cid || "").trim();
    var me = String((typeof CHAR_NAME !== "undefined" && CHAR_NAME) ? CHAR_NAME : "");
    var myId = String(window.__activeCharId || "");
    var isOther = !narr && !!speaker && speaker !== me &&
                  (!cid || (!!myId && cid !== myId));

    var shown;
    /* 中日显示切换：日文模式优先显示这一句的日语原文（旁白没有原文，仍中文） */
    var disp = (WA2.lang && WA2.lang.isJa && WA2.lang.isJa() && ja) ? ja : rawZh;
    if (narr) {
      shown = stripParens(disp);
    } else if (isOther) {
      shown = speaker + "：" + quoteLine(disp);
    } else {
      shown = quoteLine(disp);
    }
    /* 记住最后一句，切换文本语言时 redrawCurrent() 直接重画（写入归 wt-chat） */
    try {
      if (WA2.chat && WA2.chat.setLastShown) {
        WA2.chat.setLastShown({ zh: rawZh, ja: ja, narr: narr, prefix: isOther ? speaker : "" });
      }
    } catch (e) {}
    try { showReply(shown); } catch (e) { $("msgText").textContent = shown; }
    /* 读档后左上角动作文本也要还原（以前只有重演才有，读档进来动作区是空的） */
    try {
      if (!narr) {
        var _act = String(line.act || line.action_zh || "").trim();
        if (WA2.chat && WA2.chat.setPendingAction) WA2.chat.setPendingAction(_act, "");
        if (typeof renderThinking === "function") renderThinking();
      }
    } catch (e) {}

    if (narr || isOther) return;          /* 旁白 / 别人的话：不出语音 */
    if (!ja || !hasKana(ja)) return;      /* 没有日语原文（存的是中文字幕）：不念 */
    speakLineJa(ja, line.emo || window.__lastEmo || "", cid || "", rawZh);
  }

  window.__loadSession = function (data) {
    try {
      applyHistory(data.messages);
      refreshSceneFlags();            /* 后端已按 meta.scene 恢复阵容/导演开关 */
      const meta = data.meta || {};
      showScreen("gameScreen");
      titleBgmStarted = true;
      if (meta.bg) { setBg(meta.bg); }
      else if (!currentBgName()) { setBg("classroom"); }
      if (meta.outfit) { WA2.state.outfit = meta.outfit; }
      WA2.state.items = Array.isArray(meta.items) ? meta.items.slice() : [];
      WA2.state.collar = !!(meta.collar === 1 || meta.collar === "1" || meta.collar === true);
      try { WA2.voice.setEmotion(meta.emo || "calm"); } catch (e) {}
      var _spriteEmo = meta.emo || "calm";
      setSpriteByScene(meta.bg || "classroom", _spriteEmo, true, meta.outfit || "");
      gdiRenderName(CHAR_NAME, $("namePlate"));
      setBgm(meta.bgm || meta.emo || "calm", 600);
      replayLastLine();
      try { rebuildBacklog(); } catch (e) {}
      /* 存档里存着「还没选的分支」：摆回来，并且不要抢输入框焦点 */
      var hadChoices = restoreChoices(meta);
      if (!hadChoices) setTimeout(function () { $("input").focus(); }, 300);
    } catch (e) { console.warn("load session failed", e); }
  };

  /* 存档界面用：取当前会话要写进 meta 的东西（背景 / 立绘 / 待选分支）
     currentBg、currentOutfit 是模块内变量，这里只读不写 */
  window.__saveMeta = function () {
    var meta = {
      /* 背景名以 setBg 写进 body.dataset 的为准 */
      bg: (document.body.dataset.bg || ""),
      outfit: (WA2.state.outfit || ""),
      /* 已装备小物件：换套衣服时后端要把它们一起喂给生图模型，别丢 */
      items: (WA2.state.items || []).slice(),
      /* 装备标记：持久状态，读档后还要保持 */
      collar: WA2.state.collar ? 1 : 0,
      /* 立绘表情和 BGM 也要存：以前读档写死 calm，导致「回到默认立绘和场景」 */
      emo: (window.__lastEmo || ""),
      char: (window.__activeCharId || ""),
      bgm: (WA2.audio && WA2.audio.current) || "",
      at: Date.now()
    };
    /* 选择分支开着、而且一条都没选 → 把这几个选项一起存。
       已经选过的这一层已经关了，pendingOptions() 会给 null。 */
    try {
      var c = (WA2.choices && WA2.choices.pendingOptions) ? WA2.choices.pendingOptions() : null;
      if (c && c.length) meta.choice = c;
    } catch (e) {}
    return meta;
  };
  /* 存档界面用：按场景名取背景图，给槽位缩略图用 */
  window.__bgThumb = function (name) { return bgSrc(name); };
  /* 调试/探针用：直接切到某张场景图（传 CG 的 id，或旧背景名） */
  window.__scenePreview = function (name) { setBg(name); return { bg: currentBgName(), url: bgSrc(name) }; };
  /* 工具栏提示（快速存档/读档暂未开放时用） */
  window.__saveHint = function (msg) {
    var h = document.getElementById("tbHint");
    if (!h) return;
    h.textContent = msg;
    clearTimeout(window.__saveHintTimer);
    window.__saveHintTimer = setTimeout(function () { h.textContent = ""; }, 1500);
  };

  /* 存档界面用：把当前画面（背景 + 立绘 / CG）截成缩略图，160x100，和槽位同比例。
     返回 Promise<string>：要等图片 onload 再画。以前是同步画，剧本回放的背景在
     #bgLayer 的 CSS background 上、__curBg 是空的 —— 缩略图就是一片黑
     （用户 2026-12-03 报「存档槽位缩略图一片黑」）。 */
  window.__grabThumb = function () {
    try {
      var W = 160, H = 100;
      var cv = document.createElement("canvas");
      cv.width = W; cv.height = H;
      var g = cv.getContext("2d");
      g.fillStyle = "#0a1622"; g.fillRect(0, 0, W, H);
      var stage = document.getElementById("stage");
      var sr = stage ? stage.getBoundingClientRect() : { left: 0, top: 0, width: 1280, height: 720 };
      function load(src) {
        return new Promise(function (res) {
          if (!src || src.slice(0, 5) === "blob:") { res(null); return; }
          var im = new Image();
          im.onload = function () { res(im); };
          im.onerror = function () { res(null); };
          im.src = src;
        });
      }
      function cover(im) {
        if (!im || !im.naturalWidth) return;
        var s = Math.max(W / im.naturalWidth, H / im.naturalHeight);
        var w = im.naturalWidth * s, h = im.naturalHeight * s;
        g.drawImage(im, (W - w) / 2, (H - h) / 2, w, h);
      }
      function drawEl(im, el) {
        if (!im || !im.naturalWidth || !el || !sr.width || !sr.height) return;
        var r = el.getBoundingClientRect();
        var op = parseFloat(el.style.opacity || "1");
        if (isNaN(op)) op = 1;
        g.globalAlpha = Math.max(0, Math.min(1, op));
        g.drawImage(im,
          (r.left - sr.left) / sr.width * W, (r.top - sr.top) / sr.height * H,
          r.width / sr.width * W, r.height / sr.height * H);
        g.globalAlpha = 1;
      }
      var onStory = false;
      try { onStory = document.body.classList.contains("storyOn"); } catch (e) {}
      var chain = Promise.resolve();
      if (onStory) {
        var bgU = "";
        try {
          /* 不用复杂正则（check_split 的简易词法器会被转义引号绕晕），手工拆 url(...) */
          var l = document.getElementById("bgLayer");
          var v = l ? (window.getComputedStyle(l).backgroundImage || "") : "";
          var i0 = v.indexOf("url(");
          if (i0 >= 0) {
            var s0 = v.slice(i0 + 4);
            var i1 = s0.indexOf(")");
            if (i1 >= 0) s0 = s0.slice(0, i1);
            /* 引号用 charCode 判断（34 = "，39 = '）：别在源码里写引号字符本身，
               check_split 的简易字符串剥离会被 `'"'` 这种写法带偏 */
            var c0 = s0.charCodeAt(0);
            if (c0 === 34 || c0 === 39) s0 = s0.slice(1);
            var n0 = s0.length;
            var c1 = n0 ? s0.charCodeAt(n0 - 1) : 0;
            if (c1 === 34 || c1 === 39) s0 = s0.slice(0, -1);
            bgU = s0;
          }
        } catch (e) {}
        chain = chain.then(function () { return load(bgU); }).then(function (im) { cover(im); });
        var cgEl = document.getElementById("storyCg");
        if (cgEl && cgEl.getAttribute("src") && cgEl.style.opacity !== "0") {
          var cgU = cgEl.getAttribute("src");
          chain = chain.then(function () { return load(cgU); }).then(function (im) { cover(im); });
        }
        var box = document.getElementById("storySprites");
        var imgs = box ? Array.prototype.slice.call(box.querySelectorAll("img")) : [];
        imgs.forEach(function (el) {
          chain = chain.then(function () { return load(el.getAttribute("src") || ""); })
                       .then(function (im) { drawEl(im, el); });
        });
      } else {
        var bg = window.__curBg;
        chain = chain.then(function () { return bg; }).then(function (im) { cover(im); });
        var sp = document.getElementById("sprite");
        if (sp && sp.naturalWidth) {
          chain = chain.then(function () { return sp; }).then(function (im) { drawEl(im, sp); });
        }
      }
      return chain.then(function () { return cv.toDataURL("image/jpeg", 0.72); })
                  .catch(function () { return ""; });
    } catch (e) { return Promise.resolve(""); }
  };

  /* ---------- 场景切换 ---------- */

  /* 开新游戏：清空对话历史（**必须走这里**）。
     以前 wt-nav 里直接写 `history = []` —— 那不是本模块的数组，而是浏览器的
     `window.history`，等于把 History API 覆盖成数组、而真正的历史一条没清：
     点「开始游戏」后回想里还是上一局内容（2026-11-06 用户反馈）。
     顺带用同一个数组引用（applyHistory 保持引用不变），别处的 window.__history 也跟着空。 */
  function clearHistory() {
    applyHistory([]);
    return true;
  }

  var _exp = {};
  var _names = ["sessionRestore", "sessionSave", "runStateCheck", "clearHistory"];
  for (var _i = 0; _i < _names.length; _i++) {
    try { var _f = eval(_names[_i]); if (typeof _f === "function") { _exp[_names[_i]] = _f; window[_names[_i]] = _f; } } catch (e) {}
  }
  WA2.session = _exp;
  /* 用函数覆盖导出串里的同名变量（那个 currentBg 永远是 null） */
  try { WA2.session.currentBg = currentBgName; } catch (e) {}
  WA2.register("session", _exp);
  /* __export_all__ */
  ["sessionRestore", "sessionSave", "clearHistory", "W", "WA2", "_exp", "_names", "bg", "cv", "g", "h", "meta", "r", "s", "sp", "sr", "stage", "w"].forEach(function (n) {
    try { var v = eval(n); if (v !== undefined) { window[n] = v; } } catch (e) {}
  });
})();
