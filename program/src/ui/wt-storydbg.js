/* 电子小说逐句匹配调试面板（独立面板）
 *
 * 入口：菜单「系统 → 电子小说匹配面板」，或 Ctrl+Shift+E，或 window.__openStoryDbg()。
 * 数据：/api/storydbg/*。
 *   · 每篇剧本一个**特殊存档槽**（按剧本列表顺序，第 1 篇 = 100，依次递减），
 *     槽里存：进度（第几句）+ 逐句覆盖（立绘 / 语音参考音频 / 名字标注 / 旁白）+ 是否已固定；
 *   · 改动即时保存（面板里「自动记录」可关；关掉后点「保存」）；
 *   · 整篇匹配完点「固定本篇」= 标记完成并锁定（可解锁）。只写 story_dbg，不改 story/<id>.json。
 * 挂载：window.__openStoryDbg / window.__storyDbgFetchApply
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = function (id) { return document.getElementById(id); };
  var AUTO_KEY = "storyDbgAuto";
  var LAST_KEY = "storyDbgLast";

  var S = {
    stories: [], cur: "", st: null, msgs: [], line: 0,
    sprites: [], spriteDims: {}, refs: null, char: "", auto: true, dirty: {},
    sprChar: "",             /* 立绘筛选：""=全部，否则角色前缀（kaz/set/koh…） */
    open: false, saveTimer: null, pollTimer: null
  };

  function esc(s) {
    return String(s === undefined || s === null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
  function toast(m, ms) { try { if (window.__toast) window.__toast(m, ms || 1800); } catch (e) {} }

  function get(url) {
    return fetch(url, { cache: "no-store" }).then(function (r) { return r.json(); });
  }
  function post(url, body) {
    return fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    }).then(function (r) { return r.json(); });
  }

  /* ---------------- 状态 / 覆盖 ---------------- */
  function linesOf(st) { return (st && st.lines) || {}; }
  /* 自动记录关闭时，改动先放在 S.dirty 里；读当前句也要把待保存的合并进来，
     否则刚选完参考音频，renderRef() 会拿旧的（空）值把下拉框又清掉。 */
  function rec(i) {
    var r = linesOf(S.st)[String(i)] || {};
    var d = S.dirty[i];
    if (d) r = Object.assign({}, r, d);
    return r;
  }
  function baseMsg(i) { return S.msgs[i] || {}; }
  function baseMultiFrom(m) {
    var c = (m && m.fx && m.fx.cast) || [];
    return c.length >= 2;
  }
  function baseMulti(i) { return baseMultiFrom(baseMsg(i)); }
  function effSprites(i) {
    var r = rec(i);
    if (r.sprites !== undefined) {
      /* 多人场景里旧版点过的「清空」（sprites:[] 且没有 clearScene）不再算数：
         收起整层要用新标记 clearScene；只清主图会让其余在场者自动补上 */
      if (!r.sprites.length && baseMulti(i) && !r.clearScene) return (baseMsg(i).fx || {}).sprites || [];
      return r.sprites || [];
    }
    return (baseMsg(i).fx || {}).sprites || [];
  }
  function mergeInto(sid, msgs, st) {
    try {
      var L = (st && st.lines) || {};
      Object.keys(L).forEach(function (k) {
        var i = parseInt(k, 10), m = msgs[i];
        if (!m) return;
        var r = L[k] || {};
        if (r.sprites !== undefined) {
          m.fx = m.fx || {};
          /* 多人场景：旧的空覆盖（没有 clearScene）忽略，沿用主图；要清整层用 clearScene */
          if (!r.sprites.length && baseMultiFrom(m) && !r.clearScene) {
            /* 保持 base fx.sprites 不变 */
          } else {
            m.fx.sprites = r.sprites;
            if (r.clearScene && !r.sprites.length) m.fx.clearScene = true; else delete m.fx.clearScene;
          }
        }
        if (r.ref !== undefined) m.dbg_ref = r.ref;
        if (r.speaker !== undefined) m.speaker = r.speaker;
        if (r.cid !== undefined) m.cid = r.cid;
        if (r.noName !== undefined) m.noName = !!r.noName;
      });
    } catch (e) {}
    return msgs;
  }
  /* 剧本载入时（wt-story.js）同步调用：把覆盖合进 messages */
  window.__storyDbgFetchApply = function (sid, msgs) {
    try {
      var x = new XMLHttpRequest();
      x.open("GET", "/api/storydbg/get?s=" + encodeURIComponent(sid), false);
      x.send(null);
      var st = JSON.parse(x.responseText || "{}");
      mergeInto(sid, msgs, st);
      if (String(sid) === String(S.cur)) { S.st = st; }
    } catch (e) {}
    return msgs;
  };

  /* ---------------- 保存 ---------------- */
  function replayingThis() {
    try {
      return !!(window.WA2 && WA2.replay && WA2.replay.isActive && WA2.replay.isActive() &&
        WA2.replay.isStory && WA2.replay.isStory() &&
        String(((window.__storyMeta || {}).story_id) || "") === String(S.cur));
    } catch (e) { return false; }
  }
  /* 改了当前句：面板只重画受影响的部分（不重建整块面板，避免闪），
     回放里的当前句也立刻重画（不重载剧本、不动 BGM） */
  function applyChange(i, patch, opts) {
    try {
      if (patch && patch.sprites !== undefined) renderSprites();
      if (patch && (patch.speaker !== undefined || patch.cid !== undefined || patch.noName !== undefined)) {
        renderName();
      }
      if (patch && patch.ref !== undefined) renderRef();
      renderLine();
    } catch (e) {}
    if (!replayingThis()) return;
    try { WA2.replay.patchLine(i, patch, opts); } catch (e) {}
  }
  function markLine(i, patch, opts) {
    if (!S.cur) return;
    if (S.st && S.st.finalized) { toast("这篇已固定，先「解锁」再改", 2200); return; }
    if (S.auto) {
      post("/api/storydbg/update", { story: S.cur, line: i, patch: patch }).then(function (d) {
        if (d && d.ok) {
          S.st = S.st || {}; S.st.lines = S.st.lines || {};
          var r = S.st.lines[String(i)] || {};
          Object.keys(patch).forEach(function (k) { r[k] = patch[k]; });
          S.st.lines[String(i)] = r;
          setMsg("已自动保存 " + nowStr());
          applyChange(i, patch, opts);
        } else { setMsg("保存失败：" + ((d && d.error) || "?")); }
      }).catch(function (e) { setMsg("保存失败：" + e); });
    } else {
      S.dirty[i] = Object.assign(S.dirty[i] || {}, patch);
      setMsg("待保存（自动记录已关）");
      applyChange(i, patch, opts);
    }
  }
  function saveDirty() {
    var keys = Object.keys(S.dirty);
    if (!keys.length) { setMsg("没有待保存的改动"); return; }
    var chain = Promise.resolve();
    var saved = {};
    keys.forEach(function (k) {
      chain = chain.then(function () {
        return post("/api/storydbg/update", { story: S.cur, line: parseInt(k, 10), patch: S.dirty[k] })
          .then(function (d) {
            if (d && d.ok) {
              S.st = S.st || {}; S.st.lines = S.st.lines || {};
              var r = S.st.lines[k] || {};
              Object.keys(S.dirty[k]).forEach(function (f) { r[f] = S.dirty[k][f]; });
              S.st.lines[k] = r;
              saved[k] = S.dirty[k];
            }
          });
      });
    });
    chain.then(function () {
      Object.keys(saved).forEach(function (k) {
        if (!replayingThis()) return;
        try { WA2.replay.patchLine(parseInt(k, 10), saved[k]); } catch (e) {}
      });
      S.dirty = {};
      renderLine();
      setMsg("已保存 " + nowStr());
    });
  }
  function saveProgress(i) {
    if (!S.cur || !S.auto) return;
    clearTimeout(S.saveTimer);
    S.saveTimer = setTimeout(function () {
      post("/api/storydbg/progress", { story: S.cur, line: i }).catch(function () {});
    }, 700);
  }
  function nowStr() {
    var d = new Date();
    function p(n) { return (n < 10 ? "0" : "") + n; }
    return p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
  }
  function setMsg(t) { var el = $("dbMsg"); if (el) el.textContent = t; }

  /* ---------------- 面板骨架 ---------------- */
  function ensure() {
    if ($("storyDbgPanel")) return;
    var d = document.createElement("div");
    d.id = "storyDbgPanel";
    d.style.display = "none";
    d.innerHTML =
      '<div class="db-h">电子小说逐句匹配<span id="dbX" title="关闭">×</span></div>' +
      '<div class="db-row"><select id="dbStory" title="剧本 / 特殊存档槽"></select>' +
      '<span id="dbSlot" class="db-dim"></span></div>' +
      '<div class="db-row db-small"><label><input type="checkbox" id="dbAuto"> 自动记录</label>' +
      '<span id="dbFix" class="db-dim"></span></div>' +
      '<div class="db-row">' +
      '<button id="dbPlay" title="从当前句进入/继续回放">进入/继续</button>' +
      '<button id="dbPrev">上一句</button><button id="dbNext">下一句</button>' +
      '<button id="dbSave">保存</button></div>' +
      '<div class="db-row"><button id="dbFixBtn">固定本篇</button>' +
      '<button id="dbJump">跳到本句</button><span id="dbMsg" class="db-dim"></span></div>' +
      '<div id="dbLine" class="db-line"></div>' +
      '<div class="db-sec">立绘（解包 story/sprite）</div>' +
      '<div class="db-dim">同场景 2-3 位对话者：这里只改当前高亮的那张，其余自动补上、变暗、自动排位；手动加第二张则整句按你摆的来。</div>' +
      '<div id="dbSprChars" class="db-row"></div>' +
      '<div id="dbSpr"></div><div class="db-row"><button id="dbSprAdd">+ 加一张</button>' +
      '<button id="dbSprClear" title="这一句显式清空立绘（空立绘）">清空立绘</button>' +
      '<button id="dbSprFix" title="把这一句所有立绘的 w/h 改回原始尺寸">修正尺寸</button></div>' +
      '<div class="db-sec">语音参考音频</div>' +
      '<div class="db-row"><select id="dbRefG"></select><select id="dbRefF"></select>' +
      '<button id="dbRefTest">试听</button><button id="dbSynth" title="用当前参考音频合成并固定到本句；之后不再走 TTS">合成并固定</button></div>' +
      '<audio id="dbAudio" controls preload="none"></audio>' +
      '<div class="db-sec">名字标注</div>' +
      '<div class="db-row"><label>名字<input id="dbName" class="db-in"></label>' +
      '<label>id<input id="dbCid" class="db-in db-in-s"></label></div>' +
      '<div class="db-row"><label><input type="checkbox" id="dbNarr"> 旁白（不显示名字）</label></div>';
    document.body.appendChild(d);
    /* 调试面板的点击不要冒泡到游戏画面（避免顺带翻页/闪一下） */
    d.addEventListener("click", function (e) { e.stopPropagation(); }, false);

    $("dbX").onclick = function () { toggle(false); };
    $("dbStory").onchange = function () { selectStory(this.value); };
    $("dbAuto").onchange = function () {
      S.auto = !!this.checked;
      try { localStorage.setItem(AUTO_KEY, S.auto ? "1" : "0"); } catch (e) {}
      setMsg(S.auto ? "自动记录已开" : "自动记录已关（记得点保存）");
    };
    $("dbPrev").onclick = function () { jumpTo(Math.max(0, S.line - 1)); };
    $("dbNext").onclick = function () { jumpTo(S.line + 1); };
    $("dbJump").onclick = function () { jumpTo(S.line); };
    $("dbPlay").onclick = function () {
      if (!S.cur) return;
      if (replayingThis()) { try { WA2.replay.seek(S.line); } catch (e) {} return; }
      window.__playStoryAt(S.cur, S.line);
    };
    $("dbSave").onclick = saveDirty;
    $("dbFixBtn").onclick = function () {
      if (!S.cur) return;
      var on = !(S.st && S.st.finalized);
      post("/api/storydbg/finalize", { story: S.cur, on: on }).then(function (d) {
        if (d && d.ok) {
          S.st = S.st || {}; S.st.finalized = !!d.finalized;
          renderAll(); toast(d.finalized ? "已固定（锁定）" : "已解锁", 1800);
        }
      });
    };
    $("dbSprAdd").onclick = function () {
      var arr = effSprites(S.line).slice();
      var pool = spritePool();
      var f = pool[0] || "";
      var dim = spriteSize(f, 0, 0);
      arr.push({ f: f, x: 0, l: 0, a: 256, w: dim.w, h: dim.h });
      markLine(S.line, { sprites: arr });
      renderSprites();
    };
    $("dbSprClear").onclick = function () {
      /* 引擎是「有 sprites 指令才改画面」：必须显式写空数组，下一句才会把上一张清掉；
         多人场景加 clearScene，否则旧语义会把整层收起、和「其余在场者自动补上」打架 */
      markLine(S.line, baseMulti(S.line) ? { sprites: [], clearScene: true } : { sprites: [] });
      renderSprites();
    };
    $("dbSprFix").onclick = function () {
      var arr = effSprites(S.line).slice().map(function (s) {
        var b = String(s.f || "").split("/").pop().toLowerCase();
        var d = (S.spriteDims || {})[b];
        if (!d || !d[0] || !d[1]) return s;
        return Object.assign({}, s, { w: d[0], h: d[1] });
      });
      markLine(S.line, { sprites: arr });
      renderSprites();
    };
    $("dbRefG").onchange = function () { fillRefFiles(); };
    $("dbRefF").onchange = function () {
      var g = $("dbRefG").value, f = $("dbRefF").value;
      /* 换了参考音频：让当前句立即用新参考重新合成、重新播放 */
      markLine(S.line, { ref: g && f ? (g + "/" + f) : "" }, { voice: true });
    };
    $("dbRefTest").onclick = function () {
      var g = $("dbRefG").value, f = $("dbRefF").value;
      if (!g || !f) return;
      /* 参考列表是按当前句说话人列的，试听也必须去这个角色的 voice/ 里找 */
      var q = "/api/storydbg/ref_audio?g=" + encodeURIComponent(g) +
              "&f=" + encodeURIComponent(f) +
              (S.char ? ("&char=" + encodeURIComponent(S.char)) : "");
      var a = $("dbAudio");
      a.src = q;
      try { a.play(); } catch (e) {}
    };
    $("dbSynth").onclick = synthCurrent;
    $("dbName").onchange = function () {
      markLine(S.line, { speaker: this.value });
      loadRefsForLine();
    };
    $("dbCid").onchange = function () { markLine(S.line, { cid: this.value }); };
    $("dbNarr").onchange = function () { markLine(S.line, { noName: !!this.checked }); };
  }

  /* ---------------- 数据加载 ---------------- */
  function loadList() {
    return get("/api/storydbg/list").then(function (d) {
      S.stories = (d && d.stories) || [];
      var sel = $("dbStory");
      sel.innerHTML = S.stories.map(function (s) {
        return '<option value="' + esc(s.story) + '">' + s.slot + ' · ' + esc(s.story) +
          '（' + s.lines + ' 句 / 已改 ' + s.edited + (s.finalized ? ' / 已固定' : '') + '）</option>';
      }).join("");
      var last = "";
      try { last = localStorage.getItem(LAST_KEY) || ""; } catch (e) {}
      var pick = S.stories.some(function (s) { return s.story === last; }) ? last
        : (S.stories.length ? S.stories[0].story : "");
      if (pick) { sel.value = pick; selectStory(pick); }
      setMsg("共 " + S.stories.length + " 篇（槽 100 起递减）");
    });
  }

  function selectStory(sid) {
    if (!sid) return;
    S.cur = sid; S.dirty = {};
    try { localStorage.setItem(LAST_KEY, sid); } catch (e) {}
    get("/api/storydbg/get?s=" + encodeURIComponent(sid)).then(function (st) {
      S.st = st || {};
      S.line = parseInt(st.line || 0, 10) || 0;
      var opt = S.stories.filter(function (s) { return s.story === sid; })[0] || {};
      $("dbSlot").textContent = "特殊存档：" + (st.slot !== undefined ? st.slot : (opt.slot || "?")) +
        (st.finalized ? " · 已固定" : "");
      if (st.ref_groups) { S.refs = st.ref_groups; S.char = st.char || ""; fillRefGroups(); }
      return loadStoryMsgs(sid);
    }).then(function () {
      if (!S.sprites.length) {
        return get("/api/storydbg/sprites").then(function (d) {
          S.sprites = (d && d.sprites) || [];
          S.spriteDims = (d && d.dims) || {};
        });
      }
      return null;
    }).then(function () { renderAll(); loadRefsForLine(); });
  }

  function loadStoryMsgs(sid) {
    if (S.msgsCache && S.msgsCache[sid]) { S.msgs = S.msgsCache[sid]; return Promise.resolve(); }
    return get("/api/story/load?id=" + encodeURIComponent(sid)).then(function (d) {
      S.msgs = (d && d.messages) || [];
      S.msgsCache = S.msgsCache || {}; S.msgsCache[sid] = S.msgs;
    }).catch(function () { S.msgs = []; });
  }

  function fillRefGroups() {
    var g = $("dbRefG");
    g.innerHTML = (S.refs || []).map(function (x) {
      return '<option value="' + esc(x.group) + '">' + esc(x.group) + '（' + x.files.length + '）</option>';
    }).join("");
    fillRefFiles();
  }
  /* 参考音频按「当前句说话人」列：匹配小春的句子就列小春的参考，
     不能再固定用设置里当前角色的 voice 目录。 */
  var _refCache = {};       // 角色名 -> groups
  var _refToken = 0;
  function speakerAt(i) {
    var r = rec(i);
    if (r.speaker !== undefined) return String(r.speaker || "").trim();
    var m = baseMsg(i) || {};
    return String(m.speaker || "").trim();
  }
  function applyRefs(charName, groups) {
    S.char = charName;
    S.refs = groups || [];
    fillRefGroups();
    renderRef();
  }
  function loadRefsForLine() {
    var spk = speakerAt(S.line);
    if (!spk) return;                       // 旁白/未标注：保持当前列表
    if (_refCache[spk]) { applyRefs(spk, _refCache[spk]); return; }
    var tok = ++_refToken;
    get("/api/storydbg/refs?char=" + encodeURIComponent(spk)).then(function (d) {
      if (tok !== _refToken) return;
      var groups = (d && d.groups) || [];
      _refCache[spk] = groups;
      applyRefs(spk, groups);
    }).catch(function () {});
  }
  function fillRefFiles() {
    var g = $("dbRefG") ? $("dbRefG").value : "";
    var grp = (S.refs || []).filter(function (x) { return x.group === g; })[0];
    var f = $("dbRefF");
    f.innerHTML = (grp ? grp.files : []).map(function (x) {
      return '<option value="' + esc(x.f) + '">' + esc(x.f) + (x.has_txt ? "" : "（无文本）") + '</option>';
    }).join("");
  }
  function syncRefSelectors(ref) {
    var parts = String(ref || "").split("/");
    if (parts.length === 2) {
      if ($("dbRefG") && parts[0]) $("dbRefG").value = parts[0];
      fillRefFiles();
      if ($("dbRefF") && parts[1]) $("dbRefF").value = parts[1];
    }
  }
  /* 用当前选中的参考音频，主动重新合成当前句，并把 WAV 固定进 story/<id>.json。
     以后回放/回想直接读这条固定文件，不再走 TTS，有没有语音模型都能播。 */
  function synthCurrent() {
    var m = baseMsg(S.line) || {}, r = rec(S.line);
    var txt = String(m.ja || m.orig || "").trim();
    if (!txt) { toast("当前句没有日文语音文本"); return; }
    var g = $("dbRefG") ? $("dbRefG").value : "";
    var f = $("dbRefF") ? $("dbRefF").value : "";
    var ref = (g && f) ? (g + "/" + f) : String(r.ref || "");
    if (!ref) { toast("先在左边选一段参考音频"); return; }
    var emo = String(m.emo || "calm").trim() || "calm";
    var who = String((r.cid !== undefined ? r.cid : m.cid) || r.speaker || m.speaker || "").trim();
    var q = "text=" + encodeURIComponent(txt) + "&lang=ja&emotion=" + encodeURIComponent(emo) +
            "&ref=" + encodeURIComponent(ref) + "&_=" + Date.now();
    if (who) q += "&char=" + encodeURIComponent(who);
    try { if (WA2.voice && WA2.voice.stopSpeak) WA2.voice.stopSpeak(); } catch (e) {}
    setMsg("正在用当前参考合成并固定…");
    fetch("/api/tts?" + q)
      .then(function (res) {
        if (!res.ok) throw new Error("tts " + res.status);
        return res.blob();
      })
      .then(function (blob) {
        var su = "/api/storydbg/voice?s=" + encodeURIComponent(S.cur) +
                 "&line=" + encodeURIComponent(S.line);
        return fetch(su, {
          method: "POST",
          headers: { "Content-Type": "audio/wav" },
          body: blob
        }).then(function (res) { return res.json(); });
      })
      .then(function (d) {
        if (!d || !d.ok) throw new Error((d && d.error) || "保存失败");
        try { if (S.msgs && S.msgs[S.line]) S.msgs[S.line].audio = d.audio; } catch (e) {}
        try { if (window.__storyLines && window.__storyLines[S.line]) window.__storyLines[S.line].audio = d.audio; } catch (e) {}
        try { if (WA2.replay && WA2.replay.setLineAudio) WA2.replay.setLineAudio(S.line, d.audio); } catch (e) {}
        try { renderLine(); } catch (e) {}
        setMsg("已固定到本句 " + nowStr());
        toast("语音已固定到本句", 2000);
        try {
          if (WA2.voice && WA2.voice.playFixed) {
            WA2.voice.playFixed("/game/" + d.audio);
          } else {
            var a = new Audio("/game/" + d.audio);
            a.play().catch(function () {});
          }
        } catch (e) {}
      })
      .catch(function (e) {
        setMsg("合成/固定失败：" + (e && e.message ? e.message : e));
        toast("合成或固定失败", 2400);
      });
  }

  /* ---------------- 立绘角色筛选 ---------------- */
  var SPR_CN = {
    kaz: "和纱", set: "雪菜", har: "春希", tak: "武也", ioo: "依绪", tom: "朋",
    you: "曜子", koh: "小春", izu: "千晶", mar: "麻理", miy: "美代子",
    mam: "雪菜母亲", oto: "孝宏", mat: "松冈", ham: "滨田", suz: "铃木",
    kiz: "木崎", aco: "可南子", hon: "早坂", mih: "美穗子", say: "菜都美"
  };
  function sprPrefix(f) {
    var b = String(f || "").split("/").pop().toLowerCase();
    var m = b.match(/^([a-z]{3})\d{6}/);
    return m ? m[1] : "";
  }
  function sprCharName(pre) { return SPR_CN[pre] || ("未识别_" + pre); }
  function spritePool() {
    if (!S.sprChar) return S.sprites;
    var a = S.sprites.filter(function (f) { return sprPrefix(f) === S.sprChar; });
    return a.length ? a : S.sprites;
  }
  /* 预览 webp 是缩过的，摆位必须用原始 1280x720 坐标；没有尺寸表时才退回图片自然尺寸 */
  function spriteSize(f, nw, nh) {
    var b = String(f || "").split("/").pop().toLowerCase();
    var d = S.spriteDims && S.spriteDims[b];
    if (d && d[0] && d[1]) return { w: d[0], h: d[1] };
    if (nw && nh) return { w: nw, h: nh };
    return { w: 960, h: 720 };
  }
  function renderSpriteChars() {
    var box = $("dbSprChars");
    if (!box) return;
    var cnt = {};
    (S.sprites || []).forEach(function (f) {
      var p = sprPrefix(f);
      if (p) cnt[p] = (cnt[p] || 0) + 1;
    });
    var order = Object.keys(cnt).sort(function (a, b) {
      var na = SPR_CN[a] ? 0 : 1, nb = SPR_CN[b] ? 0 : 1;
      return (na - nb) || (cnt[b] - cnt[a]) || (a < b ? -1 : 1);
    });
    var h = '<button data-spc=""' + (S.sprChar ? "" : ' class="on"') + '>全部（' + (S.sprites || []).length + '）</button>';
    order.forEach(function (p) {
      h += '<button data-spc="' + esc(p) + '"' + (S.sprChar === p ? ' class="on"' : '') + '>' +
           esc(sprCharName(p)) + '（' + cnt[p] + '）</button>';
    });
    box.innerHTML = h;
    [].forEach.call(box.querySelectorAll("button"), function (b) {
      b.onclick = function () {
        S.sprChar = b.getAttribute("data-spc") || "";
        renderSpriteChars();
        renderSprites();
      };
    });
  }

  /* ---------------- 渲染 ---------------- */
  function renderAll() {
    renderLine(); renderSprites(); renderRef(); renderName(); renderFix();
  }
  function renderLine() {
    var i = S.line, m = baseMsg(i), r = rec(i);
    var speaker = r.speaker !== undefined ? r.speaker : (m.speaker || "");
    var narr = (r.noName !== undefined ? !!r.noName : !!m.noName);
    var head = "第 " + (i + 1) + " / " + S.msgs.length + " 句" +
      (speaker ? "　·　" + speaker : "") + (narr ? "　·　旁白" : "") +
      (m.audio ? "　·　语音已固定" : "");
    var ja = m.ja ? String(m.ja) : "";
    var zh = String(m.zh || m.content || "");
    $("dbLine").innerHTML = "<div class='db-dim'>" + esc(head) + "</div>" +
      (ja ? "<div class='db-ja'>" + esc(ja) + "</div>" : "") +
      "<div>" + esc(zh.slice(0, 120)) + "</div>";
  }
  function renderSprites() {
    renderSpriteChars();
    var box = $("dbSpr");
    var arr = effSprites(S.line);
    box.innerHTML = "";
    arr.forEach(function (s, idx) {
      var row = document.createElement("div");
      row.className = "db-spr";
      var base = String(s.f || "").split("/").pop();
      var sel = document.createElement("select");
      var pool = spritePool();
      if (s.f && pool.indexOf(s.f) < 0) pool = [s.f].concat(pool);
      sel.innerHTML = pool.map(function (f) {
        var n = f.split("/").pop();
        return '<option value="' + esc(f) + '"' + (f === s.f ? " selected" : "") + '>' + esc(n) + '</option>';
      }).join("");
      sel.onchange = function () {
        var f = sel.value;
        var img = new Image();
        img.onload = function () {
          var cur = effSprites(S.line).slice();
          var o = Object.assign({}, cur[idx]);
          var dim = spriteSize(f, img.naturalWidth, img.naturalHeight);
          o.f = f; o.w = dim.w; o.h = dim.h;
          o.a = o.a === undefined ? 255 : o.a; o.x = o.x || 0; o.l = o.l || 0;
          cur[idx] = o;
          markLine(S.line, { sprites: cur });
        };
        img.onerror = function () {
          var cur = effSprites(S.line).slice(); var o = Object.assign({}, cur[idx]);
          var dim = spriteSize(f, 0, 0); o.f = f; o.w = dim.w; o.h = dim.h;
          cur[idx] = o; markLine(S.line, { sprites: cur });
        };
        img.src = "/game/" + f;
      };
      var xin = document.createElement("input");
      xin.type = "number"; xin.value = s.x || 0; xin.step = 10; xin.className = "db-in db-in-s";
      xin.title = "水平偏移 x（引擎坐标）";
      xin.onchange = function () {
        var cur = effSprites(S.line).slice();
        var o = Object.assign({}, cur[idx]); o.x = parseInt(xin.value, 10) || 0;
        cur[idx] = o; markLine(S.line, { sprites: cur });
      };
      var del = document.createElement("button");
      del.textContent = "删"; del.title = "删掉这一张";
      del.onclick = function () {
        var cur = effSprites(S.line).slice(); cur.splice(idx, 1);
        markLine(S.line, { sprites: cur }); renderSprites();
      };
      var thumb = document.createElement("img");
      thumb.className = "db-thumb"; thumb.src = "/game/" + (s.f || ""); thumb.alt = base;
      row.appendChild(thumb); row.appendChild(sel); row.appendChild(xin); row.appendChild(del);
      box.appendChild(row);
    });
    if (!arr.length) box.innerHTML = "<span class='db-dim'>这一句没有立绘</span>";
  }
  function renderRef() {
    syncRefSelectors(rec(S.line).ref || "");
  }
  function renderName() {
    var i = S.line, m = baseMsg(i), r = rec(i);
    $("dbName").value = r.speaker !== undefined ? r.speaker : (m.speaker || "");
    $("dbCid").value = r.cid !== undefined ? r.cid : (m.cid || "");
    $("dbNarr").checked = (r.noName !== undefined ? !!r.noName : !!m.noName);
  }
  function renderFix() {
    var fin = !!(S.st && S.st.finalized);
    $("dbFixBtn").textContent = fin ? "解锁（改回可编辑）" : "固定本篇";
    $("dbFix").textContent = fin ? "已固定（不可改）" : "";
  }

  /* ---------------- 跳句 / 轮询 ---------------- */
  function jumpTo(i) {
    if (!S.cur) return;
    if (i < 0 || i >= (S.msgs.length || 1e9)) return;
    S.line = i;
    saveProgress(i);
    renderAll();
    loadRefsForLine();
    /* 已经在放这篇：原地 seek（BGM 继续、画面不重进）；还没进这篇才走 __playStoryAt 进回放 */
    if (replayingThis()) {
      try { WA2.replay.seek(i); } catch (e) {}
    } else {
      try { window.__playStoryAt(S.cur, i); } catch (e) {}
    }
  }
  function poll() {
    if (!S.open) return;
    try {
      if (WA2.replay && WA2.replay.isActive && WA2.replay.isActive() &&
          document.body.classList.contains("storyOn")) {
        var meta = window.__storyMeta || {};
        if (String(meta.story_id || "") === String(S.cur)) {
          var idx = WA2.replay.index ? WA2.replay.index() : -1;
          if (idx >= 0 && idx !== S.line) {
            S.line = idx;
            saveProgress(idx);
            renderAll();
            loadRefsForLine();
          }
        }
      }
    } catch (e) {}
  }

  /* ---------------- 开关 ---------------- */
  function toggle(show) {
    ensure();
    S.open = (show === undefined) ? !S.open : !!show;
    $("storyDbgPanel").style.display = S.open ? "" : "none";
    if (!S.open) return;
    if (!S.stories.length) loadList();
    if (!S.pollTimer) S.pollTimer = setInterval(poll, 1500);
  }
  window.__openStoryDbg = function () { toggle(); };

  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey && e.shiftKey && (e.key === "E" || e.key === "e")) {
      e.preventDefault(); toggle();
    }
  });

  try { S.auto = (localStorage.getItem(AUTO_KEY) || "1") !== "0"; } catch (e) {}
  ensure();
  $("dbAuto").checked = S.auto;

  WA2.storyDbg = { toggle: toggle, state: function () { return S; } };
  /* __export_all__ */
  ["WA2", "S", "WA2.storyDbg"].forEach(function (n) {
    try { var v = eval(n); if (v !== undefined) { window.__storyDbgOK = true; } } catch (e) {}
  });
})();
