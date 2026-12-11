/* wt-lang.js —— 对话框 / 回想文本的「中文 / 日文」显示开关
 *
 * 设置存在 prefs.textLang（zh|ja），入口在标题栏「环境设置 → 文本语言」。
 * 切到日文：对话框和回想优先显示存档里的日语原文（m.ja）；没有原文的句子
 * （旁白、玩家发言、老存档没存 ja）继续显示中文，不会空着。
 * 语音永远按日语原文合成，不受这个开关影响。
 *
 * 依赖：wt-core.js（WA2 命名空间）先加载；config.js 的 App.getPrefs 晚到也没关系，
 *       这里自己兜底读 localStorage，并在 app:ready / app:prefs 后同步一次。
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var KEY = "textLang";
  var last = "zh";

  function readRaw() {
    try {
      if (window.App && window.App.getPrefs) {
        var p = window.App.getPrefs();
        if (p && typeof p === "object" && p[KEY] !== undefined) return p[KEY];
      }
    } catch (e) {}
    try {
      var raw = localStorage.getItem("app_prefs");
      if (raw) {
        var d = JSON.parse(raw);
        if (d && d[KEY] !== undefined) return d[KEY];
      }
    } catch (e) {}
    return "";
  }

  function get() {
    return readRaw() === "ja" ? "ja" : "zh";
  }

  function applyAttr() {
    try { document.documentElement.setAttribute("data-text-lang", get()); } catch (e) {}
  }

  /* 选一句该显示哪种文字：ja 模式且有日语原文才用日文 */
  function pick(zh, ja) {
    if (get() === "ja") {
      var j = String(ja || "").trim();
      if (j) return j;
    }
    return String(zh || "");
  }

  function isJa() { return get() === "ja"; }

  /* 切换后：重画当前对话框最后一句 + 重建回想（两边同时换语言） */
  function refresh() {
    applyAttr();
    try {
      if (WA2.chat && WA2.chat.redrawCurrent) WA2.chat.redrawCurrent();
    } catch (e) {}
    try {
      if (WA2.backlog && WA2.backlog.rebuildBacklog) WA2.backlog.rebuildBacklog();
    } catch (e) {}
    try {
      if (WA2.replay && WA2.replay.isActive && WA2.replay.isActive() &&
          WA2.replay.redrawCurrent) WA2.replay.redrawCurrent();
    } catch (e) {}
  }

  function set(lang) {
    lang = lang === "ja" ? "ja" : "zh";
    try {
      if (window.App && window.App.setPref) window.App.setPref(KEY, lang);
      else {
        var raw = localStorage.getItem("app_prefs");
        var p = raw ? (JSON.parse(raw) || {}) : {};
        p[KEY] = lang;
        localStorage.setItem("app_prefs", JSON.stringify(p));
        fetch("/api/prefs", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(p)
        }).catch(function () {});
      }
    } catch (e) {}
    last = lang;
    refresh();
    try {
      if (window.__toast) window.__toast("文本语言：" + (lang === "ja" ? "日文（原文）" : "中文"), 1600);
    } catch (e) {}
    try { if (window.__dbg) window.__dbg("LANG", lang); } catch (e) {}
  }

  /* 设置异步就绪（config.js 的 App / app:prefs）后同步一次，避免用旧值渲染 */
  function syncFromPrefs() {
    var cur = get();
    if (cur !== last) {
      last = cur;
      refresh();
    } else {
      applyAttr();
    }
  }

  last = get();
  applyAttr();
  window.addEventListener("app:ready", syncFromPrefs);
  window.addEventListener("app:prefs", function () {
    var cur = get();
    if (cur !== last) {
      last = cur;
      refresh();
    }
  });

  WA2.lang = { get: get, set: set, pick: pick, isJa: isJa, refresh: refresh, sync: syncFromPrefs };
  WA2.register("lang", WA2.lang);
})();
