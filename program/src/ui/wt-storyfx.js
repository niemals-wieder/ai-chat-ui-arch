/* wt-storyfx.js —— 导入剧本的「逐句演出」层（P0 第二阶段）

 * 背景：剧本 JSON（`<data>/story/<id>.json`）现在逐句带 `fx`：
 *   { bg, cg, sprites:[{f,x,l,a,w,h}], bgm, se, novel }
 * 全部是相对 `/game/` 的图片/音频地址（素材在 `res/assets/story/`，本地转换，不入库）。
 *
 * 本文件只做「按行应用画面/声音」，不碰 history / 存档 / 对话文本：
 *   · 背景：直接换 #bgLayer 的图（走 wt-fade 的交叉淡化，没有就硬切）
 *   · 立绘：自己一层（#storySprites），按引擎公式摆位（x=(1280-w)/2+offset、底边贴 0，
 *     乘 0.625）；换图交叉淡化（同一套 WA2.fade 开关/时长），快进直接落最终状态
 *   · 事件 CG：自己一层（#storyCg），盖在立绘上面
 *   · BGM：独立 <audio> loop；SE：每次 new Audio().play()
 *   · 剧本模式里 #spriteWrap（聊天用的单张立绘）要藏起来，见 game450.css 的 body.storyOn
 *
 * 对外：WA2.storyfx = { enter, apply(fx), clear, bgm }
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = (WA2.util && WA2.util.$) || function (id) { return document.getElementById(id); };

  var SCALE = 800 / 1280;             // 素材 1280x720 → 舞台 800x450
  var bgmAudio = null;
  var curBg = "";
  var curBgm = "";

  function stage() { return $("stage"); }

  function ensureLayers() {
    var st = stage();
    if (!st) return null;
    var bg2 = $("bgLayer2") || $("bgLayer");
    /* 必须插进 #gameScreen（背景层的父节点）里：以前拿 #stage 当父节点，会 append 到最末尾 → 立绘跑到 UI 最上层 */
    var host = (bg2 && bg2.parentNode) || $("gameScreen") || st;
    var box = $("storyFx");
    if (!box) {
      box = document.createElement("div");
      box.id = "storyFx";
      box.style.cssText = "position:absolute;inset:0;pointer-events:none;overflow:hidden;";
      var sp = document.createElement("div");
      sp.id = "storySprites";
      sp.style.cssText = "position:absolute;inset:0;";
      var cg = document.createElement("img");
      cg.id = "storyCg";
      cg.alt = "";
      cg.style.cssText = "position:absolute;inset:0;width:100%;height:100%;object-fit:cover;" +
                         "object-position:center top;" +
                         "opacity:0;transition:opacity .35s;";
      box.appendChild(sp);
      box.appendChild(cg);
      if (bg2) host.insertBefore(box, bg2.nextSibling);
      else host.appendChild(box);
    } else if (box.parentNode !== host) {
      /* 旧版本可能已经把它 append 到 #stage 顶层了：挪回 #gameScreen 里 */
      host.insertBefore(box, bg2 ? bg2.nextSibling : null);
    }
    return box;
  }

  /* ---------- 背景 ---------- */
  function applyBg(url) {
    if (url === curBg) return;
    curBg = url || "";
    if (!url) {
      var l0 = $("bgLayer");
      if (l0) {
        if (WA2.fade && WA2.fade.crossBg) WA2.fade.crossBg("", null, null);
        l0.style.backgroundImage = "none";
        l0.style.backgroundColor = "#1b2430";
      }
      return;
    }
    try {
      if (WA2.fade && WA2.fade.crossBg) {
        WA2.fade.crossBg(url, null, function () {
          var l = $("bgLayer");
          if (l) { l.style.backgroundImage = "url(\"" + url + "\")"; l.style.backgroundColor = ""; }
        });
        return;
      }
    } catch (e) {}
    var l = $("bgLayer");
    if (l) {
      l.style.backgroundImage = "url(\"" + url + "\")";
      l.style.backgroundColor = "";
    }
  }

  /* ---------- 立绘（切换时交叉淡化） ----------
     开关/时长读 WA2.fade（读不到就 240ms）。新图叠一层 #storySpritesNext（主层上面、
     CG 下面），旧层 1→0、新层 0→1 同时走，淡完把新图搬回 #storySprites；目标为空 =
     旧图纯淡出；快进（instant=true）直接落最终状态；连切先把上一段就地收尾再开新段。 */
  var sprSpec = [];          // #storySprites 当前这一组的目标状态
  var sprKey = "";           // sprSpec 的指纹
  var sprNext = null;        // 过渡中的新层（淡完就拆掉）
  var sprTimer = 0;          // 过渡收尾定时器
  var sprSeq = 0;            // 过渡序号：新的一段开始后，旧的收尾作废
  /* 电子小说多立绘：fx.cast 在场者（按出场顺序）/ fx.hl 当前高亮，fx.sprites 是主图
     （可能是面板逐句覆盖）；其余在场者用 meta 固定立绘补上，摆左/中/右并压暗。手动加多张按原样。 */
  var SPRITE_SLOTS = { 1: [0], 2: [-288, 288], 3: [-384, 0, 384] };
  var DIM_BRIGHTNESS = 0.72;      // 非说话者不透明，只把亮度压到 72%（不靠透明度压暗）
  function composeSprites(fx) {
    var base = fx && fx.sprites, names = fx && fx.cast;
    if (!names || names.length < 2 || !base || base.length !== 1) return base || [];
    var meta = (window.__storyMeta && window.__storyMeta.cast) || {};
    var n = Math.min(names.length, 3); var xs = SPRITE_SLOTS[n] || [0];
    var hl = names.indexOf(fx.hl) >= 0 ? fx.hl : names[0];
    var out = [];
    for (var i = 0; i < n; i++) {
      var s = names[i] === hl ? base[0] : meta[names[i]];
      if (s) out.push({ f: s.f, w: s.w, h: s.h, x: xs[i] || 0, l: 0, a: 255, br: names[i] === hl ? 1 : DIM_BRIGHTNESS });
    }
    return out.length ? out : base;
  }
  function sprFadeCfg() {
    var on = false, ms = 240;
    try { if (WA2.fade) { on = !!(WA2.fade.enabled && WA2.fade.enabled()); if (WA2.fade.ms) ms = WA2.fade.ms(); } } catch (e) {}
    return { on: on, ms: ms };
  }
  function sprBusy() { return !!(sprNext || sprTimer); }
  /* fx.sprites 整理成 DOM 用的一组：x=(1280-w)/2+offset、底边贴 0，乘 0.625 */
  function sprList(list) {
    var want = [];
    (list || []).forEach(function (s) {
      if (!s || !s.f) return;
      var w = (+s.w || 960) * SCALE, h = (+s.h || 720) * SCALE, x = (+s.x || 0) * SCALE;
      want.push({ f: s.f, left: (800 - w) / 2 + x, w: w, h: h,
                  a: (s.a === undefined ? 255 : s.a) / 255, l: +s.l || 0,
                  br: s.br === undefined ? 1 : +s.br });
    });
    want.sort(function (a, b) { return (a.l - b.l) || (a.left - b.left); });
    return want;
  }
  function sprKeyOf(want) {
    return want.map(function (s) {
      return s.f + "@" + s.l + ":" + s.left + "," + s.w + "," + s.h + "#" + s.a + "*" + s.br;
    }).join("|");
  }
  /* 只比文件名（顺序也算）：同一组图只是透明度/位置变了，就地改，不重建 DOM */
  function sameFiles(a, b) {
    if (a.length !== b.length) return false;
    for (var i = 0; i < a.length; i++) if (a[i].f !== b[i].f) return false;
    return true;
  }
  function sprFill(box, want) {
    box.innerHTML = "";
    want.forEach(function (s) {
      var img = document.createElement("img");
      img.src = s.f;
      img.alt = "";
      img.setAttribute("data-f", s.f);
      img.style.cssText = "position:absolute;bottom:0;left:" + s.left + "px;" +
        "width:" + s.w + "px;height:" + s.h + "px;opacity:" + s.a + ";" + (s.br < 1 ? "filter:brightness(" + s.br + ");" : "");
      box.appendChild(img);
    });
  }
  /* 收尾：新层转正（新图搬进 #storySprites），空列表淡出就清空；主层 opacity 复位、叠层移除 */
  function sprFinish() {
    if (sprTimer) { clearTimeout(sprTimer); sprTimer = 0; }
    sprSeq++;
    var box = $("storySprites"), g = sprNext;
    sprNext = null;
    if (!box) { if (g && g.parentNode) g.parentNode.removeChild(g); return; }
    if (g) {
      var imgs = Array.prototype.slice.call(g.children || []);
      box.innerHTML = "";
      imgs.forEach(function (im) { box.appendChild(im); });
      if (g.parentNode) g.parentNode.removeChild(g);
    } else if (!sprSpec.length) {
      box.innerHTML = "";
    } else {
      return;                     /* 没有过渡可收，别去动主层 */
    }
    box.style.transition = "none";
    box.style.opacity = "1";
    void box.offsetWidth;
    box.style.transition = "";
  }
  function applySprites(list, instant) {
    var box = $("storySprites");
    if (!box) return;
    var want = sprList(list);
    var key = sprKeyOf(want);
    if (!sprBusy() && key === sprKey) return;     /* 和现在一样：什么都不用做 */
    if (sprBusy()) sprFinish();                   /* 上一段过渡没完：先就地收尾 */
    var fc = sprFadeCfg();
    var anim = !instant && fc.on;
    var t = fc.ms;
    var had = box.children.length > 0;
    /* 同一组文件（只是亮度/透明度/位置变了）：就地更新，亮度/透明度带淡淡渐变 */
    if (want.length && sameFiles(want, sprSpec)) {
      var kids = box.children;
      for (var i = 0; i < want.length; i++) {
        var el = kids[i];
        if (!el) break;
        el.style.transition = anim ? ("opacity " + t + "ms linear, filter " + t + "ms linear") : "none";
        el.style.opacity = String(want[i].a);
        el.style.filter = want[i].br < 1 ? ("brightness(" + want[i].br + ")") : "";
        el.style.left = want[i].left + "px";
        el.style.width = want[i].w + "px";
        el.style.height = want[i].h + "px";
        el.setAttribute("data-f", want[i].f);
      }
      sprSpec = want; sprKey = key;
      return;
    }
    /* 关过渡 / 快进 / 之前没图：直接切，不播过渡 */
    if (!anim || !had) {
      sprFill(box, want);
      box.style.transition = "none";
      box.style.opacity = "1";
      sprSpec = want; sprKey = key;
      return;
    }
    /* 目标为空（剧本里 sprites: [] 收立绘）：旧图纯淡出，淡完清空 */
    if (!want.length) {
      box.style.transition = "none";
      box.style.opacity = "1";
      void box.offsetWidth;
      box.style.transition = "opacity " + t + "ms linear";
      box.style.opacity = "0";
      sprSpec = want; sprKey = key;
      var my0 = ++sprSeq;
      sprTimer = setTimeout(function () {
        if (my0 !== sprSeq) return;
        sprFinish();
      }, t + 40);
      return;
    }
    /* 交叉淡化：新的一组叠一层，旧层 1→0、新层 0→1 同时走 */
    var g = document.createElement("div");
    g.id = "storySpritesNext";
    g.style.cssText = "position:absolute;inset:0;pointer-events:none;opacity:0;";
    sprFill(g, want);
    var cg = $("storyCg");
    var host = box.parentNode;
    if (cg && cg.parentNode === host) host.insertBefore(g, cg);
    else host.insertBefore(g, box.nextSibling);
    box.style.transition = "none";
    box.style.opacity = "1";
    void g.offsetWidth;
    box.style.transition = "opacity " + t + "ms linear";
    g.style.transition = "opacity " + t + "ms linear";
    box.style.opacity = "0";
    g.style.opacity = "1";
    sprNext = g;
    sprSpec = want; sprKey = key;
    var my = ++sprSeq;
    sprTimer = setTimeout(function () {
      if (my !== sprSeq) return;
      sprFinish();
    }, t + 40);
  }

  /* ---------- 事件 CG ---------- */
  function applyCg(url) {
    var el = $("storyCg");
    if (!el) return;
    if (!url) { el.style.opacity = "0"; el.removeAttribute("src"); return; }
    if (el.getAttribute("src") !== url) {
      /* 图挂了就藏掉（别留一块黑屏盖着背景） */
      el.onerror = function () { el.style.opacity = "0"; };
      el.setAttribute("src", url);
    }
    el.style.opacity = "1";
  }
  /* ---------- 声音 ----------
     BGM 两种写法：字符串 = 整首 loop；{i,l} = 前奏 + 循环段（以前只拷前奏当整首，
     听感是「播几秒又从头重播」）。同一个 key 不重开，避免一句一重播。 */
  function bgmKey(v) {
    if (!v) return "";
    if (typeof v === "string") return v;
    return String(v.i || "") + "|" + String(v.l || "");
  }
  function bgmVol() {
    var vol = 0.6;
    try { if (WA2.audio && WA2.audio.bgmVolume) vol = WA2.audio.bgmVolume(); } catch (e) {}
    return Math.max(0, Math.min(1, vol));
  }

  function stopBgm() {
    if (!bgmAudio) return;
    try { bgmAudio.onended = null; } catch (e) {}
    try { bgmAudio.pause(); } catch (e) {}
    bgmAudio = null;
  }

  function playBgm(v) {
    var key = bgmKey(v);
    if (key === curBgm) return;
    curBgm = key;
    stopBgm();
    if (!v) return;
    try {
      if (typeof v === "string") {
        var a = new Audio(v);
        a.loop = true;
        a.volume = bgmVol();
        a.play().catch(function () {});
        bgmAudio = a;
        return;
      }
      var intro = new Audio(v.i);
      intro.loop = false;
      intro.volume = bgmVol();
      bgmAudio = intro;
      intro.onended = function () {
        if (curBgm !== key) return;
        intro.onended = null;
        try {
          var lp = new Audio(v.l);
          lp.loop = true;
          lp.volume = bgmVol();
          lp.play().catch(function () {});
          bgmAudio = lp;
        } catch (e) { bgmAudio = null; }
      };
      intro.play().catch(function () {
        /* 前奏放不出来就直接进循环段，别整首没声 */
        if (curBgm !== key) return;
        try {
          var lp2 = new Audio(v.l);
          lp2.loop = true;
          lp2.volume = bgmVol();
          lp2.play().catch(function () {});
          bgmAudio = lp2;
        } catch (e) { bgmAudio = null; }
      });
    } catch (e) { bgmAudio = null; }
  }

  /* 音效（SE）暂时不播：原作 SE 里混着翻页/系统音，逐句触发就是一路「啪啪」响。
     数据里的 se 事件还在，等要做「只播非系统音效」时再放开 */

  /* ---------- 对外 ---------- */
  function enter() {
    ensureLayers();
    curBg = "";
    curBgm = "";
    applyCg("");
    applySprites([], true);        /* 进剧本：直接清空，不播淡出 */
    stopBgm();
  }

  /* instant=true：快进用，演出直接落最终状态（立绘不播过渡） */
  function apply(fx, instant) {
    if (!fx) return;
    ensureLayers();
    if (fx.bg !== undefined) applyBg(fx.bg);
    if (fx.sprites !== undefined) applySprites(composeSprites(fx), instant);
    if (fx.cg !== undefined) applyCg(fx.cg);
    if (fx.bgm !== undefined) playBgm(fx.bgm);
    if (fx.novel !== undefined) {
      try { document.body.classList.toggle("storyNovel", !!fx.novel); } catch (e) {}
    }
  }

  function clear() {
    applyCg("");
    applySprites([], true);        /* 退出/清场：立即清空，不播淡出 */
    playBgm("");
    try { document.body.classList.remove("storyNovel"); } catch (e) {}
    /* 只有我们真换过背景时才撤（普通历史重演不走这里，别把聊天的背景洗掉） */
    if (curBg) applyBg("");
    curBg = "";
  }

  /* 从第 idx 句开始播之前，把 0..idx 的演出状态「快进」出来（回想里点某句重演用）
     keepBgm：同一篇里前后跳句时传 true —— 同一首 BGM 继续播，不要从头重放。 */
  function seek(list, idx, keepBgm) {
    ensureLayers();
    var keep = keepBgm ? curBgm : "";
    curBg = "";
    applyCg("");
    applySprites([], true);
    curBgm = keep;
    if (!keep) stopBgm();
    list = list || [];
    for (var i = 0; i <= idx && i < list.length; i++) {
      var fx = list[i] && list[i].fx;
      if (!fx) continue;
      var step = {};
      ["bg", "cg", "sprites", "cast", "hl", "novel"].forEach(function (k) {
        if (fx[k] !== undefined) step[k] = fx[k];
      });
      apply(step, true);           /* 快进：立绘不播过渡、不留定时器 */
    }
    /* 音乐只认最后一句的状态（中途的循环播放不重放） */
    var last = null;
    for (var j = idx; j >= 0; j--) {
      if (list[j] && list[j].fx && list[j].fx.bgm !== undefined) { last = list[j].fx.bgm; break; }
    }
    if (last !== null) apply({ bgm: last });
    else if (keep) playBgm("");
  }

  var api = { enter: enter, apply: apply, clear: clear, seek: seek,
              state: function () { return { bg: curBg, bgm: curBgm }; } };
  WA2.storyfx = api;
  if (WA2.register) WA2.register("storyfx", api);
})();
