/* wt-update.js —— 启动时检查新版本，标题栏弹一条通知
 *
 * 两种模式（后端 /api/update 的 `auto` 决定）：
 *   auto=true  源码安装（git clone / 解压的源码包）→ 点一下**自己更新**
 *   auto=false 打包版 exe（代码冻在 exe 里）      → 点一下**打开下载页**，没法原地更新
 *               （打包版不能自动更新是硬限制；没换新包之前每次启动都会再提醒，
 *                想安静就右键这条提示「忽略这个版本」）
 *
 * 提醒策略在后端（api_update.py）：`webview.start(private_mode=True)` 每次启动都是
 * 全新的 WebView2 数据目录，localStorage 存不住 —— 「看过没有」记在数据根的
 * update_seen.json。前端只在 `should_show` 为真时插 chip；菜单「检查更新」用
 * `?force=1` 绕过策略。
 *
 * 流程：
 *   1. GET /api/update  → 有新版且该提示 → 往 #menuBar 插一条 chip
 *   2. 点 chip → auto：POST /api/update/apply；否则打开 url（**不写 ack**，
 *      下次启动还会提醒）；右键 chip = 忽略这个版本（写 ack，不再提醒）
 *   3. 轮询 GET /api/update/status，chip 上显示「正在更新 42% · 覆盖代码与文档」
 *   4. 成功：「已更新到 x.y · 关掉重开生效」；失败：退回「点此打开下载页」
 *
 * 探针：window.__checkUpdate() 检查；window.__autoUpdate() 直接更新；window.WA2.update.state 看状态
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var state = {
    checked: false, newer: false, latest: "", current: "", url: "", error: "",
    auto: false, mode: "", portable: false, hint: "", shouldShow: false,
    updating: false, percent: 0, message: "", done: false, failed: false,
    notes: "", beforeVersion: ""
  };
  var timer = null;

  function chip() {
    return document.getElementById("updateNoti");
  }

  function ensureChip() {
    var bar = document.getElementById("menuBar");
    if (!bar) return null;
    var el = chip();
    if (el) return el;
    el = document.createElement("div");
    el.id = "updateNoti";
    el.className = "upd";
    el.style.display = "none";
    el.addEventListener("click", function (e) {
      e.stopPropagation();
      if (state.updating) return;
      /* 源码安装且还没更新过：直接一键更新 */
      if (state.auto && !state.done && !state.failed) { startUpdate(); return; }
      /* 打包版 / 更新失败 / 已经更新过：打开下载页 */
      if (!state.url) return;
      openPage();
    });
    /* 右键 = 忽略这个版本（唯一会写 ack 的地方；点开下载页本身不写，
       不然「点了但没下载」下次启动就不再提醒了） */
    el.addEventListener("contextmenu", function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (state.updating || state.done || !state.latest) return;
      ack();
      state.shouldShow = false;
      el.classList.add("done");
      el.title = "已忽略 " + state.latest + " 的更新提示";
      setText("已忽略 " + state.latest + " 的更新提示");
      setTimeout(function () {
        if (!state.updating && !state.done && el.parentNode) el.style.display = "none";
      }, 3000);
    });
    var firstBtn = bar.querySelector(".mbWinBtn");
    if (firstBtn) bar.insertBefore(el, firstBtn); else bar.appendChild(el);
    return el;
  }

  function setText(t) {
    var el = ensureChip();
    if (!el) return;
    el.textContent = t;
    el.style.display = "";
  }

  function label(info) {
    if (info.auto) return "发现新版本 " + info.latest + " · 点此一键更新";
    return "发现新版本 " + info.latest + "（当前 " + (info.current || "") + "）· 点此打开下载页";
  }

  function show(info) {
    state.newer = true;
    state.latest = info.latest || "";
    state.current = info.current || "";
    state.url = info.url || "";
    state.auto = !!info.auto;
    state.mode = info.mode || "";
    state.portable = !!info.portable;
    state.hint = info.hint || "";
    state.notes = info.notes || "";
    state.shouldShow = true;
    var el = ensureChip();
    if (el) {
      el.classList.remove("done");
      el.title = !state.auto
        ? "打包版没法原地更新：点此打开下载页（下次启动还会提醒）；右键忽略这个版本"
        : (state.portable
            ? "打包版：点一下自动下载新版本，退出后替换文件并重启"
            : "发现新版本，点击直接更新");
    }
    setText(label(info));
  }

  /* 打开下载页：用 fetch 而不是 location.href —— 后者会把整个界面导航到一个 JSON 页面上。
     这里**故意不写 ack**：没真换上新的 exe 之前，下次启动还要继续提醒。 */
  function openPage() {
    var el = ensureChip();
    if (el) { el.classList.add("done"); el.title = "已打开下载页（下次启动仍会提醒；右键可忽略这个版本）"; }
    setText("已打开下载页 · 解压后替换整个文件夹（下次启动还会提醒）");
    fetch("/api/open_url?url=" + encodeURIComponent(state.url), { cache: "no-store" })
      .catch(function () {});
  }

  function ack() {
    fetch("/api/update/ack", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      body: JSON.stringify({ version: state.latest })
    }).catch(function () {});
  }

  function flash(text) {
    setText(text);
    var el = chip();
    if (el) el.classList.add("done");
    setTimeout(function () {
      var e2 = chip();
      if (e2 && !state.updating && !state.done) e2.style.display = "none";
    }, 4000);
  }

  function startUpdate() {
    state.updating = true;
    state.failed = false;
    state.beforeVersion = state.current || "";
    setText("正在更新… 0%");
    fetch("/api/update/apply", { method: "POST", cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || d.ok === false) {
          fail((d && d.error) || "启动更新失败");
          return;
        }
        poll();
      })
      .catch(function (e) { fail(String(e)); });
  }

  function poll() {
    if (timer) clearTimeout(timer);
    fetch("/api/update/status", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var p = (d && d.progress) || {};
        state.percent = p.percent || 0;
        state.message = p.message || "";
        if (p.ok === true) {
          state.updating = false;
          state.done = true;
          if (p.uptodate) {
            /* 本地就是最新（比如作者本机有未推送提交）：没动任何文件 */
            setText(p.message || "已是最新版本");
            var el3 = chip();
            if (el3) { el3.classList.add("done"); el3.title = "没有需要更新的内容"; }
            return;
          }
          var newV = p.version || state.latest;
          if (state.portable) {
            /* 打包版：新包下好就退出，交给批处理替换并自动重开 */
            setText("新版本已就绪，正在退出并替换文件…");
            var el2 = chip();
            if (el2) { el2.classList.add("done"); el2.title = "正在退出并替换文件，稍后会自动重开"; }
            return;
          }
          setText("已更新到 " + newV + " · 关掉窗口重开生效");
          var el = chip();
          if (el) { el.classList.add("done"); el.title = "更新完成，请重新启动程序"; }
          /* 弹窗显示这次安装的更新日志（跨多个版本就一起显示） */
          showChangelog(state.beforeVersion || state.current, newV);
          return;
        }
        if (p.ok === false) {
          fail(p.error || "更新失败");
          return;
        }
        setText("正在更新… " + state.percent + "%" +
                (state.message ? " · " + state.message : ""));
        timer = setTimeout(poll, 700);
      })
      .catch(function (e) { fail(String(e)); });
  }

  function fail(msg) {
    state.updating = false;
    state.failed = true;
    state.error = msg;
    /* 打包版没有「一键更新」这条路，失败文案直接说下载页 */
    setText(state.portable || !state.auto ? "发现新版本 " + (state.latest || "") + " · 点此打开下载页"
                                          : "更新失败 —— 点此打开下载页");
    var el = chip();
    if (el) el.title = String(msg).slice(0, 200);
  }

  function check(force) {
    var url = "/api/update" + (force ? "?force=1" : "");
    return fetch(url, { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        state.checked = true;
        if (!d) return state;
        if (d.error) state.error = d.error;
        state.current = d.current || "";
        state.auto = !!d.auto;
        state.mode = d.mode || "";
        state.portable = !!d.portable;
        state.hint = d.hint || "";
        state.notes = d.notes || "";
        if (!d.newer) {
          if (force) flash("已是最新版本 " + (d.current || ""));
          return state;
        }
        /* 提示过就不再烦（后端记住的）；手动检查 force 时照弹 */
        if (!force && d.should_show === false) return state;
        show(d);
        return state;
      })
      .catch(function (e) { state.checked = true; state.error = String(e); return state; });
  }

  /* ---------- 更新完成弹窗：显示本次安装的更新日志（可多份） ---------- */
  function closeLogModal() {
    var m = document.getElementById("updLogModal");
    if (m && m.parentNode) m.parentNode.removeChild(m);
  }

  function openLogModal(title, text) {
    closeLogModal();
    var mask = document.createElement("div");
    mask.id = "updLogModal";
    mask.style.cssText = "position:fixed;inset:0;z-index:99998;background:rgba(0,0,0,.62);" +
      "display:flex;align-items:center;justify-content:center;padding:24px;";
    var box = document.createElement("div");
    box.style.cssText = "width:min(760px,92vw);max-height:82vh;display:flex;flex-direction:column;" +
      "background:#0d2436;border:1px solid rgba(120,200,255,.45);border-radius:8px;" +
      "box-shadow:0 12px 40px rgba(0,0,0,.6);color:#e8f4ff;" +
      "font:14px/1.55 'Microsoft YaHei',sans-serif;";
    var bar = document.createElement("div");
    bar.style.cssText = "display:flex;align-items:center;gap:12px;padding:12px 16px;" +
      "border-bottom:1px solid rgba(120,200,255,.25);";
    var h = document.createElement("div");
    h.textContent = title;
    h.style.cssText = "flex:1;font-size:16px;color:#ffd24a;";
    var btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = "关闭";
    btn.style.cssText = "padding:4px 14px;border-radius:4px;border:1px solid rgba(120,200,255,.5);" +
      "background:rgba(255,255,255,.08);color:#e8f4ff;cursor:pointer;font:13px 'Microsoft YaHei';";
    btn.addEventListener("click", closeLogModal);
    bar.appendChild(h);
    bar.appendChild(btn);
    var pre = document.createElement("pre");
    pre.textContent = text || "（没有找到对应的更新日志）";
    pre.style.cssText = "margin:0;padding:14px 18px;overflow:auto;flex:1;white-space:pre-wrap;" +
      "word-break:break-word;font:13px/1.6 'Microsoft YaHei',monospace;color:#d8e8f5;";
    box.appendChild(bar);
    box.appendChild(pre);
    mask.appendChild(box);
    mask.addEventListener("click", function (e) { if (e.target === mask) closeLogModal(); });
    document.body.appendChild(mask);
    var esc = function (e) {
      if (e.key === "Escape") { closeLogModal(); document.removeEventListener("keydown", esc); }
    };
    document.addEventListener("keydown", esc);
  }

  /* 更新成功后：取 from→to 之间安装的所有更新日志，一次全部显示 */
  function showChangelog(fromV, toV) {
    var q = "/api/update/changelog?from=" + encodeURIComponent(fromV || "") +
            "&to=" + encodeURIComponent(toV || "");
    fetch(q, { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var es = (d && d.entries) || [];
        var parts = [];
        if (es.length) {
          es.forEach(function (e) {
            parts.push("===== " + e.title + "（" + e.date + "） =====\n\n" + String(e.text || "").trim());
          });
        } else if (state.notes) {
          parts.push("版本说明：\n\n" + state.notes);
        }
        openLogModal("更新完成：" + (fromV || "?") + " → " + (toV || state.latest || ""),
                     parts.join("\n\n"));
      })
      .catch(function (e) {
        openLogModal("更新完成：" + (toV || ""),
                     "读取更新日志失败：" + e + "\n\n关掉窗口重开即可使用新版本。");
      });
  }

  WA2.update = {
    state: state,
    check: check,
    forceCheck: function () { return check(true); },
    show: show,
    chip: ensureChip,
    apply: startUpdate,
    showChangelog: showChangelog
  };
  WA2.register("update", WA2.update);
  window.__checkUpdate = check;
  window.__autoUpdate = startUpdate;

  /* 启动 1.2 秒后再查（不跟首屏抢资源；查不到就算了） */
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      setTimeout(function () { check(false); }, 1200);
    });
  } else {
    setTimeout(function () { check(false); }, 1200);
  }
})();
