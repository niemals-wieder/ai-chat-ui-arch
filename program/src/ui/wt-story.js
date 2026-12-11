/* wt-story.js —— 导入剧本的「固定式隐藏存档」回放（P0）

 * 用户设想（2026-12-02）：把解包剧本转成我们存档的格式（`<data>/story/<id>.json`，不进存档列表），
 * 点「电子小说 / Voice Drama」里的条目就从开头进对话界面播一遍 —— 大体就是「剧情重演」，
 * 只是数据来自导入的剧本而不是玩过的历史。
 *
 * 本文件的职责：
 *   1. 条目 → 剧本 id 的映射（电子小说 9 部已全部接上，见下面的 STORY_MAP；
 *      Voice Drama 那 6 篇在原包里只有原声、没有文本剧本，暂不配）
 *   2. 取 `/api/story/load?id=` → 切到游戏画面、按 meta 设背景/BGM → 交给 `WA2.replay.startWith`
 *   3. 回放结束/退出 → 回标题画面（`__onStoryStop`，wt-replay 的 stop() 里回调）
 *
 * 不写 history、不自动存档（回放引擎本身只读）。
 * 挂载：`window.__playStory` / `WA2.story`
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};

  /* 条目 → 剧本 id（由 tools/story_works.py 生成到 <data>/story/<id>.json）
     电子小说 9 部：**按标题对剧本内容逐部核对过**（2026-12-03 全量重对，上一版按行号顺序硬配全错）。
     页面上是两列（左列 n0/n2/n4/n6/n8，右列 n1/n3/n5/n7），所以编号不是顺序号：
       n0 彼の神様、あいつの救世主         → 5400（雪菜刚入轻音部、与和纱初次见面）
       n1 届かない恋、届いた               → 7300（动画 6~7 话之间的补完；歌曲创作、三视角三章）
       n2 雪が解け、そして雪が降るまで     → 5000（和纱视角前日谈：序章二年前→春→夏→秋→十一月）
       n3 雪菜姫の受難と大臣の悪巧み       → 7000（诽谤短信 + 执行委员会「造假」保住雪菜）
       n4 祭りの後～雪菜の三十分～         → 5300（学园祭后第二音乐室，雪菜视角）
       n5 台風一過の小春日和               → 7100（小春进开樱出版；标题是把「小春」嵌进去的）
       n6 Twinkle Snow～夢想～             → 5200（学园祭后分岔的 if 线，结尾明说「另一个梦」）
       n7 もう、ホワイトアルバムの季節じゃない → 7200（和纱与春希婚后回成田，回望机场）
       n8 歌を忘れた偶像                   → 5100（序章结束到终章之间的空白三年，雪菜视角）
     Voice Drama 6 篇在解包里**没有文本剧本**（原作是纯语音的 drama CD，
     6 篇的入口在 SC 程序里只加载 BG_VoiceDrama 播音频）；4000/6001/6101 等
     Mini AfterStory 原游戏已经有完整配音和演出，**不搬进电子小说回放**
     （story_works.py 的 SKIP_WORKS 已排除），所以这里不配剧本。 */
  var STORY_MAP = {
    n0: "5400", n1: "7300", n2: "5000", n3: "7000", n4: "5300",
    n5: "7100", n6: "5200", n7: "7200", n8: "5100"
  };
  /* 剧本 id → 标题（存档槽 / 读档提示里显示用；和上面的注释一致） */
  var STORY_TITLE = {
    "5400": "彼の神様、あいつの救世主",
    "7300": "届かない恋、届いた",
    "5000": "雪が解け、そして雪が降るまで",
    "7000": "雪菜姫の受難と大臣の悪巧み",
    "5300": "祭りの後～雪菜の三十分～",
    "7100": "台風一過の小春日和",
    "5200": "Twinkle Snow～夢想～",
    "7200": "もう、ホワイトアルバムの季節じゃない",
    "5100": "歌を忘れた偶像"
  };
  window.__storyTitle = function (sid) { return (sid && STORY_TITLE[sid]) || String(sid || ""); };

  /* 剧本 id → 原作菜单里的标题字图（`assets/menu/n0..n8.png`，tools/make_menu_assets.py
     从 T0100 裁出来的那一套，和「电子小说」列表里显示的是同一张图）。
     存档槽要显示小说名时用这个，不要用字模现画（用户 2026-12-04 要求「用原 ui」）。 */
  var STORY_MENU = {
    "5400": "n0", "7300": "n1", "5000": "n2", "7000": "n3", "5300": "n4",
    "7100": "n5", "5200": "n6", "7200": "n7", "5100": "n8"
  };
  window.__storyMenuAsset = function (sid) {
    var k = STORY_MENU[String(sid || "")];
    return k ? ("assets/menu/" + k + ".png") : "";
  };

  function toast(msg, ms) {
    try { if (window.__toast) window.__toast(msg, ms || 2400); } catch (e) {}
  }

  /* 从标题画面切到游戏画面。剧本的逐句演出（背景/立绘/CG/BGM/SE）由 wt-storyfx 按行应用；
     这里只在老数据（没有 story_id 的）时按 meta 摆一下兜底 */
  function enterGame(meta) {
    meta = meta || {};
    try { if (window.__closeScreens) window.__closeScreens(); } catch (e) {}
    try { if (window.showScreen) window.showScreen("gameScreen"); } catch (e) {}
    if (meta.story_id) {
      /* 进剧本前先把聊天/标题的 BGM 停掉：不然会和剧本自己的 BGM 同时响（两声部），
         退出时（__onStoryStop）再按记下的这首恢复 */
      try { window.__storyPrevBgm = (WA2.audio && WA2.audio.current) || ""; } catch (e) {}
      try {
        if (WA2.audio && WA2.audio.pauseBgm) WA2.audio.pauseBgm();
        else if (window.setBgm) window.setBgm("", 0);
      } catch (e) {}
      try { if (WA2.storyfx) WA2.storyfx.enter(); } catch (e) {}
      return;
    }
    try { if (meta.bg && window.setBg) window.setBg(meta.bg); } catch (e) {}
    try {
      if (window.setSpriteByScene) {
        window.setSpriteByScene(meta.bg || "classroom", "calm", true, meta.outfit || "");
      }
    } catch (e) {}
    try { if (meta.bgm && window.setBgm) window.setBgm(meta.bgm, 600); } catch (e) {}
  }

  function play(sid) { return playAt(sid, 0); }

  /* 从第 idx 句开始回放（读「剧本回放存档」用：读档 = 从这里重放，像 galgame） */
  function playAt(sid, idx) {
    if (!sid) return false;
    if (WA2.replay && WA2.replay.isActive && WA2.replay.isActive()) {
      try { WA2.replay.stop(); } catch (e) {}
    }
    var f = window.fetch;
    if (!f) return false;
    idx = Math.max(0, parseInt(idx, 10) || 0);
    f("/api/story/load?id=" + encodeURIComponent(sid), { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.ok) {
          toast("剧本没导入：" + ((d && d.error) || sid), 2600);
          return;
        }
        if (!WA2.replay || !WA2.replay.startWith) {
          toast("回放模块没就绪", 2200);
          return;
        }
        /* 逐句匹配调试数据：把 story_dbg 里的覆盖合并进内存里的 messages
           （立绘 sprites / 参考音频 dbg_ref / 说话人 speaker,cid / noName） */
        try {
          if (window.__storyDbgFetchApply) window.__storyDbgFetchApply(sid, d.messages);
        } catch (e) {}
        enterGame(d.meta);
        /* 剧本回放期间：输入栏要先藏起来（防止误发消息写进真存档）；
           回想面板的数据源换成剧本（wt-backlog 的 backlogSource() 认这个变量） */
        window.__storyLines = d.messages.slice();
        window.__storyMeta = d.meta || {};
        try { document.body.classList.add("storyOn"); } catch (e) {}
        /* 读「剧本回放存档」直接从第 idx 句开始：演出是逐句增量的，
           不先把前面几句的画面快进出来，背景会停在黑色（用户 2026-12-03 报读档后一片黑） */
        try {
          if (WA2.storyfx && WA2.storyfx.seek) {
            WA2.storyfx.seek(d.messages, Math.min(idx, d.messages.length - 1));
          }
        } catch (e) {}
        if (!WA2.replay.startWith(d.messages, Math.min(idx, d.messages.length - 1))) {
          toast("这部还没导入", 2200);
        }
      })
      .catch(function (e) { toast("剧本载入失败：" + e, 2600); });
    return true;
  }

  window.__playStory = play;
  window.__playStoryAt = playAt;
  window.__storyIdFor = function (key) { return (key && STORY_MAP[key]) || ""; };
  window.__storyMap = STORY_MAP;

  /* 回放结束/退出：回到标题画面（wt-replay.stop() 回调） */
  /* 2026-12-03：剧本回放里现在**允许存/读档**了——
     存档只写「哪部剧本 + 第几句」的标记（会话页会标「剧情回放」），读档就是从这里重放；
     以前这里把 save/load 按钮整个挡掉，用户要求像正常 galgame 一样能存读。 */

  window.__onStoryStop = function () {
    if (window.__storyJumping) { window.__storyJumping = false; return; }
    try { if (WA2.storyfx) WA2.storyfx.clear(); } catch (e) {}
    /* 恢复进剧本前的那首 BGM（通常是从标题进来的 menu；没有就回标题菜单曲） */
    var _prev = window.__storyPrevBgm || "menu";
    window.__storyPrevBgm = "";
    try { if (window.setBgm) window.setBgm(_prev, 600); } catch (e) {}
    try { document.body.classList.remove("storyOn"); } catch (e) {}
    /* 退出剧本回标题：聊天立绘可能被 replay.stop() 的 restore() 还原出来，
       标题淡入那 0.5 秒会闪一下；用 storyExit 先把它藏住，下次进 gameScreen 再解除。 */
    try { document.body.classList.add("storyExit"); } catch (e) {}
    /* 退出剧本回标题：把聊天用的单张立绘也收掉。
       replay.stop() 的 restore() 会把进剧本前的小春立绘还原出来，标题页淡入那 0.5 秒里
       会看到立绘闪一下（用户 2026-12-12 报「ESC 退出还出现小春立绘」）。 */
    try {
      var _sp = document.getElementById("sprite");
      if (_sp) { _sp.classList.remove("show"); _sp.removeAttribute("src"); }
      var _sg = document.getElementById("spriteGhost");
      if (_sg) { _sg.style.opacity = "0"; _sg.removeAttribute("src"); }
    } catch (e) {}
    window.__storyLines = null;
    /* 回想的行是切换数据源重建的：退出时让它按真 history 重来一遍 */
    try { if (WA2.backlog && WA2.backlog.rebuildBacklog) WA2.backlog.rebuildBacklog(); } catch (e) {}
    try { if (window.showScreen) window.showScreen("titleScreen"); } catch (e) {}
  };

  /* 从回想的某一行「从这句重演」（剧本回放中）：先停，再从头表指定句重播 */
  window.__storyJump = function (idx) {
    var sl = window.__storyLines;
    if (!sl || !sl.length) return false;
    if (!WA2.replay || !WA2.replay.startWith) return false;
    window.__storyJumping = true;
    try { if (WA2.replay.isActive()) WA2.replay.stop(); } catch (e) {}
    window.__storyLines = sl;
    window.__storyJumping = false;
    try { document.body.classList.add("storyOn"); } catch (e) {}
    try { if (window.showScreen) window.showScreen("gameScreen"); } catch (e) {}
    enterGame(window.__storyMeta || {});
    /* 演出是「逐句增量」的：跳句时先把前面所有句子的画面状态快进出来 */
    try { if (WA2.storyfx && WA2.storyfx.seek) WA2.storyfx.seek(sl, idx || 0); } catch (e) {}
    return WA2.replay.startWith(sl, idx || 0);
  };

  WA2.story = { play: play, map: STORY_MAP, menuAsset: window.__storyMenuAsset };
})();
