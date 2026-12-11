/* wt-storyfx.js —— 导入剧本的「逐句演出」层（P0 第二阶段）

 * 背景：剧本 JSON（`<data>/story/<id>.json`）现在逐句带 `fx`：
 *   { bg, cg, sprites:[{f,x,l,a,w,h}], bgm, se, novel }
 * 全部是相对 `/game/` 的图片/音频地址（素材在 `res/assets/story/`，本地转换，不入库）。
 *
 * 本文件只做「按行应用画面/声音」，不碰 history / 存档 / 对话文本：
 *   · 背景：直接换 #bgLayer 的图（走 wt-fade 的交叉淡化，没有就硬切）
 *   · 立绘：自己一层（#storySprites），按引擎公式摆位：x=(1280-w)/2+offset、底边贴 0；
 *     舞台是 800x450，所以统一乘 0.625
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
    /* 必须插进 #gameScreen（背景层的父节点）里，插在背景后面、文字/工具栏前面；
       以前拿 #stage 当父节点判断，条件不成立就 append 到 #stage 最末尾 → 立绘跑到 UI 最上层。 */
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

  /* ---------- 立绘 ---------- */
  function applySprites(list) {
    var box = $("storySprites");
    if (!box) return;
    var want = [];
    (list || []).forEach(function (s) {
      if (!s || !s.f) return;
      var w = (+s.w || 960) * SCALE;
      var h = (+s.h || 720) * SCALE;
      var x = (+s.x || 0) * SCALE;
      want.push({ f: s.f, left: (800 - w) / 2 + x, w: w, h: h,
                  a: (s.a === undefined ? 255 : s.a) / 255, l: +s.l || 0 });
    });
    /* 数量 + 文件名一致就只更新透明度，避免每句重建造成闪烁 */
    var same = box.childNodes.length === want.length;
    if (same) {
      for (var i = 0; i < want.length; i++) {
        var im = box.childNodes[i];
        if (im.getAttribute("data-f") !== want[i].f) { same = false; break; }
      }
    }
    if (same) {
      for (var k = 0; k < want.length; k++) {
        var el = box.childNodes[k];
        el.style.opacity = String(want[k].a);
        el.style.left = want[k].left + "px";
        el.style.width = want[k].w + "px";
        el.style.height = want[k].h + "px";
      }
      return;
    }
    box.innerHTML = "";
    want.sort(function (a, b) { return (a.l - b.l) || (a.left - b.left); });
    want.forEach(function (s) {
      var img = document.createElement("img");
      img.src = s.f;
      img.alt = "";
      img.setAttribute("data-f", s.f);
      img.style.cssText = "position:absolute;bottom:0;left:" + s.left + "px;" +
        "width:" + s.w + "px;height:" + s.h + "px;opacity:" + s.a + ";";
      box.appendChild(img);
    });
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
     BGM 有两种写法：
       · 字符串 = 整首（loop）
       · {i,l}  = 前奏 + 循环段（原作引擎把 BGM_xxx_A 播一遍前奏、再循环 BGM_xxx_B；
                  以前只拷了前奏当整首循环，听感就是「播几秒又从头重新播」）
     同一个 key 不重开，避免一句一重播。 */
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
    applySprites([]);
    stopBgm();
  }

  function apply(fx) {
    if (!fx) return;
    ensureLayers();
    if (fx.bg !== undefined) applyBg(fx.bg);
    if (fx.sprites !== undefined) applySprites(fx.sprites);
    if (fx.cg !== undefined) applyCg(fx.cg);
    if (fx.bgm !== undefined) playBgm(fx.bgm);
    if (fx.novel !== undefined) {
      try { document.body.classList.toggle("storyNovel", !!fx.novel); } catch (e) {}
    }
  }

  function clear() {
    applyCg("");
    applySprites([]);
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
    applySprites([]);
    curBgm = keep;
    if (!keep) stopBgm();
    list = list || [];
    for (var i = 0; i <= idx && i < list.length; i++) {
      var fx = list[i] && list[i].fx;
      if (!fx) continue;
      var step = {};
      ["bg", "cg", "sprites", "novel"].forEach(function (k) {
        if (fx[k] !== undefined) step[k] = fx[k];
      });
      apply(step);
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
