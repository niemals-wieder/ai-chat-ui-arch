/* wt-replay.js 的自测（纯 Node，不开界面、不连后端）。
 *
 * 跑法：
 *   cd program
 *   node tools/test_replay.js
 *
 * 验的是（剧情重演，2026-12-02）：
 *   1. 模块挂载、初始不激活、start/stop 状态与 perf 状态
 *   2. 从第 N 条开始：日语原文/中文/情绪/背景/服装/BGM 都带进 renderLine
 *   3. 玩家行用 showReply 显示、不走 renderLine
 *   4. 旁白按 narr 交给 renderLine
 *   5. 回看**不写 history**（前后 JSON 一致）
 *   6. 自动播放：一句句往下，播到末尾自动结束
 *   7. 快进：mute + instant，快速到末尾
 *   8. 语音预热：启动后按顺序请求 /api/tts；stop 之后不再请求
 *   9. 工具栏 ▶ / ff 在重演中接管；Esc 退出
 *  10. 退出后 msgText / 背景 / 立绘 / BGM 都还原成进入前的状态
 */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const code = fs.readFileSync(path.join(__dirname, "..", "src", "ui", "wt-replay.js"), "utf8");

/* ---------- 假 DOM ---------- */
function fakeClassList() {
  const s = {};
  return {
    add: function (c) { s[c] = 1; },
    remove: function (c) { delete s[c]; },
    contains: function (c) { return !!s[c]; },
    toggle: function (c, on) {
      if (on === undefined) on = !s[c];
      if (on) s[c] = 1; else delete s[c];
      return !!on;
    }
  };
}
function fakeEl(id) {
  return { id: id, innerHTML: "", className: "", textContent: "", style: {}, classList: fakeClassList() };
}

const els = {
  msgText: fakeEl("msgText"),
  namePlate: fakeEl("namePlate"),
  gameScreen: fakeEl("gameScreen")
};
els.msgText.innerHTML = '<img id="old-line">';
els.msgText.className = "gdi";
els.namePlate.innerHTML = "和纱";

const handlers = {};
const calls = [];
const fetchUrls = [];
const body = { dataset: { bg: "bg_final" }, classList: fakeClassList() };

const sandbox = {
  window: {
    WA2: {
      register: function () {},
      util: { hasKana: function (s) { return /[\u3040-\u30ff]/.test(String(s || "")); } },
      state: { outfit: "outfit_final", items: ["尾巴"], collar: true },
      audio: { current: "bgm_final" },
      voice: {
        stopSpeak: function () { calls.push(["stopSpeak"]); },
        setEmotion: function (e) { calls.push(["setEmotion", e]); }
      },
      text: { stopReveal: function () { calls.push(["stopReveal"]); }, nextPage: function () { return false; } },
      perf: {
        begin: function (k) { calls.push(["perfBegin", k]); },
        end: function (k) { calls.push(["perfEnd", k]); }
      },
      chat: {
        isBusy: function () { return false; },
        renderLine: function (d, o) { calls.push(["renderLine", d, o]); return Promise.resolve(true); },
        restorePendingState: function (s) { calls.push(["restorePendingState", s]); return true; },
        setPendingAction: function (a, t) {
          calls.push(["setPendingAction", a, t]);
          sandbox.window.__lastAction = a;
          sandbox.window.__lastThinking = t;
          return true;
        }
      }
    },
    emoOf: function () { return "calm"; },
    __toast: function (m) { calls.push(["toast", m]); },
    toggleBacklog: function () {},
    showReply: function (t) { calls.push(["showReply", t]); },
    gdiRenderName: function (name, el) { calls.push(["gdiRenderName", name]); if (el) el.textContent = name; },
    renderThinking: function (opt) { calls.push(["renderThinking", opt]); },
    stopReveal: function () { calls.push(["stopReveal"]); },
    setBg: function (n) { calls.push(["setBg", n]); },
    setBgm: function (n) { calls.push(["setBgm", n]); },
    setSpriteByScene: function (s, e, f, o) { calls.push(["setSpriteByScene", s, e, f, o]); },
    __history: []
  },
  document: {
    body: body,
    getElementById: function (id) { return els[id] || null; },
    querySelector: function () { return null; },
    addEventListener: function (type, fn) { handlers[type] = fn; }
  },
  fetch: function (url) { fetchUrls.push(String(url)); return Promise.resolve({ ok: true }); },
  setTimeout: setTimeout,
  clearTimeout: clearTimeout,
  setInterval: setInterval,
  clearInterval: clearInterval,
  Promise: Promise,
  console: console,
  encodeURIComponent: encodeURIComponent,
  parseInt: parseInt,
  isNaN: isNaN,
  Math: Math,
  Date: Date,
  JSON: JSON,
  String: String,
  typing: false
};
vm.createContext(sandbox);
vm.runInContext(code, sandbox);

const R = sandbox.window.WA2.replay;
const hist = sandbox.window.__history;
hist.push(
  { role: "user", content: "去学校吧" },
  { role: "assistant", content: "学校？いま？", zh: "学校？现在？", emo: "calm",
    speaker: "和纱", cid: "kazusa", ja: "学校？いま？", bg: "bg_school", outfit: "校服",
    bgm: "school", hs: 0, act: "（她放下手里的书）" },
  { role: "user", content: "（我点头）嗯" },
  { role: "assistant", content: "…", zh: "（她沉默了一会儿）", emo: "calm", narr: true,
    bg: "bg_school", outfit: "校服", bgm: "school", hs: 0 },
  { role: "assistant", content: "ごめん", zh: "对不起", emo: "哭腔", speaker: "和纱",
    cid: "kazusa", ja: "ごめん", bg: "bg_room", outfit: "私服", bgm: "sad", hs: 1 },
  { role: "user", content: "没事" }
);

let checks = 0;
const fails = [];
function check(name, cond, extra) {
  checks++;
  if (cond) console.log("  ok   " + name);
  else {
    console.log("  FAIL " + name + (extra !== undefined ? "  " + JSON.stringify(extra) : ""));
    fails.push(name);
  }
}
const sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };

(async function () {
  /* ---------- 1. 模块与初始状态 ---------- */
  check("模块挂载 WA2.replay", !!R && typeof R.start === "function");
  check("初始不激活", R.isActive() === false);
  check("count 等于历史条数", R.count() === hist.length, R.count());

  /* ---------- 2. 从第 1 条开始 ---------- */
  const before = JSON.stringify(hist);
  calls.length = 0;
  check("start(1) 返回 true", R.start(1) === true);
  check("已激活且定位到第 1 条", R.isActive() && R.index() === 1, R.state());
  check("perf 进入 REPLAYING", calls.some(function (c) { return c[0] === "perfBegin" && c[1] === "REPLAYING"; }));
  check("body 有 replayOn", body.classList.contains("replayOn"));
  check("不弹额外操作提示（自动/快进只用工具栏既有按钮）",
        !calls.some(function (c) { return c[0] === "toast" && /重演中/.test(c[1] || ""); }), calls);

  const rl = calls.filter(function (c) { return c[0] === "renderLine"; });
  check("第一句调了 renderLine 一次", rl.length === 1, rl.length);
  const d0 = rl[0][1];
  check("日语原文作 reply/ja", d0.reply === "学校？いま？" && d0.ja === "学校？いま？", d0);
  check("中文作 reply_zh", d0.reply_zh === "学校？现在？", d0);
  check("带上背景/服装/BGM", d0.bg === "bg_school" && d0.outfit === "校服" && d0.bgm === "school", d0);
  check("情绪带上", d0.emotion === "calm", d0);
  check("动作描写带上（重演要还原左上角动作条）", d0.action_zh === "（她放下手里的书）", d0.action_zh);
  check("replay 选项为真", rl[0][2].replay === true);
  check("history 没被改写", JSON.stringify(hist) === before);

  /* ---------- 3. 玩家行 ---------- */
  calls.length = 0;
  R.advance();
  check("玩家行也用「」包起来（和角色台词同一格式）",
        calls.some(function (c) { return c[0] === "showReply" && c[1] === "「（我点头）嗯」"; }), calls);
  check("玩家行不再写「你：」前缀",
        !calls.some(function (c) { return c[0] === "showReply" && String(c[1] || "").indexOf("你：") >= 0; }), calls);
  check("名字牌在左上角写「你」", els.namePlate.textContent === "你", els.namePlate.textContent);
  check("玩家消息里的（动作）放到动作文本区（去括号）",
        sandbox.window.__lastAction === "我点头", sandbox.window.__lastAction);
  check("动作区按「不加括号」渲染", calls.some(function (c) {
    return c[0] === "renderThinking" && c[1] && c[1].noParen === true;
  }), calls);
  check("玩家行不调 renderLine", !calls.some(function (c) { return c[0] === "renderLine"; }));
  check("索引推进到 2", R.index() === 2);

  /* ---------- 4. 旁白 ---------- */
  calls.length = 0;
  R.advance();
  const rl2 = calls.filter(function (c) { return c[0] === "renderLine"; });
  check("旁白走 renderLine", rl2.length === 1, rl2.length);
  check("旁白 line_type=narr", rl2[0] && rl2[0][1].line_type === "narr", rl2[0] && rl2[0][1]);

  /* ---------- 5. 中途退出还原 ---------- */
  calls.length = 0;
  R.stop();
  check("stop 后不激活", R.isActive() === false);
  check("perf 退出 REPLAYING", calls.some(function (c) { return c[0] === "perfEnd" && c[1] === "REPLAYING"; }));
  check("msgText 还原成进入前", els.msgText.innerHTML === '<img id="old-line">', els.msgText.innerHTML);
  check("名字牌还原", els.namePlate.innerHTML === "和纱", els.namePlate.innerHTML);
  check("背景还原（setBg）", calls.some(function (c) { return c[0] === "setBg" && c[1] === "bg_final"; }));
  check("立绘按原状态重画", calls.some(function (c) { return c[0] === "setSpriteByScene" && c[1] === "bg_final"; }));
  check("BGM 还原", calls.some(function (c) { return c[0] === "setBgm" && c[1] === "bgm_final"; }));
  check("body 去掉 replayOn", body.classList.contains("replayOn") === false);
  check("全局演出量交回 wt-chat 还原", calls.some(function (c) { return c[0] === "restorePendingState"; }));

  /* ---------- 6. 自动播放 ---------- */
  check("默认每句播完停 1 秒", R.config.gapMs === 1000, R.config.gapMs);
  R.config.gapMs = 5;
  R.config.ffMs = 1;
  calls.length = 0;
  R.start(1);
  R.setAuto(true);
  check("自动模式开启", R.state().auto === true);
  await sleep(800);
  check("自动播到末尾并结束", R.isActive() === false, R.state());
  check("有「重演结束」提示", calls.some(function (c) { return c[0] === "toast" && /重演结束/.test(c[1] || ""); }));

  /* ---------- 7. 快进 ---------- */
  calls.length = 0;
  R.start(1);
  R.setFF(true);
  check("快进模式开启", R.state().ff === true);
  await sleep(150);
  check("快进到末尾并结束", R.isActive() === false, R.state());
  const ffCalls = calls.filter(function (c) { return c[0] === "renderLine"; });
  const muted = ffCalls.filter(function (c) { return c[2] && c[2].mute === true; });
  check("快进时后续句子 mute + instant",
        muted.length > 0 && muted.every(function (c) { return c[2].instant === true; }), muted.slice(0, 2));

  /* ---------- 8. 语音预热 ---------- */
  /* 2026-12-03：预热改成「当前句先排进 TTS 队列，再延迟预热后面几小句」，
     所以这里要等过延迟窗口才看得到请求。
     2026-12-04：延迟 600→1200ms、只预后面 1 句（预太多会和当前句抢合成锁），窗口跟着放宽。 */
  fetchUrls.length = 0;
  R.start(1);
  await sleep(1600);
  const pre = fetchUrls.filter(function (u) { return /\/api\/tts/.test(u); });
  check("预热请求了语音", pre.length > 0, fetchUrls.length);
  check("预热请求带日语原文", pre.some(function (u) { return /speak_ja=/.test(u) && /lang=ja/.test(u); }), pre[0]);
  R.stop();
  const frozen = fetchUrls.length;
  await sleep(40);
  check("stop 之后不再预热", fetchUrls.length === frozen, [frozen, fetchUrls.length]);

  /* ---------- 9. 工具栏接管 / Esc ---------- */
  calls.length = 0;
  R.start(1);
  const click = function (act) {
    const tb = { dataset: { act: act } };
    const ev = { target: { closest: function () { return tb; } },
                 preventDefault: function () {}, stopImmediatePropagation: function () {} };
    handlers.click(ev);
  };
  click("play");
  check("点 ▶ 开自动", R.state().auto === true);
  click("play");
  check("再点 ▶ 关自动", R.state().auto === false);
  click("ff");
  check("点 ff 开快进", R.state().ff === true);
  click("ff");
  check("再点 ff 关快进", R.state().ff === false);
  R.stop();
  R.start(1);
  handlers.keydown({ key: "Escape", preventDefault: function () {}, stopImmediatePropagation: function () {} });
  check("Esc 退出重演", R.isActive() === false);

  /* ---------- 9.5 纯（动作）玩家消息：直接显示、不显示名字 ---------- */
  R.stop();
  sandbox.window.__history.length = 0;
  sandbox.window.__history.push({ role: "user", content: "（我推开门）" });
  sandbox.window.__history.push({ role: "assistant", zh: "「……」", emo: "calm" });
  calls.length = 0;
  R.config.prefetch = false;
  check("纯动作玩家行能开始", R.start(0) === true);
  await sleep(150);
  check("纯动作消息显示在对话框（去括号、不包「」）",
        calls.some(function (c) { return c[0] === "showReply" && c[1] === "我推开门"; }), calls);
  check("纯动作消息不进左上角动作文本区",
        calls.every(function (c) { return !(c[0] === "setPendingAction" && c[1] === "我推开门"); }) &&
        calls.some(function (c) { return c[0] === "setPendingAction" && c[1] === ""; }), calls);
  check("纯动作消息不显示名字牌",
        els.namePlate.style.visibility === "hidden" && els.namePlate.textContent === "");
  R.stop();

  /* ---------- 10. 空历史 / 重复 start ---------- */
  R.stop();
  const saved = sandbox.window.__history;
  sandbox.window.__history = [];
  check("空历史不能开始", R.start(0) === false);
  sandbox.window.__history = saved;
  check("能重新开始", R.start(0) === true);
  check("重演中重复 start 返回 false", R.start(1) === false);
  R.stop();
  check("state() 字段齐全", (function () {
    const s = R.state();
    return s && typeof s.active === "boolean" && typeof s.index === "number" &&
           typeof s.count === "number" && typeof s.auto === "boolean" && typeof s.ff === "boolean";
  })());

  console.log();
  if (fails.length) {
    console.log("失败 " + fails.length + " 项：" + fails.join(" / "));
    process.exit(1);
  }
  console.log("全部通过（" + checks + " 项）");
})().catch(function (e) {
  console.log("FAIL 运行异常：" + (e && e.stack || e));
  process.exit(1);
});
