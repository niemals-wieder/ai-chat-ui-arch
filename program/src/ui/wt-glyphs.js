/* wt-glyphs.js —— 逐字字模：前端用一张本地图集自己拼图，不再逐段请求 /api/text
 *
 * 背景：以前 /api/text 是「整段文字 → 一张 PNG」，缓存 key 是整段字符串，
 * 所以新句子永远是新图；启动还清 text_cache，每次打开回想都要重烤上万张。
 * 现在后端把「每个字」预生成成一张 32×32 格的图集（glyph_atlas.py，约 3800~5000 字、
 * 2~3 MB），这里按 sub_render 的固定网格自己拼：
 *     · 每字步进 28px（tight 模式下 ASCII 16px），行高 32px，每行默认 20 全角字
 *     · 字形自带 2px 黑描边；颜色用像素乘法染色（和 sub_render.tint_rgba 同规则）
 *     · 拼出来的是 canvas → PNG data URL，塞进原来放 <img> 的地方，DOM/打字机全不变
 * 缺字 / 图集没就绪 / 参数不支持 → 返回 null，调用方回退原来的 /api/text（行为一致）。
 *
 * 挂载：WA2.glyphs；对外 window.__glyphImage / window.__glyphLayout / window.__glyphReady
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = (WA2.util && WA2.util.$) || function (id) { return document.getElementById(id); };

  var CELL = 32, FULL_ADV = 28, TIGHT_ADV = 16, STROKE = 2, PER_LINE = 20;
  var state = {
    ready: false, failed: false,
    index: null, atlas: null, map: null,
    cache: {}, cacheN: 0, cacheMax: 800,
    stat: { built: 0, hit: 0, missChar: 0, fallback: 0 }
  };

  function _loadImage(src) {
    return new Promise(function (res, rej) {
      var img = new Image();
      img.onload = function () { res(img); };
      img.onerror = function () { rej(new Error("glyph atlas load fail")); };
      img.src = src;
    });
  }

  function load() {
    if (state.ready) return Promise.resolve(true);
    if (state._p) return state._p;
    state._p = fetch("/api/glyph/index", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("glyph index " + r.status); return r.json(); })
      .then(function (idx) {
        if (!idx || !idx.chars || !idx.chars.length) throw new Error("glyph index empty");
        var m = {};
        var chars = idx.chars;
        for (var i = 0; i < chars.length; i++) m[chars[i]] = i;
        state.index = idx;
        CELL = idx.cell || 32;
        FULL_ADV = idx.full_advance || 28;
        TIGHT_ADV = idx.tight_advance || 16;
        STROKE = (idx.stroke === undefined ? 2 : idx.stroke);
        var v = "?v=" + (idx.built_at || idx.version || 1);
        return _loadImage("/api/glyph/atlas" + v).then(function (atlas) {
          state.atlas = atlas;
          state.map = m;
          state.ready = true;
          return true;
        });
      })
      .catch(function (e) {
        state.failed = true; state._p = null;
        try { console.warn("[glyph]", e && e.message || e); } catch (err) {}
        return false;
      });
    return state._p;
  }

  /* 一行放几个字 / 怎么折行：和 sub_render.render_block 的规则一致
     （len(cur) >= per_line 或 len(cur)*28 > maxw 就换行；空文本按一个空格） */
  function layout(text, opt) {
    opt = opt || {};
    var perLine = parseInt(opt.perLine, 10) || PER_LINE;
    var maxW = parseInt(opt.maxW, 10) || 1200;
    var tight = !!opt.tight;
    var s = String(text === undefined || text === null ? "" : text).replace(/\r/g, "");
    if (!s) s = " ";
    var lines = [];
    var cur = "";
    var curW = 0;
    function flush() { lines.push({ text: cur, width: curW + STROKE * 2 }); cur = ""; curW = 0; }
    for (var i = 0; i < s.length; i++) {
      var ch = s[i];
      if (ch === "\n") { flush(); continue; }
      if (cur.length >= perLine || cur.length * FULL_ADV > maxW) { flush(); }
      cur += ch;
      curW += (tight && ch.charCodeAt(0) < 128) ? TIGHT_ADV : FULL_ADV;
    }
    flush();
    var width = 0;
    for (var k = 0; k < lines.length; k++) width = Math.max(width, lines[k].width);
    return { lines: lines, width: Math.max(1, width), height: Math.max(1, lines.length * CELL),
             perLine: perLine, cell: CELL };
  }

  function _tint(canvas, hex) {
    var c = String(hex || "").replace("#", "");
    if (c.length !== 6) return;
    try {
      var r = parseInt(c.substr(0, 2), 16), g = parseInt(c.substr(2, 2), 16),
          b = parseInt(c.substr(4, 2), 16);
      var ctx = canvas.getContext("2d");
      var d = ctx.getImageData(0, 0, canvas.width, canvas.height);
      var px = d.data;
      for (var i = 0; i < px.length; i += 4) {
        if (!px[i + 3]) continue;
        px[i] = (px[i] * r / 255) | 0;
        px[i + 1] = (px[i + 1] * g / 255) | 0;
        px[i + 2] = (px[i + 2] * b / 255) | 0;
      }
      ctx.putImageData(d, 0, 0);
    } catch (e) {}
  }

  function draw(text, opt) {
    var L = layout(text, opt);
    var cv = document.createElement("canvas");
    cv.width = L.width; cv.height = L.height;
    var ctx = cv.getContext("2d");
    var atlas = state.atlas, map = state.map, idx = state.index;
    if (!ctx || !atlas || !map) return null;
    var cols = idx.cols || 64;
    for (var li = 0; li < L.lines.length; li++) {
      var line = L.lines[li];
      var x = 0;
      var y = li * CELL;
      for (var j = 0; j < line.text.length; j++) {
        var ch = line.text[j];
        var cell = map[ch];
        if (cell === undefined) { state.stat.missChar++; return null; }
        var sx = (cell % cols) * CELL, sy = Math.floor(cell / cols) * CELL;
        ctx.drawImage(atlas, sx, sy, CELL, CELL, x, y, CELL, CELL);
        x += (opt && opt.tight && ch.charCodeAt(0) < 128) ? TIGHT_ADV : FULL_ADV;
      }
    }
    if (opt && opt.color) _tint(cv, opt.color);
    return cv;
  }

  function cacheKey(text, opt) {
    opt = opt || {};
    return [text, opt.perLine || "", opt.maxW || "", opt.tight ? 1 : 0, opt.color || ""].join("\u0001");
  }

  /* 核心出口：返回 Promise<HTMLImageElement|null>；null = 调用方回退 /api/text
     ⚠ 缓存里必须存 **dataURL 字符串**，不能存 Image 节点：回想里「和纱」会出现上千次，
     同一个 <img> 被 append 到新位置时会从旧位置**搬走**（appendChild 是移动语义），
     表现就是滑到哪、哪的角色名消失。每次返回一个全新 Image。 */
  function glyphImage(text, opt) {
    opt = opt || {};
    return load().then(function (ok) {
      if (!ok) return null;
      var key = cacheKey(text, opt);
      var hit = state.cache[key];
      if (hit) {
        state.stat.hit++;
        return _loadImage(hit).catch(function () { return null; });
      }
      var cv = draw(text, opt);
      if (!cv) return null;
      var url;
      try { url = cv.toDataURL("image/png"); } catch (e) { return null; }
      state.stat.built++;
      if (state.cacheN >= state.cacheMax) {
        var ks = Object.keys(state.cache);
        for (var di = 0; di <= ks.length - state.cacheMax; di++) {
          delete state.cache[ks[di]];
          state.cacheN--;
        }
      }
      state.cache[key] = url;
      state.cacheN++;
      return _loadImage(url).catch(function () { return null; });
    }).catch(function () { return null; });
  }

  function status() {
    return { ready: state.ready, failed: state.failed,
             count: state.index ? state.index.count : 0,
             cache: state.cacheN, built: state.stat.built, hit: state.stat.hit,
             missChar: state.stat.missChar };
  }

  window.__glyphReady = load();
  window.__glyphImage = glyphImage;
  window.__glyphLayout = layout;
  window.__glyphStatus = status;
  WA2.glyphs = { load: load, image: glyphImage, layout: layout, status: status };
  if (WA2.register) WA2.register("glyphs", WA2.glyphs);
})();
