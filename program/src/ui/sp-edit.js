/* sp-edit.js —— 角色设定结构化编辑弹窗（提示词 / 世界书 / 记忆书）
 *
 * 用户 2026-12-17：提示词 / 记忆书 / 世界书以前要靠手写文件或导入，字段是软连接；
 * 现在用固定字段的弹窗编辑，由后端按程序机制校验后写回当前角色文件夹。
 *
 * 入口：设置 → OPTION 3 → 提示词 / 世界书 / 记忆书 → 编辑（sp-panels.js）。
 * 数据：GET /api/struct/get?kind=…，POST /api/struct/save（api_struct.py / struct_cfg.py）。
 * 记忆书：固定设定 + 状态卡（阶段 N：状态名、判定事件、大致描述、台词风格；可增删/上移下移）。
 * 标题 / 保存按钮沿用本界面：保存按钮就是 spSave 那套图（sp_save_btn.png）。
 * 文字用原生 DOM，不走到字模（与记忆书界面一致）。
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = function (id) { return document.getElementById(id); };
  var KINDS = ["prompt", "worldbook", "memory"];
  var MAX_STAGES = 12;
  var state = { open: false, kind: "prompt", char: "", cache: {}, busy: false };
  var bound = false;

  function el(tag, cls, text) {
    var d = document.createElement(tag);
    if (cls) d.className = cls;
    if (text != null) d.textContent = text;
    return d;
  }
  /* 非输入文字交给 uitext 字模；长提示按 36 字一行拆开，避免生成超宽图 */
  function note(text) {
    var w = el("div", "speNote");
    String(text || "").split(/\r?\n/).forEach(function (line) { for (var i = 0; i < line.length; i += 36) w.appendChild(el("div", "speNoteLine", line.slice(i, i + 36))); });
    return w;
  }
  function fld(label, ctrl) { var f = el("div", "speField"); f.appendChild(el("span", "", label)); f.appendChild(ctrl); return f; }
  function setPath(obj, path, value) {
    var parts = path.split("."), o = obj;
    for (var i = 0; i < parts.length - 1; i++) o = o[parts[i]];
    o[parts[parts.length - 1]] = value;
  }
  function input(val, path, ph) {
    var d = el("input", "speInput");
    d.type = "text"; d.value = val == null ? "" : String(val);
    if (path) d.dataset.path = path;
    if (ph) d.placeholder = ph;
    return d;
  }
  function num(val, path) {
    var d = input(val, path);
    d.dataset.num = "1";
    return d;
  }
  function listInput(arr, path) {
    var d = input((arr || []).join("，"), path);
    d.dataset.list = "1";
    return d;
  }
  function area(val, rows, path) {
    var d = el("textarea", "speTa");
    d.rows = rows || 3;
    d.value = val == null ? "" : String(val);
    if (path) d.dataset.path = path;
    return d;
  }
  function select(val, path, opts) {
    var d = el("select", "speSel");
    opts.forEach(function (o) {
      var op = el("option", "", o[1]);
      op.value = o[0];
      d.appendChild(op);
    });
    d.value = val || "all";
    d.dataset.path = path;
    return d;
  }
  function chk(checked, path) {
    var d = el("input");
    d.type = "checkbox"; d.checked = !!checked; d.dataset.path = path;
    return d;
  }
  function opBtn(text, enabled, fn) {
    var b = el("button", "speOp", text);
    b.type = "button";
    b.disabled = !enabled;
    b.addEventListener("click", function (e) { e.stopPropagation(); if (enabled) fn(); });
    return b;
  }
  function addBtn(text, fn) {
    var b = el("button", "speAdd", text);
    b.type = "button";
    b.addEventListener("click", function (e) { e.stopPropagation(); fn(); });
    return b;
  }
  function setTab(kind) {
    var tabs = document.querySelectorAll("#spEdit .speTab");
    for (var i = 0; i < tabs.length; i++) {
      tabs[i].classList.toggle("on", tabs[i].getAttribute("data-kind") === kind);
    }
  }
  function setMsg(text, err) {
    var m = $("speMsg");
    if (!m) return;
    m.textContent = text || "";
    m.className = "speMsg" + (err ? " err" : "");
    try { if (window.__uiTextScan) window.__uiTextScan(m); } catch (e) {}
  }
  /* ---------- 读 / 写 ---------- */
  function load(kind) {
    return fetch("/api/struct/get?kind=" + encodeURIComponent(kind), { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.ok) throw new Error((d && d.error) || "读取失败");
        state.cache[kind] = d.data;
        state.char = d.char || "";
        var c = $("speChar");
        if (c) c.textContent = state.char ? ("当前角色：" + state.char) : "";
        return d.data;
      });
  }
  function sync() {
    var d = state.cache[state.kind];
    if (!d) return;
    var els = document.querySelectorAll("#speBody [data-path]");
    for (var i = 0; i < els.length; i++) {
      var e = els[i], p = e.getAttribute("data-path");
      var v = e.type === "checkbox" ? e.checked : e.value;
      if (e.getAttribute("data-num")) {
        v = parseInt(v, 10);
        if (isNaN(v)) v = 0;
      }
      if (e.getAttribute("data-list")) {
        v = String(v || "").split(/[,，、;；\r\n]+/).map(function (s) { return s.trim(); })
          .filter(function (s) { return !!s; });
      }
      setPath(d, p, v);
    }
  }
  function save() {
    if (state.busy) return;
    sync();
    var kind = state.kind, d = state.cache[kind];
    if (!d) return;
    state.busy = true;
    var btn = $("speSave");
    if (btn) btn.disabled = true;
    setMsg("保存中…");
    fetch("/api/struct/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: kind, data: d })
    }).then(function (r) { return r.json(); }).then(function (res) {
      state.busy = false;
      if (btn) btn.disabled = false;
      if (res && res.ok) {
        /* 不丢弃其它分页的未保存编辑；只把提示词页的「旧 stageN 是否生效」标成已接管 */
        if (kind === "memory" && state.cache.prompt) {
          state.cache.prompt.has_stages = true;
          state.cache.prompt.legacy_stage_files = [];
        }
        setMsg("已保存");
        try { if (window.refreshStatus) window.refreshStatus(); } catch (e) {}
      } else {
        setMsg((res && res.error) || "保存失败", true);
      }
    }).catch(function () {
      state.busy = false;
      if (btn) btn.disabled = false;
      setMsg("保存失败（后端没响应）", true);
    });
  }
  /* ---------- 提示词 ---------- */
  function renderPrompt(body, d) {
    var tip = d.has_stages
      ? "当前已使用「记忆书 → 状态」：旧 stageN.txt 不再生效；最终人设 = 基础人设 + 当前状态 + 风格摘句 + 时期补丁。"
      : (d.legacy_stage_files && d.legacy_stage_files.length
        ? "检测到旧分阶段提示词 stageN.txt（仍生效）；保存记忆书状态后由状态卡统一管理。"
        : "还没有分阶段人设；保存记忆书状态后，当前状态层会拼进人设。");
    body.appendChild(note(tip));
    body.appendChild(fld("基础人设（base.txt，必填）", area(d.base, 8, "base")));
    body.appendChild(fld("说话风格摘句（style.txt，可选；只学语气，不要照抄）", area(d.style, 5, "style")));
    var row = el("div", "speRow");
    ["ic", "cc", "coda"].forEach(function (p) {
      row.appendChild(fld("时期补丁 " + p.toUpperCase(), area((d.periods || {})[p] || "", 4, "periods." + p)));
    });
    body.appendChild(row);
  }
  /* ---------- 记忆书：固定设定 + 状态卡 ---------- */
  function stageCard(st, i, n) {
    var card = el("div", "speCard");
    var head = el("div", "speCardTitle");
    head.appendChild(el("span", "", "阶段 " + (i + 1)));
    var ops = el("div", "speOps");
    ops.appendChild(opBtn("上移", i > 0, function () { moveStage(i, -1); }));
    ops.appendChild(opBtn("下移", i < n - 1, function () { moveStage(i, 1); }));
    ops.appendChild(opBtn("删除", n > 1, function () { delStage(i); }));
    head.appendChild(ops);
    card.appendChild(head);
    var row = el("div", "speRow");
    row.appendChild(fld("状态名（也是阶段名）", input(st.name, "stages." + i + ".name", "如：初识 / 婚后")));
    row.appendChild(fld("判定事件（如 告白 / 结婚 / 分手）", input(st.event, "stages." + i + ".event", "程序按它判断状态")));
    card.appendChild(row);
    card.appendChild(fld("大致描述（这个状态里两人的关系、发生过什么）", area(st.desc, 3, "stages." + i + ".desc")));
    card.appendChild(fld("台词风格（这个状态下她怎么说话）", area(st.style, 2, "stages." + i + ".style")));
    return card;
  }
  function renderMemory(body, d) {
    body.appendChild(note("状态按顺序排列；程序每 40 轮按「判定事件」判断当前处于哪个状态（可前进也可后退），"
      + "并把当前状态的大致描述和台词风格拼进当前人设。保存后旧的 stageN.txt 不再生效。"));
    if (d.stages_source === "legacy") {
      body.appendChild(note("已从现有 stageN.txt 预填 4 个阶段：标题 → 状态名，正文 → 大致描述；"
        + "台词风格请按自己的话拆出来填。"));
    }
    body.appendChild(fld("固定设定（所有状态共用，写入 standing.json）", area(d.fixed, 5, "fixed")));
    var wrap = el("div");
    d.stages.forEach(function (st, i) { wrap.appendChild(stageCard(st, i, d.stages.length)); });
    body.appendChild(wrap);
    body.appendChild(addBtn("+ 增加阶段", addStage));
    if (d.summary) {
      body.appendChild(note("关系摘要（程序自动更新，这里只读）：\n" + d.summary));
    }
  }
  function addStage() {
    sync();
    var d = state.cache.memory;
    if (!d) return;
    if (d.stages.length >= MAX_STAGES) { setMsg("状态最多 " + MAX_STAGES + " 个", true); return; }
    d.stages.push({ name: "", event: "", desc: "", style: "" });
    render();
    var b = $("speBody"); if (b) b.scrollTop = b.scrollHeight;
  }
  function delStage(i) {
    sync();
    var a = state.cache.memory.stages;
    if (a.length <= 1) { setMsg("至少要保留一个状态", true); return; }
    a.splice(i, 1);
    render();
  }
  function moveStage(i, d) {
    sync();
    var a = state.cache.memory.stages, j = i + d;
    if (j < 0 || j >= a.length) return;
    var t = a[i]; a[i] = a[j]; a[j] = t;
    render();
  }
  /* ---------- 世界书 ---------- */
  function wbCard(e, i, n) {
    var card = el("div", "speCard");
    var head = el("div", "speCardTitle");
    head.appendChild(el("span", "", "条目 " + (i + 1)));
    var ops = el("div", "speOps");
    ops.appendChild(opBtn("上移", i > 0, function () { moveEntry(i, -1); }));
    ops.appendChild(opBtn("下移", i < n - 1, function () { moveEntry(i, 1); }));
    ops.appendChild(opBtn("删除", true, function () { delEntry(i); }));
    head.appendChild(ops);
    card.appendChild(head);
    var r1 = el("div", "speRow");
    r1.appendChild(fld("条目名", input(e.name, "entries." + i + ".name", "如：身份·基本")));
    r1.appendChild(fld("触发关键词（逗号或换行分隔）", listInput(e.keywords, "entries." + i + ".keywords")));
    card.appendChild(r1);
    var r2 = el("div", "speRow");
    r2.appendChild(fld("优先级 0~100", num(e.priority, "entries." + i + ".priority")));
    r2.appendChild(fld("生效时期", select(e.period, "entries." + i + ".period",
      [["all", "全部时期"], ["ic", "IC 高中篇"], ["cc", "CC 大学/出道篇"], ["coda", "CODA 成年篇"]])));
    var cw = el("div", "speField");
    cw.appendChild(el("span", "", "匹配"));
    var cbox = el("label", "speChk");
    cbox.appendChild(chk(e.case_sensitive, "entries." + i + ".case_sensitive"));
    cbox.appendChild(el("span", "", "区分大小写"));
    cw.appendChild(cbox);
    r2.appendChild(cw);
    card.appendChild(r2);
    card.appendChild(fld("内容（命中关键词时注入；只写事实，别和记忆书重复）", area(e.content, 3, "entries." + i + ".content")));
    return card;
  }
  function renderWorldbook(body, d) {
    if (d.broken) body.appendChild(note("当前 worldbook.json 解析失败；保存会用这里的表单内容覆盖它（旧文件会先备份成 worldbook.json.damaged-时间）。"));
    if (!d.has_file) body.appendChild(note("还没有结构化世界书；保存后会新建 worldbook.json（纯文本世界书仍保留在角色文件夹里）。"));
    body.appendChild(note("只有命中触发关键词才会注入；优先级越高越先占名额；时期按当前服装自动判断。"));
    body.appendChild(fld("世界书名称", input(d.name, "name", "如：角色名·世界书")));
    var row = el("div", "speRow");
    row.appendChild(fld("扫描最近几条消息", num(d.scan_depth, "scan_depth")));
    row.appendChild(fld("每轮最多注入几条", num(d.max_entries, "max_entries")));
    row.appendChild(fld("每轮最多注入字数", num(d.max_chars, "max_chars")));
    body.appendChild(row);
    var wrap = el("div");
    (d.entries || []).forEach(function (e, i) { wrap.appendChild(wbCard(e, i, d.entries.length)); });
    body.appendChild(wrap);
    body.appendChild(addBtn("+ 增加条目", addEntry));
  }
  function addEntry() {
    sync();
    var d = state.cache.worldbook;
    if (!d) return;
    if (d.entries.length >= 200) { setMsg("世界书条目最多 200 条", true); return; }
    d.entries.push({ name: "", keywords: [], content: "", priority: 80, period: "all", case_sensitive: false });
    render();
    var b = $("speBody"); if (b) b.scrollTop = b.scrollHeight;
  }
  function delEntry(i) {
    sync();
    state.cache.worldbook.entries.splice(i, 1);
    render();
  }
  function moveEntry(i, d) {
    sync();
    var a = state.cache.worldbook.entries, j = i + d;
    if (j < 0 || j >= a.length) return;
    var t = a[i]; a[i] = a[j]; a[j] = t;
    render();
  }
  /* ---------- 渲染 / 切换 ---------- */
  function render() {
    var body = $("speBody");
    if (!body) return;
    var top = body.scrollTop;
    body.innerHTML = "";
    var d = state.cache[state.kind];
    if (!d) return;
    if (state.kind === "prompt") renderPrompt(body, d);
    else if (state.kind === "worldbook") renderWorldbook(body, d);
    else renderMemory(body, d);
    body.scrollTop = top;
    try { if (window.__uiTextScan) window.__uiTextScan(body); } catch (e) {}
  }
  function switchTo(kind) {
    if (state.kind === kind || state.busy) return;
    sync();
    state.kind = kind;
    setTab(kind);
    setMsg("");
    if (state.cache[kind]) { render(); var b0 = $("speBody"); if (b0) b0.scrollTop = 0; return; }
    var body = $("speBody");
    if (body) body.innerHTML = "";
    setMsg("读取中…");
    load(kind).then(function () {
      if (state.kind === kind) { render(); var b = $("speBody"); if (b) b.scrollTop = 0; setMsg(""); }
    }).catch(function (e) { setMsg(e.message || "读取失败", true); });
  }
  function open(kind) {
    kind = kind || "prompt";
    if (KINDS.indexOf(kind) < 0) kind = "prompt";
    state.kind = kind;
    state.cache = {};
    state.char = "";
    state.busy = false;
    var panel = $("spEdit");
    if (!panel) return;
    setTab(kind);
    setMsg("读取中…");
    var body = $("speBody");
    if (body) body.innerHTML = "";
    var c = $("speChar"); if (c) c.textContent = "";
    panel.classList.add("show");
    panel.setAttribute("aria-hidden", "false");
    state.open = true;
    try { if (window.__uiTextScan) window.__uiTextScan(panel); } catch (e) {}
    load(kind).then(function () {
      if (state.kind === kind) { render(); var b = $("speBody"); if (b) b.scrollTop = 0; setMsg(""); }
    }).catch(function (e) { setMsg(e.message || "读取失败", true); });
  }
  function close() {
    var panel = $("spEdit");
    if (!panel) return;
    panel.classList.remove("show");
    panel.setAttribute("aria-hidden", "true");
    state.open = false;
  }
  function bind() {
    if (bound) return;
    bound = true;
    var panel = $("spEdit");
    if (!panel) return;
    var tabs = panel.querySelectorAll(".speTab");
    for (var i = 0; i < tabs.length; i++) {
      (function (t) {
        t.addEventListener("click", function (e) {
          e.stopPropagation();
          switchTo(t.getAttribute("data-kind"));
        });
      })(tabs[i]);
    }
    var cancel = $("speCancel");
    if (cancel) cancel.addEventListener("click", close);
    var saveBtn = $("speSave");
    if (saveBtn) saveBtn.addEventListener("click", save);
    panel.addEventListener("click", function (e) { if (e.target === panel) close(); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && panel.classList.contains("show")) {
        e.preventDefault();
        e.stopPropagation();
        close();
      }
    }, true);
  }

  window.__spEditOpen = open;
  window.__spEditClose = close;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind);
  else bind();
  var _exp = { open: open, close: close, save: save };
  WA2.spEdit = _exp;
  WA2.register("spEdit", _exp);
})();
