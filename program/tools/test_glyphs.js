/* wt-glyphs.js 的布局自测（纯 Node，不需要浏览器 / 不需要图集）。
 *
 * 跑法：
 *   cd program
 *   node tools/test_glyphs.js
 *
 * 验的是逐字拼字的**折行/宽度/步进**和 sub_render.render_block 一致：
 *   1. 每字步进 28px、行高 32px、行宽 = 字数*28 + 4（2px 描边两边）
 *   2. 每行默认 20 个全角字；超过就折行
 *   3. 传 maxW 时 len*28 > maxW 也折行（和 Python 端同一个判据）
 *   4. tight 模式下 ASCII 步进 16px，中文仍是 28px
 *   5. 换行符、空文本
 *   6. 对外出口存在（__glyphImage / __glyphReady / WA2.glyphs）
 */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const code = fs.readFileSync(path.join(__dirname, "..", "src", "ui", "wt-glyphs.js"), "utf8");
const sandbox = {
  window: { WA2: { register: function () {} }, util: {} },
  document: {
    createElement: function () { return { getContext: function () { return null; } }; },
    getElementById: function () { return null; },
    addEventListener: function () {}
  },
  fetch: function () { return Promise.reject(new Error("no server in test")); },
  Image: function () { this.onload = null; this.onerror = null; },
  console: { log: console.log, warn: function () {}, error: console.error },
  Promise: Promise, parseInt: parseInt, Math: Math, String: String,
  JSON: JSON, setInterval: setInterval, clearInterval: clearInterval, setTimeout: setTimeout
};
vm.createContext(sandbox);
vm.runInContext(code, sandbox);

const L = sandbox.window.__glyphLayout;
const fails = [];
function check(name, cond, extra) {
  if (cond) console.log("  ok   " + name);
  else {
    console.log("  FAIL " + name + (extra !== undefined ? "  " + JSON.stringify(extra) : ""));
    fails.push(name);
  }
}

/* 1. 基本尺寸 */
let r = L("abc", { perLine: 20 });
check("3 个字 = 1 行", r.lines.length === 1, r);
check("宽度 = 3*28+4", r.width === 88, r.width);
check("高度 = 32", r.height === 32, r.height);
check("行宽同样带 4px 描边余量", r.lines[0].width === 88, r.lines[0]);

/* 2. 默认 20 字折行 */
r = L("一二三四五六七八九十一二三四五六七八九十多出来的五个字", {});
check("超过 20 字折成 2 行", r.lines.length === 2, r.lines.map(x => x.text.length));
check("第一行 20 字", r.lines[0].text.length === 20, r.lines[0].text.length);
check("宽度按最长行（20 字）", r.width === 564, r.width);
check("高度按 2 行 = 64", r.height === 64, r.height);

/* 3. maxW 折行（和 Python 的 len(cur)*28 > maxw 同判据） */
r = L("一二三四五六七八九十", { maxW: 200 });
check("maxW=200：8 字就折", r.lines[0].text.length === 8, r.lines.map(x => x.text.length));
check("maxW 折行后宽度 = 8*28+4", r.width === 228, r.width);

/* 4. tight：ASCII 16px，中文 28px */
r = L("AB漢", { tight: true });
check("tight 步进 = 16+16+28", r.width === 64, r.width);
r = L("AB漢", { tight: false });
check("非 tight 步进 = 28*3", r.width === 88, r.width);

/* 5. 换行符 / 空文本 */
r = L("甲\n乙", {});
check("换行符分两行", r.lines.length === 2, r.lines.map(x => x.text));
check("两行高 64", r.height === 64, r.height);
r = L("", {});
check("空文本按一个空格", r.lines.length === 1 && r.lines[0].text === " ", r.lines);

/* 6. 对外出口 */
check("有 __glyphImage", typeof sandbox.window.__glyphImage === "function");
check("有 __glyphReady", !!sandbox.window.__glyphReady && typeof sandbox.window.__glyphReady.then === "function");
check("有 WA2.glyphs.image", !!(sandbox.window.WA2.glyphs && sandbox.window.WA2.glyphs.image));

console.log();
if (fails.length) {
  console.log("失败 " + fails.length + " 项：" + fails.join(" / "));
  process.exit(1);
}
console.log("全部通过");
