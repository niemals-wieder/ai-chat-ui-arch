/* chat.js —— 从 game.js 搬出的功能块（逻辑未改）
 * 挂载：WA2.chat；同时同步到 window 以兼容旧调用。
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = (WA2.util && WA2.util.$) || function (id) { return document.getElementById(id); };

  /* 剧情里新增小物件时，先单独弹一个「获得道具」的动效，再换立绘 */
  function showItemGet(spec) {
    try {
      var name = String(spec || "").split(/[:：]/).pop() || String(spec || "");
      var el = document.getElementById("itemGetLayer");
      if (!el) {
        el = document.createElement("div");
        el.id = "itemGetLayer";
        document.body.appendChild(el);
      }
      el.textContent = "获得　" + name;
      el.style.cssText = "position:fixed;left:50%;top:36%;transform:translate(-50%,-50%);" +
        "padding:12px 26px;border-radius:14px;background:rgba(6,26,36,.78);" +
        "border:1px solid rgba(120,230,255,.85);color:#dff8ff;font-size:20px;" +
        "letter-spacing:2px;box-shadow:0 0 26px rgba(80,220,255,.6);opacity:0;" +
        "z-index:9999;pointer-events:none;white-space:nowrap";
      if (el.animate) {
        el.animate([
          { opacity: 0, transform: "translate(-50%,-50%) scale(.7)" },
          { opacity: 1, transform: "translate(-50%,-50%) scale(1.06)", offset: .28 },
          { opacity: 1, transform: "translate(-50%,-50%) scale(1)", offset: .72 },
          { opacity: 0, transform: "translate(-50%,-46%) scale(1.02)" }
        ], { duration: 1400, easing: "ease-out" });
      } else {
        el.style.opacity = "1";
        setTimeout(function () { el.style.opacity = "0"; }, 1200);
      }
    } catch (e) {}
  }

  /* 渲染一条后端回复：更新历史/立绘/BGM/语音，返回「语音播完」的 Promise。
     自动续说也走这里（先 generateContinue 预生成，再 renderQueued 显示）。
     opt（可选，只有剧情重演用）：
       replay: true  —— 不写 history、不自动存档、不推进 turnCount（回放已发生过的句子）
       mute:   true  —— 不出语音（快进）
       instant:true  —— 文字立刻出完、不等阅读时间（快进） */
  async function applyServerReply(d, opt) {
    const _rpl = !!(opt && opt.replay);
    const _mute = !!(_rpl && opt.mute);
    const _instant = !!(_rpl && opt.instant);
    if (d && d.usage) { try { (WA2.cost && WA2.cost.render ? WA2.cost.render : window.renderCost)(d.usage); } catch (e) {} }
    if (d && d.error) { $("msgText").textContent = "[错误] " + d.error; return false; }

      if (d && d.usage) { try { (WA2.cost && WA2.cost.render ? WA2.cost.render : window.renderCost)(d.usage); } catch (e) {} }
      if (d.error) { $("msgText").textContent = "[错误] " + d.error; return; }
      /* #24：静默降级会让人以为云端模型突然变笨了，所以降级要说一声；
         预算提醒也搭这趟车（后端只在到 80% / 超额时才给这句话） */
      try {
        if (d.degraded && window.__toast) {
          window.__toast("云端不可用（" + (d.degrade_reason || "错误") + "），这一轮用的是本地模型", 3200);
        }
        if (d.budget_warn && window.__toast) window.__toast(d.budget_warn, 4000);
      } catch (e) {}
      const reply = (d.reply || "").trim();
        const replyZh = (d.reply_zh || "").trim();
        const actZh = (d.action_zh || "").trim();
    /* 环境设置 → 配音语言：选「中文」时用中文字幕合成（日语原文只用于日文模式）。
       以前这里永远把日语原文交给 TTS，菜单切中文不生效（用户 2026-12-05 报）。 */
    var _voiceText = reply;
    try {
      if (WA2.voice && WA2.voice.currentVoiceLang && WA2.voice.currentVoiceLang() === "zh" && replyZh) {
        _voiceText = replyZh;
      }
    } catch (e) {}
    window.__lastEmo = (d.emotion || "").trim();   // 服务端给的情绪标签
    /* 逐句匹配指定的参考音频（剧本回放行带；普通聊天是空） */
    try { window.__voiceRef = String(d.ref || "").trim(); } catch (e) {}
    /* 已经固定好的语音文件：有就直接播文件，不走 TTS */
    var _fixedAudio = String(d.audio || "").trim();
    window.__nextScene = (d.bg || "").trim();      // 服务端已按文件名标签匹配好；没匹配上就是空
    window.__nextOutfit = (d.outfit || "").trim(); // 只有明确换衣服才有值
    /* 已装备物件清单（后端维护，每轮带回来）：换套装时要一起带过去，
       否则装备换套衣服就丢了。空数组也是有意义的状态（装备都摘掉了）。 */
    if (d && d.items) { try { WA2.state.items = (d.items || []).slice(); } catch (e) {} }
    /* 装备状态是持久的：后端每轮带回来，戴上了就一直是戴着 */
    if (d && d.collar !== undefined && d.collar !== null) {
      try { WA2.state.collar = !!d.collar; } catch (e) {}
    }
    var _isNarr = (d.line_type === "narr");
    var _speaker = (d.speaker || "").trim();
    /* 角色 id：立绘和音色都按它找（speaker 只负责显示名字）。
       老存档 / 单角色路径没有这个字段，下面一律回落到名字。 */
    var _cid = (d.cid || "").trim();
    /* 模型常把旁白整句写成「（…）」：这种也按旁白处理 */
    if (!_isNarr && /^[（(【]/.test((d.reply_zh || d.reply || "").trim())) {
      _isNarr = true;
    }
    if (_isNarr) {
      _speaker = "";
      _cid = "";
    } else if (!_speaker && !(d && d.noName)) {
      /* 聊天路径没有 speaker 字段：默认就是当前角色，名字牌要照常画回来。
         noName（导入剧本里没写说话人的台词）不要乱挂当前角色的名字 */
      try { if (typeof CHAR_NAME !== "undefined" && CHAR_NAME) _speaker = String(CHAR_NAME); } catch (e) {}
    }
    window.__lastThinking = (d.thinking || "").trim();
    window.__lastAction = (d.action_zh || d.action || "").trim();
    /* 旁白（不是角色说的话）：不进左上角动作区 */
    if (_isNarr) { window.__lastThinking = ""; window.__lastAction = ""; }
    renderThinking();
      /* 重演只显示、不写历史（历史是「已经发生过的」，回看不能改它） */
      var _he = null;
      if (!_rpl) {
        history.push({ role: "assistant", content: reply });
        window.__history = history;
        _he = history[history.length - 1];
      }
      // 对话框显示中文（有译文用译文），历史记录也显示中文
      /* 和原版一致：角色台词 = 「…」（名字在名字牌上）；旁白 = 没有名字、也没有「」 */
      var _lineText = (replyZh || reply).trim();
      let shown;
      if (_isNarr) {
        shown = _lineText
          .replace(/^[（(【\[「]+/, "")
          .replace(/[）)】\]」]+$/, "")
          .trim();
      } else {
        shown = "「" + _lineText.replace(/^[「『]+|[」』]+$/g, "") + "」";
      }
      /* 这句里到底有没有"台词"：单角色路径会把她说的话包成「…」，
         纯旁白/动作描写没有引号。用来区分"该配音"和"不该配音"。 */
      var _hasSpeech = /[「『]/.test(_lineText || "");
      window.__speakJa = replyZh ? reply.replace(/^「|」$/g, "") : "";
      if (d && d.ja) window.__speakJa = String(d.ja);   /* 角色自己写的日语原文优先 */
      /* 旁白 / 纯动作描写不配音：以前也会走 TTS，把"（她在路灯下停了一瞬…）"
         这种长句翻成日语念出来，听上去就是一长串怪声（日志里出现过 900KB 的音频） */
      if (_isNarr && !_hasSpeech) window.__speakJa = "";
      /* 存这一句「真正的日语原文」：队列路径的 reply 是**中文字幕**，
         以前把它当日语原文存进历史，回想重播时拿中文去喂日语模型 —— 这就是
         「实时正常、回想里胡言乱语」的原因。旁白 / 玩家没有日语，存空。 */
      var _jaForHist = _isNarr ? "" : String(window.__speakJa || "").trim();
      /* 中日显示切换（环境设置 → 文本语言）：日文模式优先显示日语原文；
         没有原文（旁白 / 老存档 / 玩家发言）继续显示中文。记住这句，
         切换时 redrawCurrent() 直接重画，不用重发请求。 */
      try {
        if (WA2.lang && WA2.lang.isJa() && _jaForHist) {
          var _jaShow = String(_jaForHist).replace(/^[「『]+|[」』]+$/g, "").trim();
          if (_jaShow) shown = "「" + _jaShow + "」";
        }
      } catch (e) {}
      try { window.__lastShown = { zh: _lineText, ja: _jaForHist, narr: _isNarr, prefix: "" }; } catch (e) {}
      /* 中日对照：content 保留语言模型原句（含 action/emotion 未过滤），zh 存翻译模型原样输出 */
      if (_he) {
        _he.zh = replyZh;
        _he.emo = window.__lastEmo || "";   /* 重播要按当时的情绪算缓存 key */
        if (_jaForHist) _he.ja = _jaForHist;
        /* 说话人：队列条目带的是真实说话人；单角色路径用当前角色名。
           写进历史，读档/回想才不会把别人的台词标成当前角色。 */
        if (_isNarr) {
          _he.narr = true;     /* 旁白：回想里不写名字、不加「」 */
        } else {
          var _spkName = _speaker || _ownName || (typeof CHAR_NAME !== "undefined" ? String(CHAR_NAME) : "");
          if (_spkName) _he.speaker = _spkName;
          if (_cid) _he.cid = _cid;   /* 换角色 / 改名后重播还找得对人 */
        }
        addHistory("assistant", shown, reply, window.__lastEmo || "", _speaker, _isNarr, _cid,
                   _jaForHist, history.length - 1);
        // 先合成语音；语音没准备好就先不出文字，等语音出来一起出
        try { if (WA2.backlog && WA2.backlog.setVoiceOnLast) WA2.backlog.setVoiceOnLast(window.__lastVoiceReq); } catch (e) {}
      }
      const mood = (window.__lastEmo || detectMood(shown));
      /* 文字、立绘、背景在**语音开始播放**那一刻一起出（不能等播完） */
      let _rendered = false;
      const renderNow = function () {
        if (_rendered) return;
        _rendered = true;
        /* 导入剧本的逐句演出（背景/立绘/CG/BGM）和文字、语音同一刻应用：
           以前在 replay.step() 里先换立绘、文字却要等语音合成完才出，看起来就是
           「立绘先跳、文本后到」，不同步（用户 2026-12-03 报）。
           已经按 ESC 退出剧本（storyOn 被移除）后，迟到的这一帧不要再画到标题画面上。 */
        try {
          if (d && d.fx && WA2.storyfx && WA2.storyfx.apply &&
              document.body.classList.contains("storyOn")) WA2.storyfx.apply(d.fx);
        } catch (e) {}
        try {
          const _want = window.__lockOutfit ? "" : (window.__nextOutfit || "");
          /* 被「锁定场景/锁定服装」挡住时要说一声 —— 否则表现就是「场景和立绘不自动切换」，
             但界面上完全看不出原因（那两个开关在右键菜单里） */
          if (window.__nextScene && window.__lockScene && !window.__lockSceneWarned) {
            window.__lockSceneWarned = 1;
            try { (window.__toast || function () {})("场景已锁定，不会自动切换（右键菜单可解锁）", 3000); } catch (e) {}
          }
          if (window.__nextOutfit && window.__lockOutfit && !window.__lockOutfitWarned) {
            window.__lockOutfitWarned = 1;
            try { (window.__toast || function () {})("服装已锁定，不会自动切换（右键菜单可解锁）", 3000); } catch (e) {}
          }
          if (window.__nextScene && !window.__lockScene) {
            setBg(window.__nextScene);
            /* 换场景给个短提示：没看到这条就说明后端这轮没给场景标签 */
            try {
              if (window.__lastSceneToasted !== window.__nextScene) {
                window.__lastSceneToasted = window.__nextScene;
                (window.__toast || function () {})("场景：" + window.__nextScene, 1600);
              }
            } catch (e) {}
            try { console.info("[scene]", window.__nextScene); } catch (e) {}
          }
          window.__nextScene = "";
          window.__nextOutfit = "";
          /* 新衣服是本地 AI 刚生成的：索引里还没有，先重拉索引再按新衣服重画 */
          var _reloadedOutfit = false;
          if (d && d.outfit_new && WA2.sprite && WA2.sprite.reloadWithOutfit) {
            try {
              _reloadedOutfit = true;
              WA2.sprite.reloadWithOutfit((WA2.session && WA2.session.currentBg ? WA2.session.currentBg() : "") || "classroom", mood, _want);
            } catch (e) { _reloadedOutfit = false; }
          }
          /* 剧情里新增小物件：先弹「获得道具」动效，延迟一会儿再换立绘（像获得道具再显示新形象） */
          var _itemDelay = false;
          if (d && d.item) {
            _itemDelay = true;
            try { showItemGet(d.item); } catch (e) {}
          }
          /* 多角色：立绘跟着说话人走（没有立绘的角色保持原样）。
             换角色要等服装表拉到再画，否则画的时候用的还是上一位的表。 */
          var _spriteFor = function (cb) {
            if (_reloadedOutfit) { if (cb) cb(); return; }
            try {
              if (WA2.sprite && WA2.sprite.useCharacter) {
                var _ownNow = (typeof CHAR_NAME !== "undefined" && CHAR_NAME) ? String(CHAR_NAME) : "";
                var _ownId = (window.__activeCharId || "");
                /* 优先按 id 找立绘；没有 id（玩家 / 龙套 / 老数据）才退回名字 */
                var _who = _cid || _speaker;
                if (_cid && _ownId && _cid === _ownId) _who = "";
                else if (!_cid && _speaker && _speaker === _ownNow) _who = "";
                WA2.sprite.useCharacter(_who, cb || function () {});
                return;
              }
            } catch (e) {}
            if (cb) cb();
          };
          var _drawSprite = function () {
            setSpriteByScene((WA2.session && WA2.session.currentBg ? WA2.session.currentBg() : "") || "classroom", mood, true, _want);
          };
          if (_itemDelay) {
            /* 道具动效 1.4s 后再换立绘 */
            setTimeout(function () { try { _spriteFor(_drawSprite); } catch (e) {} }, 1400);
          } else {
            _spriteFor(_drawSprite);
          }
          try {
            var _plate = document.getElementById("namePlate");
            if (_plate) {
              if (_speaker && typeof gdiRenderName === "function") {
                _plate.style.visibility = "";
                gdiRenderName(_speaker, _plate);
              } else if (_isNarr || (d && d.noName)) {
                _plate.textContent = "";
                _plate.style.visibility = "hidden";
              }
            }
          } catch (e) {}
          showReply(shown);
          /* 快进：文字立刻整句出完（还要翻完这一句的所有页） */
          if (_instant) {
            try {
              stopReveal();
              while (WA2.text && WA2.text.nextPage && WA2.text.nextPage()) stopReveal();
            } catch (e) {}
          }
          /* 这一句的画面状态跟着存档走（重演时按它换景/换装/换 BGM）：
             bg = 实际落到背景层的那张，outfit = 这套立绘，bgm = 当前曲目。
             重演自己不再记录。旧存档没有这几项，重演时沿用上一句的状态。 */
          if (_he && !_rpl) {
            try {
              _he.bg = (document.body.dataset.bg || "");
              _he.outfit = (WA2.state && WA2.state.outfit) || "";
              _he.bgm = (WA2.audio && WA2.audio.current) || "";
              /* 这一句的动作描写（模型 <action> 标签的中文那侧）：重演时左上角动作条要还原 */
              _he.act = (window.__lastAction || "");
            } catch (e) {}
          }
        } catch (e) {}
      };
      /* 自动续写里，旁白和「你的台词」是没有语音的：
         立刻显示，然后按字数留阅读时间，时间到了才算这一条结束（自动模式据此推进）。 */
      const _lineType = (d.line_type || "her");
      const _readMs = Math.min(30000, Math.max(2000, (shown || "").length * 500));
      var _ownName = "";
      try { if (typeof CHAR_NAME !== "undefined" && CHAR_NAME) _ownName = String(CHAR_NAME); } catch (e) {}
      var _ownId = String(window.__activeCharId || "");
      /* 找音色也是 id 优先：名字只用来显示 */
      var _who = _cid || _speaker;
      /* 旁白 / 动作描写一律不配音：它们没有"台词"，念出来就是长串怪声。
         以前只按 line_type 判断，而单角色路径的 line_type 恒为 her，
         于是「（她在路灯下停了一瞬…）」这种也被合成成日语念出来。
         判据：带引号的 = 台词（要念）；不带引号的旁白 = 不念。
         动作+台词混在一句里（"（她别过脸）「…」"）仍然要念。
         `_cid` 显式给了角色 id（导入剧本的 和纱/雪菜 台词）就按它有音色念：
         导入剧本回放时 __voiceMap 是空的（那是多人阵容的表），以前只认当前角色，
         于是雪菜的台词在回放里一直不出声（用户 2026-12-03 报「翻页没语音、回想里有」）。
         真的没音色时下面的 __voiceMap[_who] === false 会挡住。 */
      var _canVoice = (_lineType === "her") && (_hasSpeech || !_isNarr) &&
                      (!_who || _who === _ownName || (_cid && _ownId && _cid === _ownId) || !!_cid);
      /* 队列里别的角色说话：他/她有自己的音色也照样念 */
      try {
        if (!_canVoice && _who && window.__voiceMap && window.__voiceMap[_who] === true) {
          _canVoice = true;
        }
      } catch (e) {}
      /* 玩家永远不出语音；说话人没有音色也不出 */
      try {
        if (window.__playerName && _speaker === window.__playerName) _canVoice = false;
        if (_who && window.__voiceMap && window.__voiceMap[_who] === false) _canVoice = false;
      } catch (e) {}
      const voiceDone = (_rpl && _mute)
        ? Promise.resolve().then(function () {
            renderNow();      /* 快进：不出声，文字立刻出（renderNow 里已整句出完） */
          })
        : (_fixedAudio && WA2.voice && WA2.voice.playFixed)
        ? WA2.voice.playFixed((/^[\/]/.test(_fixedAudio) ? _fixedAudio : "/game/" + _fixedAudio), renderNow)
            .then(function () { renderNow(); })
        : _canVoice
        ? (_rpl && WA2.voice && WA2.voice.speakReplyChunks
            ? WA2.voice.speakReplyChunks(_voiceText, renderNow, _who)   /* 回放长句：按句读分段念，段间留停顿 */
            : speakReply(_voiceText, renderNow, _who)).then(function () {
            renderNow();      /* 没有语音 / 播失败时兜底：文字照样要出 */
          })
        : Promise.resolve().then(function () {
            renderNow();      /* 旁白 / 你的台词：先显示 */
            if (_instant) return;   /* 快进：不等阅读时间 */
            /* 导入剧本回放：以前固定只停 0.5 秒（想治「自动播放像卡死」），
               结果几十句长旁白会 0.5 秒一句地闪过去 —— 用户看到的就是
               「突然跳过一大段」（2026-12-04 报）。现在按字数给阅读时间，
               长句多停、短句少停，但仍有上限。 */
            if (_rpl) {
              var _rpMs = Math.min(5000, Math.max(700, (shown || "").length * 55));
              return new Promise(function (res) { setTimeout(res, _rpMs); });
            }
            return new Promise(function (res) { setTimeout(res, _readMs); });  /* 再留阅读时间 */
          });
      // 立绘表情随情绪变，服装与场景只在模型明确标记时切换
      // BGM 按累积氛围切换，不随单句变。
      // 注意要喂**中文**那侧：detectMood 的规则全是中文词，喂日语原文永远判成 calm。
      // 同时把模型给的 <emotion> 一起传进去 —— BGM 优先信它
      // （毒舌是她日常嘴硬、算 calm；只有「沉重」才切冰之刃）。
      if (!_rpl) {
        accumulateMood(replyZh || shown, window.__lastEmo || "");
        sessionSave();          // 自动存档
        turnCount++;
      } else if (d && d.bgm) {
        /* 重演：用存档里这一句当时的曲目（旧存档没有就沿用当前曲目） */
        try { setBgm(d.bgm, 600); } catch (e) {}
      }

      /* 等这句语音真的播完，再告诉自动模式 —— 否则会抢下一句 */
      try { await voiceDone; } catch (e) {}
      /* 这句「实际用的语音参数 + 服务端缓存 key」落到 history：
         重开程序后回想重放直接 /api/tts?key= 一次命中，不用再等重新合成。
         key 是响应头回来的，所以这里再存一次盘（防抖 1.5s）。 */
      try {
        if (_he && window.__lastVoiceReq) {
          _he.voice = {
            t: window.__lastVoiceReq.t || "",
            l: window.__lastVoiceReq.l || "",
            e: window.__lastVoiceReq.e || "",
            c: window.__lastVoiceReq.c || "",
            ref: window.__lastVoiceReq.ref || "",
            key: window.__lastVoiceReq.key || ""
          };
          if (WA2.backlog && WA2.backlog.setVoiceOnLast) WA2.backlog.setVoiceOnLast(window.__lastVoiceReq);
          if (!_rpl) {
            clearTimeout(window.__voiceSaveTimer);
            window.__voiceSaveTimer = setTimeout(function () {
              try { sessionSave(); } catch (e) {}
            }, 1500);
          }
        }
      } catch (e) {}
      if (!_rpl) try { if (WA2.auto && WA2.auto.lineDone) WA2.auto.lineDone(); } catch (e) {}
    return true;
  }

  async function send() {
    if (window.__charSwitching) return;      // 切角色过渡中：先别发，等新角色就位
    /* 剧情重演中：输入栏本来就被藏起来了，这里再兜一层，防止快捷键/脚本发消息 */
    try { if (WA2.replay && WA2.replay.isActive && WA2.replay.isActive()) return; } catch (e) {}
    /* 新消息先打断重播：回想里正在播的那句要停，状态机也清掉 */
    if (WA2.perf) {
      WA2.perf.interrupt("REPLAYING");
      try { if (WA2.voice && WA2.voice.stopSpeak) WA2.voice.stopSpeak(); } catch (e) {}
      WA2.perf.begin("DIALOGUE_STREAMING");
    }
    const inp = $("input");
    const text = inp.value.trim();
    if (typing || !text) return;
    inp.value = "";
    if (WA2.auto && WA2.auto.isOn && WA2.auto.isOn()) WA2.auto.stop();   /* 玩家自己发话就退出自动 */
    history.push({ role: "user", content: text });
    window.__history = history;      // 用户消息也要同步到全局，否则存档规则读到的是旧长度
    addHistory("user", text, "", "", "", false, "", "", history.length - 1);
    // 等待提示也用字模渲染，避免冒出系统字体
    if (window.gdiRenderMsg) {
      stopReveal();
      gdiRenderMsg("「……」", $("msgText"), 56, 1200, 1);
      $("msgText").classList.add("gdi");
    } else {
      $("msgText").textContent = "「……」";
    }
    hidePageCursor();

    /* 多角色开着：这句话交给导演当「剧情走向」，由队列依次演出各角色的台词。
       缓存值可能是 5 秒前的（刚打开多角色就打字），所以先快速确认一次。 */
    var _dirOn = !!(window.WA2 && WA2.play && WA2.play.isDirectorOn && WA2.play.isDirectorOn());
    if (!_dirOn) {
      try {
        var _st = await fetch("/api/direct/status", { cache: "no-store" }).then(function (r) { return r.json(); });
        var _d = (_st && _st.director) || {};
        var _others = ((_d.cast || {}).members || []).filter(function (m) { return m.role !== "player"; });
        _dirOn = !!_d.enabled && _others.length > 0;
      } catch (e) {}
    }
    if (_dirOn) {
      try {
        /* 清队列（丢掉上一轮没播完的预生成），但**不清场景原话**：
           以前这里连带把「刚才发生的事」清了，于是每一轮导演和角色都从零开始
           —— 表现就是「每轮对话接不上」。 */
        await fetch("/api/play/clear", { method: "POST" });
        /* 和单角色 /api/chat 一样：把整段 history 带上去。
           导演和角色因此看到的就是「从存档读到现在的全部」，
           不用再单独记玩家这句话、也不用读档后另做铺回。
           对话框里打的是玩家的台词；剧情走向在标题栏「多角色」菜单里单独填。 */
        var _g = await fetch("/api/direct/gen", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ n: 3, messages: (history || []).slice(-200) })
        });
        var _gd = await _g.json().catch(function () { return null; });
        if (_gd && _gd.error && window.__toast) window.__toast("导演没能接话：" + _gd.error, 3200);
      } catch (e) {}
      if (WA2.perf) WA2.perf.end("DIALOGUE_STREAMING");
      return;                       /* 余下的交给 wt-play 的队列 */
    }

    try {
      const r = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify((function () {
      let act = {};
      try { act = JSON.parse(localStorage.getItem("app_active_model") || "{}"); } catch (e) {}
      // 不写死模型: 只有用户在设置里明确选过才传, 否则由后端用 DEFAULT_MODEL
        // 注意：整段历史都发给后端 —— 裁剪/记忆书由后端按 token 预算决定（前端不砍）
        const body = { messages: history.map(function (m) { return { role: m.role, content: m.content }; }) };

        if (act.model) body.model = act.model;
      if (act.url) body.base_url = act.url;
      // 让后端做一次剧本检索：和这句话相关的「原作里发生过的事」会单独拼进 system
      body.memory = true;
      /* 上一句的情绪：后端拿它写「情绪连续」提示、并给情绪迟滞播种
         （读档 / 重启后第一句不用从 calm 从零开始）。优先看历史里最后一行的 emo。 */
      body.last_emo = (function () {
        try {
          for (var i = history.length - 1; i >= 0; i--) {
            if (history[i] && history[i].role === "assistant" && history[i].emo) {
              return history[i].emo;
            }
          }
        } catch (e) {}
        return window.__lastEmo || "";
      })();
      // 当前背景一并带上：模型只说地点没说时间时，新场景沿用现在的时段（白天/晚上）
      var _bgNow = (WA2.session && WA2.session.currentBg) ? WA2.session.currentBg() : "";
      if (_bgNow) body.bg = _bgNow;
      if (WA2.state.outfit) body.outfit = WA2.state.outfit;
      /* 已装备物件：每轮随请求带给后端，后端按当前套装返回最新清单 */
      if (WA2.state.items && WA2.state.items.length) body.items = WA2.state.items.slice();
      /* 装备标记状态：显式传 0/1，后端就以它为准（避免"最近两句没提"就丢掉） */
      body.collar = WA2.state.collar ? 1 : 0;
      try { var _pm = localStorage.getItem("app_period") || "auto"; if (_pm !== "auto") body.period = _pm; } catch (e) {}
      return body;
    })()),
      });
      const d = await r.json();
      await applyServerReply(d);
    } catch (e) {
      $("msgText").textContent = "[网络错误] " + e.message;

    } finally {
      if (WA2.perf) WA2.perf.end("DIALOGUE_STREAMING");
    }
  }

  /* 标题 BGM: 首次交互后播放 */
  let titleBgmStarted = false;

  /* 开新游戏：把「上一局留下的待办量」清掉（这些量的归属在这里，别人别直接写 window.__xxx） */
  function resetPending() {
    window.__lastEmo = "";
    window.__nextScene = "";
    window.__nextOutfit = "";
    window.__lastThinking = "";
    window.__lastAction = "";
    try { WA2.state.items = []; WA2.state.collar = false; } catch (e) {}
    return true;
  }

  /* 剧情重演退出：把「最新一句」的那几个演出量放回去。
     这些全局量归本模块写，wt-replay 只把快照传进来，不直接碰 window.__xxx
     （前端拆分告警按「谁写谁管」算，别处再写会多出同名全局）。 */
  function restorePendingState(s) {
    if (!s) return false;
    window.__lastEmo = s.emo || "";
    window.__speakJa = s.speakJa || "";
    window.__nextScene = s.nextScene || "";
    window.__nextOutfit = s.nextOutfit || "";
    window.__lastAction = s.lastAction || "";
    window.__lastThinking = s.lastThinking || "";
    try { if (WA2.voice && WA2.voice.setEmotion) WA2.voice.setEmotion(window.__lastEmo); } catch (e) {}
    return true;
  }

  /* 剧情重演：玩家消息里的（动作）要显示到动作文本区 —— 写演出量也归本模块 */
  function setPendingAction(act, thinking) {
    window.__lastAction = act || "";
    window.__lastThinking = thinking || "";
    return true;
  }

  /* 自动续说：只请求、不渲染（预生成用） */

  async function generateContinue() {
    try {
      const r = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify((function () {
          let act = {};
          try { act = JSON.parse(localStorage.getItem("app_active_model") || "{}"); } catch (e) {}
          const b = { messages: history.map(function (m) { return { role: m.role, content: m.content }; }),
                      continue: true, memory: true,
                      last_emo: (window.__lastEmo || "") };
          if (act.model) b.model = act.model;
          if (act.url) b.base_url = act.url;
          var _bgNow2 = (WA2.session && WA2.session.currentBg) ? WA2.session.currentBg() : "";
          if (_bgNow2) b.bg = _bgNow2;
          if (WA2.state.outfit) b.outfit = WA2.state.outfit;
          if (WA2.state.items && WA2.state.items.length) b.items = WA2.state.items.slice();
          b.collar = WA2.state.collar ? 1 : 0;
          try { var _pm = localStorage.getItem("app_period") || "auto"; if (_pm !== "auto") b.period = _pm; } catch (e) {}
          return b;
        })())
      });
      const d = await r.json();
      if (!d || d.error) return null;
      if (!String(d.reply || '').trim()) {
        /* 模型这一拍只写了旁白/动作（line_type=narr 且 reply 为空）：
           这是合法的，当成一条旁白播下去，不要算成失败——
           否则连续几次就把「自动续说」关掉了。 */
        const act = String(d.action_zh || d.action || '').trim();
        if (!act) return null;
        d.line_type = 'narr';
        d.reply = act;
        d.reply_zh = act;
      }
      return d;
    } catch (e) { return null; }
  }

  /* 显示一条预生成的回复（返回语音播完的 Promise） */
  function renderQueued(d) {
    if (!d) return Promise.resolve(false);
    return applyServerReply(d);
  }

  /* 记住最后一句的中日文本（读档回显 / 会话切换时也由 session 调这里写，
     全局变量归 wt-chat 所有，别处别再直接写 window.__lastShown） */
  function setLastShown(o) {
    window.__lastShown = o || null;
  }

  /* 中日切换：把最后一句按当前语言重新显示（不写历史、不重播语音） */
  function redrawCurrent() {
    var L = window.__lastShown;
    if (!L) return false;
    try { if (WA2.replay && WA2.replay.isActive && WA2.replay.isActive()) return false; } catch (e) {}
    var text = (WA2.lang && WA2.lang.pick) ? WA2.lang.pick(L.zh, L.ja) : String(L.zh || "");
    if (!text) return false;
    var shown;
    if (L.narr) {
      shown = String(text).replace(/^[（(【\[]+/, "").replace(/[）)】\]]+$/, "").trim();
    } else if (L.prefix) {
      shown = L.prefix + "：" + "「" + String(text).replace(/^[「『]+|[」』]+$/g, "") + "」";
    } else {
      shown = "「" + String(text).replace(/^[「『]+|[」』]+$/g, "") + "」";
    }
    try { if (window.showReply) window.showReply(shown); } catch (e) {}
    return true;
  }

  WA2.chat = { send: send, resetPending: resetPending, generateContinue: generateContinue,
              renderQueued: renderQueued,
              redrawCurrent: redrawCurrent,
              setLastShown: setLastShown,
              /* 剧情重演专用：把一条「像后端回复」的数据照常演出来（不写历史/不存档） */
              renderLine: function (d, opt) { return applyServerReply(d, opt); },
              restorePendingState: restorePendingState,
              setPendingAction: setPendingAction,
              isBusy: function () { return !!typing; } };
  WA2.register("chat", WA2.chat);
  window.send = send;
  /* __export_all__ */
  ["resetPending", "WA2", "_want", "act", "actZh", "body", "d", "inp", "mood", "r", "reply", "replyZh", "shown", "text", "titleBgmStarted"].forEach(function (n) {
    try { var v = eval(n); if (v !== undefined) { window[n] = v; } } catch (e) {}
  });
})();
