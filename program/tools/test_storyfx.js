/* wt-storyfx.js 立绘交叉淡化的自测（纯 Node，不开界面、不需要浏览器）。
 *
 * 跑法：
 *   cd program
 *   node tools/test_storyfx.js
 *
 * 用一套最小假 DOM + 假定时器验：
 *   1. 进剧本 / 第一次画立绘：直接出现，不走过渡，位置尺寸按 800x450 舞台缩放
 *   2. 换立绘：旧层 1→0、新层 0→1 同时走；淡完新图搬回 #storySprites、叠层移除、opacity 复位
 *   3. 切到空列表：旧图纯淡出，淡完清空
 *   4. 快速连切：上一段先就地收尾，最终只剩最后一张，不残留旧图/叠层
 *   5. seek / enter 快进：立刻落最终状态，不播过渡、不留定时器
 *   6. 关掉演出过渡（WA2.fade.enabled() === false）：硬切
 *   7. 同一张图只改透明度：就地渐变，不重建 DOM
 *   8. 过渡时长跟着 WA2.fade.ms() 走
 */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const code = fs.readFileSync(path.join(__dirname, "..", "src", "ui", "wt-storyfx.js"), "utf8");

/* ---------- 假 DOM ---------- */
function makeStyle() {
  const s = {};
  Object.defineProperty(s, "cssText", {
    get: function () { return Object.keys(s).map(function (k) { return k + ":" + s[k]; }).join(";"); },
    set: function (v) {
      Object.keys(s).forEach(function (k) { delete s[k]; });
      String(v || "").split(";").forEach(function (kv) {
        const i = kv.indexOf(":");
        if (i < 0) return;
        const k = kv.slice(0, i).trim(), val = kv.slice(i + 1).trim();
        if (k) s[k] = val;
      });
    }
  });
  return s;
}

function El(tag, id) {
  this.tagName = String(tag || "div").toUpperCase();
  this.id = id || "";
  this.style = makeStyle();
  this.children = [];
  this.parentNode = null;
  this.attributes = {};
  this.offsetWidth = 1;
  this.onerror = null;
}
Object.defineProperty(El.prototype, "innerHTML", {
  get: function () { return this.children.map(function (c) { return c.tagName; }).join(""); },
  set: function () {
    this.children.forEach(function (c) { c.parentNode = null; });
    this.children = [];
  }
});
Object.defineProperty(El.prototype, "nextSibling", {
  get: function () {
    if (!this.parentNode) return null;
    const a = this.parentNode.children, i = a.indexOf(this);
    return i >= 0 && i + 1 < a.length ? a[i + 1] : null;
  }
});
Object.defineProperty(El.prototype, "className", {
  get: function () { return this.attributes["class"] || ""; },
  set: function (v) { this.attributes["class"] = String(v); }
});
El.prototype.appendChild = function (c) {
  if (c.parentNode) c.parentNode.removeChild(c);
  c.parentNode = this;
  this.children.push(c);
  return c;
};
El.prototype.insertBefore = function (c, ref) {
  if (c.parentNode) c.parentNode.removeChild(c);
  c.parentNode = this;
  const i = ref ? this.children.indexOf(ref) : -1;
  if (i < 0) this.children.push(c); else this.children.splice(i, 0, c);
  return c;
};
El.prototype.removeChild = function (c) {
  const i = this.children.indexOf(c);
  if (i >= 0) { this.children.splice(i, 1); c.parentNode = null; }
  return c;
};
El.prototype.setAttribute = function (k, v) {
  this.attributes[k] = String(v);
  if (k === "id") this.id = String(v);
  if (k === "src") this.src = String(v);
};
El.prototype.getAttribute = function (k) {
  return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null;
};
El.prototype.removeAttribute = function (k) {
  delete this.attributes[k];
  if (k === "src") this.src = "";
};

/* 页面骨架：stage > gameScreen > [bgLayer, bgLayer2] */
const stage = new El("div", "stage");
const gameScreen = new El("div", "gameScreen");
stage.appendChild(gameScreen);
const bgLayer = new El("div", "bgLayer");
const bgLayer2 = new El("div", "bgLayer2");
gameScreen.appendChild(bgLayer);
gameScreen.appendChild(bgLayer2);
const body = new El("body", "body");
body.classList = {
  _s: {}, add: function (c) { this._s[c] = 1; }, remove: function (c) { delete this._s[c]; },
  toggle: function (c, on) { if (on) this._s[c] = 1; else delete this._s[c]; },
  contains: function (c) { return !!this._s[c]; }
};
body.appendChild(stage);

function walk(el, id, out) {
  if (el.id === id) out.push(el);
  (el.children || []).forEach(function (c) { walk(c, id, out); });
}
const document = {
  body: body,
  createElement: function (tag) { return new El(tag); },
  getElementById: function (id) {
    const out = [];
    walk(body, id, out);
    return out[0] || null;
  }
};

/* ---------- 假定时器 ---------- */
let now = 0, nextTimerId = 1, timers = [];
function later(fn, ms) {
  const id = nextTimerId++;
  timers.push({ id: id, fn: fn, at: now + (ms || 0) });
  return id;
}
function cancel(id) { timers = timers.filter(function (t) { return t.id !== id; }); }
function tick(ms) {
  const end = now + ms;
  for (;;) {
    const due = timers.filter(function (t) { return t.at <= end; })
      .sort(function (a, b) { return (a.at - b.at) || (a.id - b.id); });
    if (!due.length) break;
    const t = due[0];
    timers = timers.filter(function (x) { return x !== t; });
    now = t.at;
    t.fn();
  }
  now = end;
}

/* ---------- 假 WA2 / WA2.fade ---------- */
let fadeOn = true, fadeDur = 240;
const window = {
  WA2: {
    register: function () {},
    fade: {
      enabled: function () { return fadeOn; },
      ms: function () { return fadeDur; },
      crossBg: function () { return false; }
    }
  }
};
const sandbox = {
  window: window,
  document: document,
  console: console,
  setTimeout: later,
  clearTimeout: cancel,
  Array: Array,
  Object: Object,
  String: String,
  Number: Number,
  Math: Math,
  isFinite: isFinite
};
vm.createContext(sandbox);
vm.runInContext(code, sandbox);

const sfx = window.WA2.storyfx;

const fails = [];
function check(name, cond, extra) {
  if (cond) {
    console.log("  ok   " + name);
  } else {
    console.log("  FAIL " + name + (extra !== undefined ? "  " + JSON.stringify(extra) : ""));
    fails.push(name);
  }
}
function gid(id) { return document.getElementById(id); }
function files(node) {
  return node ? node.children.map(function (c) { return (c.getAttribute("data-f") || "").split("/").pop(); }) : null;
}
function order() {
  const fx = gid("storyFx");
  return fx ? fx.children.map(function (c) { return c.id; }).join(",") : "";
}
function near(a, b) { return Math.abs(Number(a) - b) < 1e-6; }

const A = { f: "assets/story/sprite/a.webp", w: 376, h: 695, x: 0, a: 255, l: 0 };
const B = { f: "assets/story/sprite/b.webp", w: 694, h: 713, x: 0, a: 255, l: 0 };
const C = { f: "assets/story/sprite/c.webp", w: 370, h: 720, x: 0, a: 255, l: 0 };

/* ---------- 1：进剧本 + 第一次画 ---------- */
sfx.enter();
check("enter 后 #storyFx 建起来了", !!gid("storyFx"));
check("enter 后层序 = 立绘层, CG", order() === "storySprites,storyCg", order());
check("enter 后立绘层是空的", gid("storySprites").children.length === 0);
check("enter 不留定时器", timers.length === 0, timers.length);

sfx.apply({ sprites: [A] });
const box = gid("storySprites");
const aEl = box.children[0];
check("第一次画直接出现（不建叠层）", !gid("storySpritesNext") && files(box).join(",") === "a.webp", files(box));
check("位置按 800x450 缩放：left=(800-w*0.625)/2", aEl && near(parseFloat(aEl.style.left), (800 - 376 * 0.625) / 2), aEl && aEl.style.left);
check("宽高按 0.625 缩放", aEl && near(parseFloat(aEl.style.width), 376 * 0.625) && near(parseFloat(aEl.style.height), 695 * 0.625),
  aEl && [aEl.style.width, aEl.style.height]);
check("alpha 255 → opacity 1", aEl && near(aEl.style.opacity, 1), aEl && aEl.style.opacity);

/* ---------- 2：换立绘 → 交叉淡化 ---------- */
sfx.apply({ sprites: [B] });
const next = gid("storySpritesNext");
check("换图时旧图仍留在主层", files(box).join(",") === "a.webp", files(box));
check("新图叠一层 #storySpritesNext", !!next && files(next).join(",") === "b.webp", files(next));
check("叠层插在主层和 CG 中间", order() === "storySprites,storySpritesNext,storyCg", order());
check("旧层开始淡出（opacity 0 + 过渡）", box.style.opacity === "0" && box.style.transition === "opacity 240ms linear",
  [box.style.opacity, box.style.transition]);
check("新层开始淡入（opacity 1 + 过渡）", next.style.opacity === "1" && next.style.transition === "opacity 240ms linear",
  [next.style.opacity, next.style.transition]);

tick(240);
check("240ms 还没收尾（留 40ms 缓冲）", !!gid("storySpritesNext"));
tick(40);
check("收尾后主层只剩新图", files(box).join(",") === "b.webp", files(box));
check("收尾后叠层拆掉", !gid("storySpritesNext"));
check("收尾后主层 opacity 复位为 1", box.style.opacity === "1", box.style.opacity);
check("收尾后主层 transition 清空", box.style.transition === "", box.style.transition);
check("收尾后层序恢复", order() === "storySprites,storyCg", order());
check("收尾后定时器清空", timers.length === 0, timers.length);

/* ---------- 3：切到空列表 → 旧图纯淡出 ---------- */
sfx.apply({ sprites: [] });
check("收立绘：旧图还在、开始淡出", files(box).join(",") === "b.webp" && box.style.opacity === "0", [files(box), box.style.opacity]);
check("收立绘不建新叠层", !gid("storySpritesNext"));
tick(280);
check("淡完清空立绘层", box.children.length === 0);
check("淡完 opacity 复位", box.style.opacity === "1", box.style.opacity);
check("淡完不留定时器", timers.length === 0, timers.length);

/* ---------- 4：快速连切 ---------- */
sfx.apply({ sprites: [A] });
check("从空层画 A 直接出现", files(box).join(",") === "a.webp" && !gid("storySpritesNext"));
tick(80);
sfx.apply({ sprites: [B] });
tick(80);
sfx.apply({ sprites: [C] });
check("一帧只留一个叠层", gid("storyFx").children.filter(function (c) { return c.id === "storySpritesNext"; }).length === 1);
check("上一段就地收尾：主层已经是 B", files(box).join(",") === "b.webp", files(box));
check("新一段在淡向 C", files(gid("storySpritesNext")).join(",") === "c.webp", files(gid("storySpritesNext")));
tick(400);
check("连切最终只剩 C", files(box).join(",") === "c.webp", files(box));
check("连切后没有叠层残留", !gid("storySpritesNext"));
check("连切后 opacity 复位", box.style.opacity === "1", box.style.opacity);
check("连切后不留旧定时器", timers.length === 0, timers.length);

/* ---------- 5：seek / enter 快进 ---------- */
sfx.seek([
  { fx: { sprites: [A] } },
  { fx: { sprites: [B] } },
  { fx: { sprites: [C] } }
], 2);
check("seek 到最后一句：立刻是 C", files(box).join(",") === "c.webp", files(box));
check("seek 不建叠层、不播过渡", !gid("storySpritesNext") && box.style.opacity === "1", box.style.opacity);
check("seek 不留定时器", timers.length === 0, timers.length);

sfx.apply({ sprites: [A] });
check("seek 之后正常播一句：从 C 交叉淡到 A", files(box).join(",") === "c.webp" && files(gid("storySpritesNext")).join(",") === "a.webp",
  [files(box), files(gid("storySpritesNext"))]);
tick(400);
check("淡完是 A、无叠层", files(box).join(",") === "a.webp" && !gid("storySpritesNext"), files(box));
sfx.apply({ sprites: [B] });
check("先有个正在淡的 B", !!gid("storySpritesNext"));
sfx.enter();
check("过渡中途 enter：立即清空", box.children.length === 0 && box.style.opacity === "1", [box.children.length, box.style.opacity]);
check("过渡中途 enter：叠层拆掉", !gid("storySpritesNext"));
check("过渡中途 enter：定时器清掉", timers.length === 0, timers.length);

/* ---------- 6：关掉演出过渡 → 硬切 ---------- */
sfx.enter();
sfx.apply({ sprites: [A] });
tick(50);
fadeOn = false;
sfx.apply({ sprites: [B] });
check("关过渡：直接换 B、不建叠层", files(box).join(",") === "b.webp" && !gid("storySpritesNext"), files(box));
check("关过渡：主层 opacity 直接是 1、transition none", box.style.opacity === "1" && box.style.transition === "none",
  [box.style.opacity, box.style.transition]);
tick(1000);
check("关过渡：之后也不被旧定时器改画面", files(box).join(",") === "b.webp" && timers.length === 0, [files(box), timers.length]);
fadeOn = true;

/* ---------- 7：同一张图只改透明度 → 就地渐变 ---------- */
const bEl = box.children[0];
sfx.apply({ sprites: [{ f: B.f, w: B.w, h: B.h, x: 0, a: 128, l: 0 }] });
check("同图改透明度：不重建 DOM", box.children[0] === bEl && !gid("storySpritesNext"));
check("同图改透明度：opacity 128/255", near(bEl.style.opacity, 128 / 255), bEl.style.opacity);
check("同图改透明度：带过渡", bEl.style.transition === "opacity 240ms linear, filter 240ms linear", bEl.style.transition);
check("同图改透明度：主层不动", box.style.opacity === "1", box.style.opacity);
sfx.apply({ sprites: [B] }, true);
check("instant 改回 255：transition none", bEl.style.transition === "none" && near(bEl.style.opacity, 1),
  [bEl.style.transition, bEl.style.opacity]);

/* ---------- 8：时长跟着 WA2.fade.ms() ---------- */
fadeDur = 300;
sfx.apply({ sprites: [C] });
check("时长 300：旧层过渡 300ms", box.style.transition === "opacity 300ms linear", box.style.transition);
check("时长 300：新层过渡 300ms", gid("storySpritesNext").style.transition === "opacity 300ms linear",
  gid("storySpritesNext").style.transition);
tick(279);
check("300ms 时还没收尾", !!gid("storySpritesNext"));
tick(100);
check("340ms 后收尾为 C", files(box).join(",") === "c.webp", files(box));
fadeDur = 240;

/* 收尾：clear() 清干净 */
sfx.clear();
check("clear 后立绘层空、无叠层、无定时器",
  box.children.length === 0 && !gid("storySpritesNext") && timers.length === 0,
  [box.children.length, timers.length]);

/* ---------- 9：电子小说多立绘（fx.cast/hl + meta.cast 的组合） ---------- */
window.__storyMeta = { cast: {
  "甲": { f: A.f, w: A.w, h: A.h }, "乙": { f: B.f, w: B.w, h: B.h }, "丙": { f: C.f, w: C.w, h: C.h }
} };
function byF(f) {
  return box.children.filter(function (c) { return (c.getAttribute("data-f") || "").split("/").pop() === f; })[0];
}
sfx.apply({ sprites: [A], cast: ["甲", "乙"], hl: "甲" }, true);
check("2 人在场：主图 + meta 补上另一位", files(box).join(",") === "a.webp,b.webp", files(box));
check("2 人位置：左 -288 / 右 +288", near(parseFloat(byF("a.webp").style.left), (800 - 376 * 0.625) / 2 - 180) &&
  near(parseFloat(byF("b.webp").style.left), (800 - 694 * 0.625) / 2 + 180),
  [byF("a.webp").style.left, byF("b.webp").style.left]);
check("当前说话者正常、另一位变暗（不改透明度）",
  near(byF("a.webp").style.opacity, 1) && near(byF("b.webp").style.opacity, 1) &&
  !byF("a.webp").style.filter && byF("b.webp").style.filter === "brightness(0.72)",
  [byF("a.webp").style.opacity, byF("a.webp").style.filter, byF("b.webp").style.opacity, byF("b.webp").style.filter]);

const aEl2 = byF("a.webp");
sfx.apply({ sprites: [B], cast: ["甲", "乙"], hl: "乙" }, true);
check("换说话者：同一组人就地换高亮，不重建 DOM", files(box).join(",") === "a.webp,b.webp" && byF("a.webp") === aEl2);
check("换说话者：原高亮变暗、新说话者变亮（亮度换，透明度不动）",
  byF("a.webp").style.filter === "brightness(0.72)" && byF("b.webp").style.filter === "" &&
  near(byF("a.webp").style.opacity, 1) && near(byF("b.webp").style.opacity, 1),
  [byF("a.webp").style.filter, byF("b.webp").style.filter]);

sfx.apply({ sprites: [B], cast: ["甲", "乙", "丙"], hl: "乙" }, true);
check("3 人在场：三张都出来", files(box).join(",") === "a.webp,b.webp,c.webp", files(box));
check("3 人位置：左 -384 / 中 0 / 右 +384", near(parseFloat(byF("a.webp").style.left), (800 - 376 * 0.625) / 2 - 240) &&
  near(parseFloat(byF("b.webp").style.left), (800 - 694 * 0.625) / 2) &&
  near(parseFloat(byF("c.webp").style.left), (800 - 370 * 0.625) / 2 + 240),
  [byF("a.webp").style.left, byF("b.webp").style.left, byF("c.webp").style.left]);
check("3 人：只有说话者亮（其余只压暗、仍不透明）",
  byF("a.webp").style.filter === "brightness(0.72)" && !byF("b.webp").style.filter &&
  byF("c.webp").style.filter === "brightness(0.72)" &&
  near(byF("a.webp").style.opacity, 1) && near(byF("b.webp").style.opacity, 1) && near(byF("c.webp").style.opacity, 1));

sfx.apply({ sprites: [{ f: A.f, w: A.w, h: A.h, x: -100, a: 255 }, { f: B.f, w: B.w, h: B.h, x: 100, a: 200 }],
  cast: ["甲", "乙"], hl: "乙" }, true);
check("面板手动加了两张：按原样用（不自动补）", files(box).join(",") === "a.webp,b.webp" && near(byF("b.webp").style.opacity, 200 / 255),
  [files(box), byF("b.webp").style.opacity]);

sfx.apply({ sprites: [], cast: ["甲", "乙"], hl: "甲" }, true);
check("覆盖清空了 sprites：整层清空（不自动补）", box.children.length === 0, box.children.length);

window.__storyMeta = {};
sfx.apply({ sprites: [A], cast: ["甲", "乙"], hl: "乙" }, true);
check("meta 缺失时退回单张，不崩", box.children.length === 1 && files(box).join(",") === "a.webp", files(box));

window.__storyMeta = { cast: { "甲": { f: A.f, w: A.w, h: A.h }, "乙": { f: B.f, w: B.w, h: B.h } } };
sfx.seek([{ fx: { sprites: [A], cast: ["甲", "乙"], hl: "甲" } }], 0);
check("seek 快进也带上 cast/hl（立刻两张）", files(box).join(",") === "a.webp,b.webp" && !gid("storySpritesNext"), files(box));

console.log();
if (fails.length) {
  console.log("失败 " + fails.length + " 项：" + fails.join(" / "));
  process.exit(1);
}
console.log("全部通过");
