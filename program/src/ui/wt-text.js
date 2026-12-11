/* text.js —— 从 game.js 搬出的功能块
 * 挂载：WA2.text；同时同步到 window 以兼容旧调用。
 *
 * 2026-12-04 打字机重做（用户报「全局一卡一卡 / 一下子全出来」）：
 *   1) clip-path 改成**像素**裁剪。以前用百分比，而百分比是相对 #msgText 盒子（780px 宽）算的，
 *      图只有 353px 宽 → 实际露出的字数 ≈ 2.2 倍（单行短句更夸张，实测 8 字文本 ≈ 5.4 倍），
 *      表现就是「没打几个字，整段已经出来了」。现在按图的显示尺寸折算成 px。
 *   2) 揭示循环改成 requestAnimationFrame + 时间累计：每帧按 elapsed 算「该显示到第几个字」，
 *      不再每字一个 setTimeout（主线程一忙，定时器排队补发，一帧蹦好几个字）。
 *      另外每帧最多推进 MAX_CHARS_PER_FRAME 字，卡顿恢复后也不会一下蹦 5~10 字。
 *   3) 起动画前等 img.decode()：图没解码就动，会先白一帧再整段冒出来。
 *   4) 几何对不上（图高 ≠ 行数×32）不再「放弃并整段瞬出」：按实际图高/图宽折算行距与步进。
 *   5) 新增 pageBusy() / nextPageAsync()：翻页到新页首字出现之间的等待信号，给 wt-replay
 *      自动播放用（以前 nextPage() 立刻返回 true、typing 还是 false，waitTyping 空过 →
 *      把后面几页连着跳掉）。nextPage() 本身的同步语义不变。
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = (WA2.util && WA2.util.$) || function (id) { return document.getElementById(id); };

  const PAGE_MAX_CHARS = 60;      // 3 行 × 每行 20 字（补丁 FONT_PER_LINE=20）
  const PAGE_MAX_LINES = 3;

  let pageTexts = [];
  let pageIndex = 0;

  function splitPages(text) {
    const raw = (text || "").replace(/\r/g, "").trim();
    if (!raw) return ["……"];
    const pages = [];
    let rest = raw;
    const BREAK = "。！？…，、；：」』）)]】";
    while (rest.length > 0) {
      if (rest.length <= PAGE_MAX_CHARS) { pages.push(rest); break; }
      let cut = PAGE_MAX_CHARS;
      // 在 60 字内找最后一个句读，找不到就硬切
      for (let i = PAGE_MAX_CHARS - 1; i >= PAGE_MAX_CHARS - 18 && i > 0; i--) {
        if (BREAK.indexOf(rest[i]) >= 0) { cut = i + 1; break; }
      }
      pages.push(rest.slice(0, cut));
      rest = rest.slice(cut);
    }
    return pages.length ? pages : ["……"];
  }

  /* ---------- 「新一页真的开始出字」信号（给 wt-replay 自动播放用） ----------
     renderPage() 是异步的（等字模图拼好+解码），而 nextPage() 必须保持同步返回 true。
     自动播放以前 nextPage() 后立刻 waitTyping()，这时图还没出来、typing 还是 false → 等了个空，
     于是连着 nextPage 把这一句剩下的页全跳过（用户报的「突然跳过一大段」）。
     现在：pageBusy() = 当前页还处在「已开始渲染、首字还没出来」的窗口；
           nextPageAsync() = 翻页 + 等新页首字出现，返回 Promise<boolean>。 */
  let pagePending = false;
  let pageWaiters = [];

  function _flushWaiters() {
    var ws = pageWaiters;
    pageWaiters = [];
    for (var i = 0; i < ws.length; i++) { try { ws[i](true); } catch (e) {} }
  }

  function pageBusy() { return pagePending; }

  /* 当前页真正开始出字（首字出现 / 整段已可见 / 被 stopReveal 直接放完）时调用 */
  function pageStarted() {
    if (!pagePending) return;
    pagePending = false;
    _flushWaiters();
  }

  function waitPageStarted() {
    if (!pagePending) return Promise.resolve(true);
    return new Promise(function (res) {
      var done = false;
      var fin = function (v) { if (done) return; done = true; res(v); };
      pageWaiters.push(fin);
      /* 兜底：字模/图片出异常时 5 秒放行，别把自动播放卡死 */
      setTimeout(function () { fin(true); }, 5000);
    });
  }

  function nextPageAsync() {
    if (!nextPage()) return Promise.resolve(false);
    return waitPageStarted().then(function () { return true; });
  }

  /* ---------- 换页渲染 ----------
     注意 renderPage 是异步的（等 gdiRenderMsg 返回图）。用 renderGen 做代次校验：
     连续 showReply/nextPage 时，过期的渲染结果直接丢弃，不覆盖新的一页。 */
  let renderGen = 0;

  function renderPage() {
    const box = $("msgText");
    const txt = pageTexts[pageIndex] || "";
    hidePageCursor();                /* 换页先收起来，打完再出 */
    _haltReveal();                   /* 上一页的打字机先停掉：新图马上替换掉旧图 */
    typing = false;
    _flushWaiters();                 /* 上一页没等到「开始」的等待者（已被新页取代）直接放行 */
    pagePending = true;
    const gen = ++renderGen;
    if (gdiRenderMsg && window.__gdiOK !== false) {
      gdiRenderMsg(txt, box, 56, 1200, 1).then((ok) => {
        if (gen !== renderGen) return;            /* 已被后来的页取代 */
        if (ok) { box.classList.add("gdi"); startReveal(box, txt); }
        else { window.__gdiOK = false; legacyTypewriter(txt); }
      }).catch(function () {
        if (gen !== renderGen) return;
        window.__gdiOK = false;
        legacyTypewriter(txt);
      });
    } else {
      legacyTypewriter(txt);
    }
  }

  /* ---------- 翻页提示：文字末尾的页面图标 ----------
     和原版一样：一段话打完、后面还有下一页时，在最后一个字后面闪动页面图标。
     文字是 /api/text 出的整段图（每字 28×32 的固定格子，见 sub_render.py），
     所以最后一字的位置可以直接由字数算出来，不用测量排版。 */
  function pageCursorEl() {
    const box = $("msgText");
    if (!box) return null;
    let cur = document.getElementById("pageCursor");
    if (!cur) {
      cur = document.createElement("div");
      cur.id = "pageCursor";
      box.appendChild(cur);
    } else if (cur.parentNode !== box) {
      box.appendChild(cur);          /* 每次重渲染 msgText 都会被清空，补回来 */
    }
    return cur;
  }

  function hidePageCursor() {
    const cur = document.getElementById("pageCursor");
    if (cur) cur.style.display = "none";
  }

  function updatePageCursor() {
    const cur = pageCursorEl();
    if (!cur) return;
    const text = pageTexts[pageIndex] || "";
    /* 打完这一页就该出现（不管后面还有没有页）；自动续说时由她自己往下走，不需要这个提示 */
    if (typing || !text || document.body.classList.contains("autoOn")) {
      cur.style.display = "none";
      return;
    }
    const img = $("msgText") && $("msgText").querySelector("img");
    if (!img || !img.naturalWidth || !img.clientWidth) {
      hidePageCursor();              /* 兜底打字机走文字：没有格子可对，先不显示 */
      return;
    }
    const scale = img.clientWidth / img.naturalWidth;
    const n = text.length;                       /* 1 起算的最后一个字 */
    const line = Math.floor((n - 1) / PER_LINE);
    const col = ((n - 1) % PER_LINE) + 1;
    /* 离最后一个字留 8px 空隙：句末没标点（或标点收得窄）时闪烁图标别贴字上 */
    cur.style.left = Math.round((col * CHAR_ADV + 8) * scale) + "px";
    cur.style.top = Math.round((line * LINE_H + 2) * scale) + "px";
    cur.style.transform = "scale(" + scale + ")";
    cur.style.display = "block";
  }

  function showReply(text) {
    pageTexts = splitPages(text);
    pageIndex = 0;
    renderPage();
  }

  function nextPage() {
    if (pageIndex < pageTexts.length - 1) {
      pageIndex++;
      renderPage();
      return true;
    }
    return false;
  }

  /* ---------- 打字机 ---------- */
  /* 文字显示速度（OPTION 1）：0 瞬间 / 1 高速 / 2 普通 / 3 顺滑，值是「每字毫秒」 */
  const SPEED_MS = [0, 14, 30, 50];
  /* 主线程卡顿（语音合成、模型流式输出、GC…）恢复后，一帧最多补这么多字：
     不设上限的话 rAF 时间累计会一帧蹦出一整屏（用户看到的就是「一下全出来」）。 */
  const MAX_CHARS_PER_FRAME = 2;

  /* 服务端排版是固定的：每字占 32×32 格子、水平步进 28px、每行 20 字、行高 32px
     （见 sub_render.py 的 FONT_ADVANCE / FONT_PER_LINE / FONT_OCCUPATION）。
     所以拿到整段的渲染图后，可以由「显示到第几个字」反推裁剪区域，
     用 clip-path 把还没轮到的字裁掉：不用逐字出图，也不会重排。 */
  const PER_LINE = 20, CHAR_ADV = 28, LINE_H = 32;

  function textSpeed() {
    const P = (window.App && window.App.getPrefs) ? window.App.getPrefs() : {};
    const s = parseInt(P.textSpeed, 10);
    return isNaN(s) ? 2 : Math.max(0, Math.min(3, s));
  }

  function _isPunct(ch) {
    /* 标点处要「停顿」得像原作：以前只乘 3，高速档 14ms×3=42ms 根本感觉不到
       （用户 2026-12-03 报「句子中间完全没有停顿」）。现在乘 6 并且至少 110ms。 */
    return /[，。！？…、,\.!?]/.test(ch);
  }

  /* 每个字的「该出现时刻」表（毫秒）：times[0]=0，times[k] = 第 k 个字出现的时刻。
     节奏和旧 setTimeout 版完全一致：第一字 delay，之后每字 delay = base；
     若上一个字是标点，delay = max(base*6, 110)。 */
  function buildSchedule(text, sp) {
    const base = SPEED_MS[sp];
    const times = [0];
    let t = 0;
    for (let i = 0; i < text.length; i++) {
      const prev = text.charAt(i - 1);
      const d = (i === 0) ? base : (_isPunct(prev) ? Math.max(base * 6, 110) : base);
      t += d;
      times.push(t);
    }
    return times;
  }

  /* 动画状态：revealEl/clip 动画，legacyEl 逐字文字动画；revealGen 用来打断过期循环 */
  let revealRAF = 0;
  let revealEl = null;
  let legacyEl = null;
  let revealGen = 0;

  function _haltReveal() {
    revealGen++;
    if (revealRAF) { window.cancelAnimationFrame(revealRAF); revealRAF = 0; }
    if (revealEl) {
      revealEl.style.clipPath = "";
      revealEl.style.webkitClipPath = "";
      revealEl = null;
    }
    legacyEl = null;
  }

  function stopReveal() {
    var leg = legacyEl;
    _haltReveal();
    /* 逐字文字动画被打断时，把剩下的文字一次补全（和旧行为一致） */
    if (leg && fullText) leg.textContent = fullText;
    typing = false;
    pageStarted();                   /* 这一页已经整段可见，别让等「新页开始」的调用方卡住 */
  }

  /* 把「已显示到第 pos 个字」应用到 clip-path（pos 可以带小数，单位=字）。
     为什么支持小数：以前每 30ms 蹦一个字，看着一顿一顿；现在每帧按时间累计、把裁剪边
     连续往前推，出字是平滑滑出来的（2026-12-04 用户报「对话框出字还是很不流畅」）。
     一律用像素坐标：clip-path 的百分比按 #msgText 盒子（780px）算，而图只有 ~353px，
     用自然像素百分比会把裁剪点放大 2.2 倍（打几个字整段就出来了）。 */
  function _clipAt(el, text, pos) {
    const img = el.querySelector("img");
    if (!img || !img.naturalWidth) return false;
    const W = img.naturalWidth, H = img.naturalHeight;
    if (pos >= text.length) {
      el.style.clipPath = ""; el.style.webkitClipPath = "";
      return true;
    }
    if (!(pos > 0)) {
      const z = "polygon(0px 0px, 0px 0px, 0px 0px)";
      el.style.clipPath = z; el.style.webkitClipPath = z;
      return true;
    }
    const cw = img.clientWidth;
    const chh = img.clientHeight;
    const sx = (cw > 0) ? cw / W : (parseFloat(window.TEXT_SCALE) || 0.625);
    const sy = (chh > 0) ? chh / H : sx;
    const imgWpx = W * sx;
    const imgHpx = H * sy;
    const lines = Math.max(1, Math.ceil(text.length / PER_LINE));
    const lineH = imgHpx / lines;                    /* 正常 = 32×scale */
    /* 步进固定 28×scale（和 pageCursor 同一套几何）：不能按 imgWpx/20 折算 ——
       最后一行字数少时整张图会比一行窄（8 字只有 228px），那样会把步进压成 1/3。 */
    const advance = CHAR_ADV * sx;
    const fmt = function (v) { return (Math.round(v * 100) / 100) + "px"; };
    const line = Math.floor(pos / PER_LINE);
    if (line >= lines) { el.style.clipPath = ""; el.style.webkitClipPath = ""; return true; }
    const col = pos - line * PER_LINE;               /* 0 ~ 20，连续值 */
    const y0 = Math.min(Math.max(0, imgHpx - 1), line * lineH);
    const y1 = Math.min(imgHpx, (line + 1) * lineH);
    const x1 = Math.min(imgWpx, col * advance + advance * 0.15);  /* 末字右侧留一点描边 */
    const poly = "polygon(0px 0px, " + fmt(imgWpx) + " 0px, " + fmt(imgWpx) + " " + fmt(y0) +
                 ", " + fmt(x1) + " " + fmt(y0) + ", " + fmt(x1) + " " + fmt(y1) + ", 0px " + fmt(y1) + ")";
    el.style.clipPath = poly;
    el.style.webkitClipPath = poly;
    return true;
  }

  /* 兼容旧调用：只显示前 k 个字（整数）。返回 false 仅表示「没有图，裁剪不了」 */
  function revealTo(el, text, k) {
    return _clipAt(el, text, k);
  }

  /* 真正开始逐字揭示（图已解码）：
     每帧按 elapsed 反查「该显示到第几个字（小数）」→ 连续推进裁剪边，不再一格一格蹦。 */
  function _begin(el, text, sp, gen) {
    if (gen !== revealGen) return;
    revealEl = el;
    fullText = text;
    if (!_clipAt(el, text, 0)) { legacyTypewriter(text); return; }
    typing = true;
    const times = buildSchedule(text, sp);
    const len = text.length;
    const total = times[len] || 1;
    let shownPos = 0;
    let t0 = -1;
    let signaled = false;
    /* elapsed → 显示到第几个字（可带小数）：在 times[k]~times[k+1] 之间线性插值，
       所以标点处的时间停顿变成「慢慢滑出下一个字」，而不是画面完全冻住一下。 */
    function posAt(elapsed) {
      if (elapsed >= total) return len;
      if (elapsed <= 0) return 0;
      var lo = 0, hi = len;
      while (lo + 1 < hi) {
        var mid = (lo + hi) >> 1;
        if (times[mid] <= elapsed) lo = mid; else hi = mid;
      }
      var tA = times[lo], tB = times[lo + 1];
      var f = (tB > tA) ? (elapsed - tA) / (tB - tA) : 1;
      if (f < 0) f = 0;
      if (f > 1) f = 1;
      return lo + f;
    }
    const frame = function (ts) {
      if (revealEl !== el || revealGen !== gen) return;
      if (t0 < 0) t0 = ts;
      var target = posAt(ts - t0);
      /* 主线程卡过之后别一帧补一大段（那又会变成「一下全出来」） */
      if (target > shownPos + MAX_CHARS_PER_FRAME) target = shownPos + MAX_CHARS_PER_FRAME;
      if (target > shownPos) {
        shownPos = target;
        _clipAt(el, text, shownPos);
        if (!signaled) { signaled = true; pageStarted(); }   /* 首字出来 = 新页真的开始了 */
      }
      if (shownPos >= len) { _finishReveal(el); return; }
      revealRAF = window.requestAnimationFrame(frame);
    };
    revealRAF = window.requestAnimationFrame(frame);
  }

  function _finishReveal(el) {
    if (revealRAF) { window.cancelAnimationFrame(revealRAF); revealRAF = 0; }
    if (revealEl) {
      revealEl.style.clipPath = "";
      revealEl.style.webkitClipPath = "";
      revealEl = null;
    }
    typing = false;
    pageStarted();
    updatePageCursor();
  }

  function startReveal(el, text) {
    text = text || "";
    _haltReveal();
    typing = false;
    if (!el || !text) { updatePageCursor(); pageStarted(); return; }
    const sp = textSpeed();
    if (sp === 0) { pageStarted(); updatePageCursor(); return; }   /* 瞬间显示：整段直接出来 */
    const img = el.querySelector("img");
    if (!img) { legacyTypewriter(text); return; }   /* 没有图：退回逐字文字，别整段闪出 */
    const gen = revealGen;
    const go = function () {
      if (gen !== revealGen) return;        /* 期间被 stopReveal / 新页打断 */
      _begin(el, text, sp, gen);
    };
    if (img.complete && img.naturalWidth) {
      /* 图 onload 过不代表已解码：先 decode 再起动画。decode 期间先把还没轮到的字裁掉，
         否则会先露一下整段再从第一个字重打（看起来就是「闪一下全出来」）。 */
      revealTo(el, text, 0);
      if (img.decode) img.decode().then(go, go);
      else go();
    } else {
      img.addEventListener("load", function () { go(); }, { once: true });
    }
  }

  function typewriter(text, done) {
    const box = $("msgText");
    if (box && window.__gdiOK !== false) {
      // 先按 17px/520px 宽度渲染整段
      gdiRenderMsg(text, box, 56, 1200, 1).then((ok) => {
        if (ok) {
          fullText = text;
          box.classList.add("gdi");
          startReveal(box, text);
          if (done) done();
        } else {
          legacyTypewriter(text, done);
        }
      });
      return;
    }
    legacyTypewriter(text, done);
  }

  /* 兜底打字机：没有字模图时逐字改 textContent（同样用 rAF + 时间累计） */
  function legacyTypewriter(text, done) {
    const el = $("msgText");
    _haltReveal();
    if (!el) { typing = false; done && done(); return; }
    fullText = text;
    el.textContent = "";
    const sp = textSpeed();
    const base = SPEED_MS[sp];
    if (base === 0) {
      el.textContent = text; typing = false; done && done(); hidePageCursor(); pageStarted();
      return;
    }
    typing = true;
    legacyEl = el;
    const gen = revealGen;
    const times = buildSchedule(text, sp);
    for (let i = 1; i < times.length; i++) times[i] = Math.max(0, times[i] - base);  /* 旧版第一字立刻出 */
    let shown = 0;
    let t0 = -1;
    let signaled = false;
    const frame = function (ts) {
      if (revealGen !== gen || legacyEl !== el) return;
      if (t0 < 0) t0 = ts;
      const elapsed = ts - t0;
      let target = 0;
      while (target < text.length && times[target + 1] <= elapsed) target++;
      if (target > shown + MAX_CHARS_PER_FRAME) target = shown + MAX_CHARS_PER_FRAME;
      if (target > shown) {
        shown = target;
        el.textContent = text.slice(0, shown);
        if (!signaled) { signaled = true; pageStarted(); }
      }
      if (shown >= text.length) {
        typing = false; legacyEl = null; done && done(); hidePageCursor(); return;
      }
      revealRAF = window.requestAnimationFrame(frame);
    };
    revealRAF = window.requestAnimationFrame(frame);
  }

  /* ---------- Backlog ---------- */
  var _exp = {};
  var _names = ["hidePageCursor", "legacyTypewriter", "nextPage", "nextPageAsync", "pageBusy",
                "pageCursorEl", "renderPage", "revealTo", "showReply", "splitPages", "startReveal",
                "stopReveal", "textSpeed", "typewriter", "updatePageCursor", "buildSchedule"];
  for (var _i = 0; _i < _names.length; _i++) {
    try { var _f = eval(_names[_i]); if (typeof _f === "function") { _exp[_names[_i]] = _f; window[_names[_i]] = _f; } } catch (e) {}
  }
  WA2.text = _exp;
  WA2.register("text", _exp);
  /* __export_all__ */
  ["hidePageCursor", "legacyTypewriter", "nextPage", "nextPageAsync", "pageBusy", "pageCursorEl",
   "renderPage", "revealTo", "showReply", "splitPages", "startReveal", "stopReveal", "textSpeed",
   "typewriter", "updatePageCursor", "buildSchedule", "BREAK", "PAGE_MAX_CHARS", "PAGE_MAX_LINES",
   "PER_LINE", "CHAR_ADV", "LINE_H", "SPEED_MS", "MAX_CHARS_PER_FRAME", "WA2", "_exp", "_names",
   "pageIndex", "pageTexts", "pagePending", "revealEl", "revealGen", "renderGen", "legacyEl"].forEach(function (n) {
    try { var v = eval(n); if (v !== undefined) { window[n] = v; } } catch (e) {}
  });
})();

/* 兼容：旧代码/探针会用这两个名字 */
if (typeof window.__startReveal !== "function") {
  window.__startReveal = function (el, text) { try { return startReveal(el, text); } catch (e) {} };
}
if (typeof window.__stopReveal !== "function") {
  window.__stopReveal = function () { try { return stopReveal(); } catch (e) {} };
}
