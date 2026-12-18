# 用例清单（核心 / 边界 / 降级）

> 规矩：**不追求覆盖率，追求「改完敢发布」**。一键跑：
>
> ```powershell
> python program\tools\run_smoke.py            # 全部（含在线冒烟，约 5 秒）
> python program\tools\run_smoke.py --no-live  # 只跑离线 / 静态
> python program\tools\run_smoke.py --cat 边界  # 只跑一类
> ```
>
> 表里的「自动化」列写脚本名；标「手动」的发版前必须自己点一遍。
> 新增用例：脚本放进 `program/tools/`（`test_*.py` / `test_*.js`）→ 在 `run_smoke.py` 的
> `STEPS` 里登记 → 本文档加一行。

## 核心（每次改动都要绿）

| 编号 | 场景 | 期望 | 自动化 |
|---|---|---|---|
| K1 | 角色资源定位 | 人设 / 世界书 / 记忆书 / 立绘 / 语音都能找到，缺了报得出来 | `test_char_res.py` + `test_tts_refs.py`（参考音频音色门 / 兜底白名单 / 权重配对确定性） |
| K2 | 角色包导出 / 导入 | 44 项：只带五类资源、路径穿越与体积上限被拒 | `test_char_pack.py` |
| K3 | 密钥与日志脱敏 | 24 项：掩码、环境变量优先、日志不含 `sk-` | `test_secret.py` |
| K4 | 记忆书界面 | 20 项：常驻只读、条目可删、删除只影响本轮注入 | `test_memory_view.py` |
| K5 | 存档 schema | 29 项：写版本、老档迁移、新档拒绝、坏档不覆盖 | `test_session_schema.py` |
| K6 | 运行状态 | 17 项：正常退出标记、强杀留标记、崩溃日志 | `test_runstate.py` |
| K7 | 缓存守卫 | 19 项：0 字节 / 半截 PNG / 坏 JSON 一律删掉重生成 | `test_cache_io.py` |
| K8 | 素材自检 | 13 项：清单、缺图、占位报告 | `test_assets_report.py` |
| K9 | 语音响度归一化 | 28 项：-20dBFS 正弦 → -20 LUFS、推到 -16、峰值保护 | `test_audio_gain.py` |
| K10 | 调试账本 | 35 项：结构、只读、不写正文 | `test_diag.py` |
| K11 | 参数表 | 51 项：区间 + 语义 + 文档与代码一致 | `test_params.py` |
| K12 | 演出状态机 | 23 项：重播 / 流式 / 浮层 / 切角色仲裁 + 快速连点 | `test_perf.js` |
| K13 | 交叉淡化 | 24 项：双层交替、收尾搬图、关过渡直接切 | `test_fade.js` |
| K14 | 启动 + 只读接口 | 起无模型服务：`/api/ping`、`/api/debug/state`、`/api/scene/list`、`/api/voice/ok`、`/api/log/bundle`、`/api/text` 都通 | `run_smoke.py`（在线） |
| K15 | 真实对话一轮 | 有回复、有情绪标记、面板能看到本轮分段 | 手动 |
| K16 | 存 → 读档 → 继续 | 时期 / 衣服 / 场景 / 记忆快照都回来 | 手动 |
| K17 | 切角色 | 名字、立绘、语音、存档目录整套换掉 | 手动 |
| K18 | 退出后重启 | `run_state.json` 干净，不弹「上次没有正常退出」 | 手动 |
| K19 | 诊断包 | `logs/wa2_diag_*.zip` 能打开、有 README、无密钥 / 用户目录 / 对话查询串；默认不含 `conversation.json` | `test_logpack.py`（+ 在线冒烟真调一次） |
| K20 | 性能采样 | `logs/perf-<日期>.csv` 表头只写一次、每 N 轮一行、`WA2_PERF=0` 关掉、写不进去也不抛 | `test_perf_sample.py` |
| K21 | 常驻记忆书两段化 | 没有 `standing.json` 时回落老文本；阶段变化后台刷一次摘要；fixed 不被程序改写；失败保留旧版 | `test_standing.py` |
| K22 | 演出/切片配置 | 没配置文件 → 默认值（且等于代码常量）；正常覆盖生效；超范围夹边界、类型不对回默认、未知键忽略、坏 JSON 全默认，每种都带 warning；切角色读对应文件 | `test_perfcfg.py`（+ `test_perfcfg.js` 验前端 `/api/performance` 拉取与 toast） |
| K25 | 剧情检索 | df 按文档去重（idf 不为负）；闲聊（今天好冷/我饿了）不检索；带剧情锚点才检索；常见词组成的问句能退档命中；k / max_chars 生效；只看账不含正文 | `test_story_rag.py` |
| K26 | 回复标签解析 | `<emotion>` 正常拆；拼错的 `</emomotion>` 不漏进台词；**没有标签时按台词形态猜情绪（毒舌/撒娇/哭腔/soft/问句），没线索才 calm，来源记在 `LAST_EMO_SOURCE`**；**明显难过的句子被标成 calm/毒舌时纠成哭腔（别的标签一律尊重模型）**；**双语块 `<ja>/<zh>` 拆得开、标签不漏进台词、单语/写坏也不炸，`looks_zh` 能分辨中文与日语**；scene/outfit/action/thinking 都能拆；`ja_clean` 只留第一行、**不按句号截断（两句台词不会被砍成一句半）**、句中逗号不截断、去尾巴、人称改「あたし」 | `test_text_parse.py`（44 项） |
| K23 | 素材热重载 | 第一次只记基线；文件变了等签名稳定才触发；gen +1、勾子都调；某个勾子失败别的照跑；关掉不动作；角色目录变化 kinds=character；**`sessions/` 自动存档与 `memory/standing.json` 不算素材变化（写它们不触发，写立绘/提示词才触发）**；线程可停 | `test_hotreload.py`（30 项，+ `test_hotreload.js` 验前端轮询与重画） |
| K24 | 素材向导 | 缺立绘按衣服聚合、缺场景按 id、语音 0 字节/没参考音频、文本三件套未导入；补齐后各步 ok；每步可跳过 | `test_wizard.py`（+ 真机探针看 `data-uitxt`） |
| K27 | 窗口接口归属 | `python main.py` 起时真身是 `__main__`：`main.py` 顶部把 "main" 别名指过去；`api_window.py` 经 `winutil._main_module()` 取窗口，不直接 `import main`；`_main_module()` 在有窗口/没窗口两种情况下都挑得对。**防「全屏 / 最大化点了没反应」——接口回 200 但 error 里写着 `module 'main' has no attribute '_WINDOW'`** | `test_window_api.py`（真机验证另见 `other/docs/踩坑记录` 第十条） |
| K28 | 数据清理入口 | 概览 8 个清理项体积算得对（运行时缓存只算三份、日志只算 app-*.log）；清缓存保留今天正在写的日志、不碰存档与角色内容、未知 key 不算失败；导出 zip 有 manifest / README、跳过 `.bak`、不带素材、默认不带对话、`sk-` 已脱敏、turns>0 才带 sessions；删角色四种拒绝（确认名不对 / 当前角色 / id 带 `..` / 不存在），成功时整目录挪进 `characters/_deleted/` 且清掉 `cache/<角色>/` | `test_cleanup.py`（59 项） |
| K29 | 一键更新 | `detect()` 按有没有 `.git` 选 git / zip 两种模式；**打包版（exe）识别为 `portable`、`can_auto=False`、`apply()` 直接拒绝**（代码冻在 exe 里，只能整包替换，`ROOT` 不许算到 exe 上一级）；**zip 模式只覆盖代码+文档白名单，角色/素材/存档/日志一个都不动**；上游删掉的旧文件本地也删（不留孤儿）；覆盖前有 `update_backup_*` 备份；坏包报错且不动本地；`apply()` 立刻返回、进度可轮询；git 模式用本地裸仓模拟远端，fetch+reset 后拿到新代码；**仓库根 `version.json` 与 `src/version.py` 的 `VERSION` 必须一致且格式是 `YYYY-MM-DD.N`**（11-22.1 漏 bump 导致远端一直停在 11.10） | `test_update.py`（39 项） |
| K30 | 选择分支 | 选项解析：编号/项目符号/引号都清掉、去重、太长太短丢掉、按 count 截断（2~5，超范围夹紧）；上下文只留最近 8 条、空内容不占行；没配云端时返回错误不抛异常。前端：点「选择分支」调 `/api/choice` → 字模烘好再上 DOM（白字/金字两层）→ 第 1 条 148、第 2 条 200（行距 52）、盒 490×45 → 悬停加 `plus-lighter` 高亮层 + 金字 → 点一条淡出 260ms 后把该选项发给 `send()`；Esc 只关这一层、不回标题；右键走 `__closeTopScreen`。**存档**：开着选项时工具栏仍可点「存档」；那一刻一条都没选就把选项写进 `meta.choice`，读回来直接摆回原样、不再请求 `/api/choice`；选过的层已关所以不记；读没有 `choice` 的档时手上旧选项被收掉 | `test_choice.py`（45 项：解析/裁剪 + 同一对话点不重复生成、数量改大只补差额 + sessions 的 `meta.choice` 往返）+ 真机 `ui_probe` 打桩 `/api/choice` 验几何、交互与存读档 |
| K31 | 选项条几何 | `tools/measure_choice.py`：纯 Pillow 的检测器（蓝减红剖面 + 50% 交叉点）量任意截图，输出每条上下沿/厚度/行距/左端，并把「最亮那条（悬停态，读数最稳）」和原版整帧的读数并排比；`--compare` 两张并排。**别再用亮度找边**——半透明条在花背景上量不出条高（上一版就是这么把 45 量成 22 的）。宽度只能打印不做门限（右端被雪花压着，见更新日志 23:16） | `test_measure_choice.py`（9 项，用「已知答案」的合成图验检测器）+ 真机截图回测 |
| K35 | 回想语音重放并发 + 缓存 key | 同一时间只播**最后点的一条**：点新的一条立刻停掉正在放的；新的还没加载好就等它加载（期间安静），期间再点别的以最新为准（旧请求 abort/结果丢弃，不会多重声音叠加）；每句实际用的 `voice.key` 写进存档，重开程序后回想重放优先 `/api/tts?key=` 一次命中；存档 emo 与实际合成情绪不一致时按**情绪变体**找旧音频；缓存命中**不等合成锁、不加载模型**（`probe_cache`），不会被别的长合成卡住；缓存被清理则退回按参数请求；修剪按 key/变体保护最近 10 条 | `test_tts_cache.py`（43 项）+ 真机 `ui_probe` 假 Audio/fetch 场景（A 只播 B、B 停 A、连点同一条只播一次）+ 真机 HTTP 计时（最近 10 条缓存命中 121~815ms 返回） |
| K36 | 读档最后一句动作文本 | 读档/继续后对话框最后一句显示时，左上角动作文本区按这句的 `act` 还原（`replayLastLine` → `setPendingAction + renderThinking`）；旁白不显示动作 | 真机 `ui_probe`（`__loadSession` 假存档含 act，检查 thinkBox 出图） |
| K37 | 版本号显示 / 更新完成弹更新日志 | 版本号显示在**菜单栏「帮助」左边**（保持原位置），内容是本机 `version.VERSION`（如 `v2026-11-23.2`），不再显示写死的 `buildup 1028-2132`；点一键更新成功后弹窗显示本次安装的更新日志正文；跨多个版本安装时把对应多份 `更新日志_*.md` 按时间从旧到新一起显示（不混入开发日志；没有文档时退回 version.json notes） | `test_update.py`（44 项，含更新日志筛选 5 项）+ 真机探针（`/api/version`、`/api/update/changelog`、弹窗出现/关闭、`.mbBuild` 在「帮助」左边） |
| K38 | 语音停顿（结巴 / 省略号） | 结巴/重复处合成出来完全没有停顿：根因是 `_smooth_ja` 为了治「一顿一顿」把**所有**「、」都删了，停顿读点也被删 → 变成重复字连读。现在只保留「读点前后同一个字」的停顿读点，其余词间读点照旧去掉；含省略号/停顿读点的句子走 `cut5` + `fragment_interval=0.28` 真正切出静音；这类句子缓存 key 带停顿标记，不复用旧的连读音频 | `test_tts_cache.py`（50 项：预处理保留/去掉、停顿标记、换 key、cut5/0.28 参数）+ 真机听感 |
| K39 | 动作文本区不套括号 | 游玩过程中左上角动作文本区显示的动作/旁白**不再带括号**：模型给的 `act` 自带（）/「」时只剥壳、不补括号；玩家消息里提取的（动作）同样按正文显示 | 真机 `ui_probe`（设 `__lastAction="（测试动作）"` → 动作区文本 = "测试动作"，无括号） |
| K40 | 对话框/回想中日文本切换 | 标题栏「环境设置 → 文本语言（对话框/回想）」可在中文 / 日文（原文）间切换：日文模式对话框优先显示 `d.ja`，回想每条优先 `m.ja`，没有原文（旁白、玩家发言、老存档）继续中文；切换时当前句由 `WA2.chat.redrawCurrent` 重画、回想整批重建；设置存 `prefs.textLang` 并持久化；**语音始终按日语原文合成，不受显示开关影响** | 真机 `ui_probe`（读档 35 → 切 ja：对话框/回想都是假名；切回 zh；`/api/prefs` 持久化；菜单含“文本语言”） |
| K32 | 剧情重演（存档内回放） | 回想里**直接点某一句**（不新增入口/UI）从该句开始回看：**只显示、不写 history、不自动存档**；点画面单步（先结打字、再翻页、再下一句）、工具栏 ▶ 自动播放（**每句播完：语音结束→字打完→页翻完，再停 1 秒才切下一句**）、工具栏 ⏩ 快进（静音 + 立即出字）；Enter/Esc/右键退出并**还原进入前的文字/背景/立绘/BGM/场面标记**；重演中输入框整条隐藏；**玩家行和角色台词同格式：名字牌「你」+ 台词用「」**；**玩家消息里（动作）提取到左上角动作文本区显示、且不显示括号**；**整条只有（动作）的玩家消息去掉括号后只显示在对话框、不显示名字牌、不进动作区**；启动后按顺序把「当前点 → 存档末尾」的语音合成进服务端缓存（当前句等语音时预热让路），stop 即停；每句按存档里记的 CG/服装/表情/BGM/**动作**还原（旧存档没这几项就沿用上一句） | `test_replay.js`（56 项，纯 Node 假 DOM）+ 真机 `ui_probe` 验证（不截图） |
| K33 | 回想字模懒烘焙 | 载入 3500+ 行的存档后打开回想：只请求/渲染视口内（上下各预取 300px）的元素，后端 `/api/text` 增量请求数 <50（不是上万）；滚到别处再回顶部会补烤新进视口的行；关掉再打开不重复请求（已烤的图复用）；`rebuildBacklog` 前调 `__uiTextReset()`，重建后再打开仍正常；其他界面（设置/存读档）文字照常出图 | 真机 `ui_probe` 手动（读 `rendered` / 后端 `/api/text` 请求数，不截图） |
| K34 | 逐字字模图集 + 前端拼字 | 图集在 `cache/glyphs/`：字符集覆盖当前存档 ≥99.9%、每字 32×32/64 列、体积 <10MB、索引与图集行数一致；**字形必须来自运行时 `assets/subfont.tga` 补丁字模（891 字），索引带 `patch_coverage`/`patch_sig`，格子与服务端 `/api/text` 逐像素一致（dialog/回想/动作三种参数下 alpha/RGB 差都是 0）**；前端 `wt-glyphs` 拼出来的图**几何与 `/api/text` 完全一致**（宽度=字数×28+4、高度=行数×32），dialog/回想/动作/名字牌/选项都走本地拼字（打开 4500 行回想 `/api/text` 请求为 0）；缺字/图集失败自动回退 `/api/text`；染色和打字机翻页正常；**回想里重复文字（如「和纱」「你」）每处必须是独立 `<img>`，滚动到哪都不丢名字**（缓存存 dataURL、每次新建 Image；存 Image 节点会因 appendChild 移动语义互相抢图） | `test_glyph_atlas.py`（15 项）、`test_glyphs.js`（18 项）+ 真机 `ui_probe` 逐像素对比/滚动查名字（不截图） |

| K43 | 特别模式内容并入设置页 OPTION 3 | 设置页 OPTION 3 的内容区就是特别模式那两栏（4 个记忆参数滑条 + 每轮消耗、角色切换/新建 + 5 个资源框 + 模型对话框）：切到 OPTION 3 才显示、切走时收起面板/角色浮层/模型框；两栏都落在内容区 645×292 里（6 个框里展开任意一个下拉面板也不溢出）；标题页点「特别模式」= 主菜单原地换成 `#specialMenu`（电子小说 / Voice Drama / 返回：前两个先空着、点了没反应，返回换回主菜单；底框/悬停/音效和主菜单四项同一套，文字图由 `make_menu_assets.py` 烘）；原来的 `#specialScreen` 界面已删除；内容容器是设置页 OPTION 3 里的 `#spContent`；角色切换浮层仍铺满整个舞台；OPTION 1/2 的控件与切换不受影响 | 真机 `ui_probe`（读矩形 / 元素数 / `naturalWidth` / 报错列表，不截图） |
## 边界（极端输入不炸，行为仍可预期）

| 编号 | 场景 | 期望 | 自动化 |
|---|---|---|---|
| B1 | 长会话 100 轮 | 估算 / 预算 / 原文起点 / 条目渲染都不崩 | `test_boundary.py` |
| B2 | 长会话 500 轮 | 同上，且原文段不超过预算的 1.3 倍 | `test_boundary.py` |
| B3 | 缓存满 | 条目超上限只留最近 N 条，progress 只留一条 | `test_boundary.py` |
| B4 | 素材缺失 | 立绘画不出来 → 空串走兜底；`..` / 盘符 / 绝对路径被拒 | `test_boundary.py` |
| B5 | 快速连点重播 | 连点 20 次仍回到 IDLE，计数表不残留 | `test_perf.js` |
| B6 | 坏缓存文件 | 0 字节 / 半截 PNG / 坏 JSON → 删掉重生成 | `test_cache_io.py` |
| B7 | 坏场景目录 | `cg/index.json` 不是 JSON → 空目录，不抛 | `test_boundary.py` |
| B8 | 前端拆分不退化 | `check_split.py` 告警数 ≤ 基线（现在 91），**只许降不许升** | `run_smoke.py`（静态） |
| B9 | 语法门禁 | 后端 36 个 `.py`、前端 44 个 js/css 都能解析 | `test_py_syntax.py` / `test_ui_syntax.js` |
| B10 | 日志过期清理 | 超过保留天数的日志删掉、正在写的那个不删、崩溃现场只留 10 份 | `test_logpack.py` |
| B11 | 像素测量 | 合成图（已知行距 / 首峰 / 槽位宽 / 宽高比）：+2px 平移判「只有平移」、放大 2% 判形变、黑边裁掉、噪声图不硬给数 | `test_measure_ui.py` |

## 降级（依赖不可用时还能继续玩）

| 编号 | 场景 | 期望 | 自动化 |
|---|---|---|---|
| D1 | 语音没有参考音频 | 不合成、返回 None，界面只显示文字 | `test_degrade.py` |
| D2 | 语音服务没就绪 | 立刻返回 None，不抛、不卡住那一步 | `test_degrade.py` |
| D3 | 响度算不出来 | 坏 wav / 未知格式原样放行（增益 0） | `test_degrade.py` |
| D4 | 场景匹配失败 | `match` 返回 `{}`，背景不动，日志记一句 | `test_degrade.py` |
| D5 | 原作检索不可用 | 没索引 / 角色关了检索 → 注入空串 | `test_degrade.py` |
| D6 | 关系判定超时 / 返回怪东西 | 保留原阶段、轮数照记，下一轮还能再判 | `test_degrade.py` |
| D7 | 云端连不上 | 返回错误文案，界面不崩、输入框恢复 | 手动（断网发一句） |
| D8 | 音频设备被拔 | 暂停 → 重建 → 续播；续不上提示重播 | 手动（#7） |

| K32 | 演出拉满（场景/立绘/BGM） | 用户 2026-11-06 反馈「基本没有自动换过场景 CG、立绘和 BGM」，三个根因各一条：① 演出标签提示（【场景】【服装】【情绪】）以前整段挂在 if cc: 下，本地模型压根不知道要输出 <scene>/<outfit>/<emotion> —— 现在云端本地都加，只有「只用日语」「双语」留给云端；② 角色包 portrait/ 只有图片没有 index.json 时索引为空，前端每套衣服都查不到只能退回默认图 —— 现在扫目录兜底；③ 情绪名对不上（模型给 毒舌/soft，素材里叫 冷淡/微笑）—— 加了别名表逐个试，命中即用；BGM 的 detectMood 只认中文词，以前喂的是日语原文所以永远判 calm —— 现在喂中文那侧 | 	est_chat_hints.py（29 项）+ 	est_sprite_scan.py（13 项）+ 真机 ui_probe 验 5 种情绪给出 5 张不同的图、CG id 能解析、BGM calm→sad→warm + 情绪迟滞 `test_emotion.py`（20 项：单句离群压回 / 连续两次才换 / 抖动稳住 / H 进出 / default 沿用）+ 场景判定与「文字推断三道门」`test_scene_judge.py`（16 项：地点词 / place_score≥0.55 / 真提到了才换） |

| K33 | 分支数量设置 | 设置 →「选择分支数量」写进 prefs（window.App.setPref），选项条打开时按这个数请求 /api/choice。**别读 WA2.prefs**——那个对象根本不存在，读不到就永远 2 个（2026-11-06 用户反馈「不管改成几都是两个」）。prefsCount() 还要夹在 2~5、字符串能认、0/缺键/App 未就绪都回落到 2 | 	est_choices_prefs.js（9 项）+ 真机 ui_probe 把设置改 4，确认请求体 count=4、摆出 4 条 |

| K34 | 演出标签命中率 | 光写规则、不给示例时模型一个 <scene> 都不吐（实测 0/6）；提示词改成三条可执行判据（到了新地方/离开或移动/时间往后推）+ 一条看得见的示例后 4~5/6，「只是提议」基本不误报。示例必须**云端本地都加**（performance_hints），并给人设 ase.txt 顺序做过 A/B（人设在前不影响）。时段别名补了单字「夜」「天黑」等（模型会写 （夜），以前被当地点细节丢掉 → 夜里挑到白天那张） | 	est_scene_cg.py（含新增 [8.5] 三例）+ 	est_chat_hints.py（29 项）+ 	ools/measure_scene_tags.py 打真模型量命中率（人工跑，不进冒烟） |

| K35 | 开新游戏要清干净 | 点「开始游戏」后回想里还是上一局（2026-11-06 用户反馈）。根因：`wt-nav.js` 写的是 `history = []` —— `history` 是 `game.js` 顶层的 `let`，这行只换了绑定，真正的数组还被 `window.__history` 指着，而 `rebuildBacklog` 读的就是它；顺带还把浏览器的 History API 覆盖成了数组。现在统一走 `WA2.session.clearHistory()`（`length = 0` 原地清、保持同一引用），并把轮数 / 氛围分 / 上一句情绪一起清（各自归属模块：`WA2.mood.reset()`、`WA2.chat.resetPending()`） | `test_newgame.py`（7 项静态守卫）+ 真机探针（伪造上一局 2 条 → 点开始游戏 → 回想 0 行、自动存档 0 条、`window.history` 仍是 API 对象） |

| K36 | BGM 情绪槽位 | 用户反馈「只在寂静的冬夜和冰之刃之间切，而冰之刃该是分手争执那种沉重」。实测 476 句真实台词：正则把她的日常嘴硬（笨蛋/哼/少来）判成 angry → 冰之刃（11%），而衰减 0.65 太黏，calm 占八成时 warm/sad 永远翻不了身（476 句只切 2 次）。现在：**优先用模型给的 `<emotion>`**（毒舌/问句算日常、`沉重` 才算争执），没有标签才回退文本规则（回退规则也分两档，嘴硬不算沉重）；衰减 0.5、领先 1.5 分且连续两轮才切。词表补了 `沉重`（并写明「只有真的争执/要分开时用」）。改后实测切 6 次、warm 会出现、真模型对「我们到此为止吧」会标 `沉重`、对「你今天怎么这么笨」标 `毒舌`。**2026-11-22 又修**：用户报「老乱放 Answer」—— 槽位表原先只在脚本加载时用曲库建一次（那时 catalog.json 还没读完）→ 永远用兜底表，而兜底 `tense` 第二首就是 Answer；现在惰性重建 + 用曲库补全反查表 + 人声插曲不进自动轮播 | `test_mood_bgm.js`（32 项：映射表、回退规则、连续两轮才切、毒舌不拉 tense、reset 语义、曲库惰性重建、tense 里没有 Answer、难过槽位轮换、全部曲目槽位可认、曲库晚到也能补建） |

| K37 | 桌面行为（#18） | 置顶 / 不透明度 / 多显示器夹回，全走 user32（不引 pystray/keyboard）。`winutil.set_topmost / set_alpha / clamp_to_workarea`，HTTP 动作 `topmost|alpha|workarea|clamp`，前端 `wt-window.js` 记住设置并套用。**睡眠唤醒**：`powerwatch` 看墙钟跳变（巡检线程睡过去 → 首轮差 >20 秒即判定），`/api/power` 暴露 gen，前端变了就复用 `suspendForDevice/rebuildAfterDevice` 重建音频。「点击穿透」做过又删了（用不上、且有锁死窗口的风险）；托盘与全局快捷键用户明确跳过，别再排期 | `test_desktop.py`（真 Win32 窗口验样式位）+ `test_powerwatch.py`（喂假墙钟）+ `test_desktop_app.py`（真主窗口跑一遍置顶/透明/夹回，人工跑不进冒烟） |

| K39 | 模型接入层（#24） | 云端/本地/自定义 provider 自动识别；七类错误各给一句人话；可重试的重试一次；auth/balance/offline/rate/server 时**回落本地模型**并标 degraded （前端弹「云端不可用，这轮用的是本地」）；空正文当 bad_response（推理型模型会假成功）；当天花费累加 + 80%/超额提醒（`llm.budget_daily` 默认 0 不提醒） | `tools/test_llm.py`（40+ 项，假 post 剧本化，不连网）+ 手动：断网发一句看是否降级到本地 |
| K40 | 记忆书容量与自愈 | 用户 2026-11-23 报「感觉忘记上下文了」：机制在跑，但旧 `merge_entries()` 在 40 条上限处 `rest[-max_entries:]` 把最老条目扔了，而 `covered` 只增不减 → 长存档里 87% 的剧情既不在原文窗口也不在任何摘要里（实测 2061 条：covered 1838，条目 from 1788 起）。现在：合并不丢 + 超上限压成 kind=summary 卷宗（level 分层）+ covered 用 `derived_covered()` 从条目推导 + `holes()` 报空洞；读档空洞 ≥60 条后台自动补齐并写回存档 memory（`session_memory_update` 带条数校验）。`test_memory.py` **52 项**钉住（不丢/空洞/压缩不丢内容/指针钳制/自愈写回）；重建老存档用 `tools/memory_rebuild.py --slot auto [--dry]`。 |
| K41 | 模型路由 | 用户 2026-11-23 报「配的是 OpenCode，DeepSeek 官网还在扣钱」：前端只读且从没人写 `localStorage.app_active_model`，聊天每轮不带 model/base_url → 回落全局 config.json；角色配置 `characters/<角色>/model.json` 的 chat 段从没接到聊天；辅助调用（记忆书/关系阶段/选项/翻译）直接读 `cloud_cfg()`。`tools/test_model_route.py` **15 项**钉住：请求 > 角色配置 > 全局、不完整配置不采用、`aux_cfg` 跟随、OpenCode 网关要 `User-Agent`+`x-opencode-session`（否则 Cloudflare 1010）。调试面板/`/api/debug/state` 的 `route` 显示实际模型与来源。 |
| K42 | 自创标签 / 场景时间词 | 用户 2026-11-23 截图：`<KAGURA_HESOYO>天亮前的房间里…</KAGURA_HESOYO>` 原样显示进字幕（模型自编标签，解析器只认白名单）；另报「房间睡觉突然切到浴室」——模型写 `<scene>自己的公寓（深夜）</scene>`，素材房间变体只标「晚上」→ 精确比较扣分后输给没标时间的浴室图。`text_parse.strip_unknown_tags()` 清白名单外标签、保留正文（回复与历史发送前都过一遍）；`scene_cg._time_equiv()` 深夜≈晚上≈黑夜、清晨≈早上、黄昏≈傍晚，且没提房间细节时默认「房间」。`test_text_parse.py` +6 项、`test_scene_cg.py` +5 项。 |
| K44 | 打包版打补丁（2026-12-02） | 用户要求「给 exe 写一个能打补丁的接口」。两件事：① 打包入口换成 `program/src/launcher.py`——启动时若 `<exe目录>/program/src` 存在，就装 `sys.meta_path` finder 让应用模块从磁盘源码加载（补丁才生效），没有外部源码再回退冻结版；PyInstaller 只负责把依赖打进 `_internal`。② `program/src/patchkit.py`：内置 unified diff applier（不依赖 git/patch.exe），支持改/新增/删除、行号偏移容错，**先全部算完再落盘**，任一文件上下文不符就整体失败、一个文件都不改。接口 `POST /api/patch/apply`（`{url|file|text}`），源码版便携包打到包内 `program/src` 并自动重启，打前备份到 `work_scratch/patch_backup_<时间>/`。自测 `tools/test_patchkit.py` **18 项** + `test_update.py` 的 `apply_patch_text` 5 项；真 exe 验过：打补丁改 `version.py` → 重启后版本号变了；一键更新到 12-02.1 后 `_internal/ui2/menubar.js` 有「文本语言」项（界面文件同步生效）、`mode` 仍 `portable-src`、`/api/patch/apply` 路由还在（launcher 给公开版 main.py 补的）。 |
| K45 | 导入剧本当隐藏存档（P0，2026-12-02） | 用户设想：把解包剧本转成我们存档格式、做成不显示在明面上的「固定式存档」，点「电子小说 / Voice Drama」条目就从开头进对话界面播一遍（类似剧情重演）。做法：`tools/story_import.py <id>` 解析 `gh/scripts/<id>_or.txt`（人名后的「…」=台词、无名字段=旁白；`\k\n` 分段、`<R…>` 取汉字、`<W10>` 清掉）并对齐 `_mix.txt` 中译 → 生成 `<数据根>/story/<id>.json`（不进 sessions、不上存档列表）；`/api/story/{list,load}` + `wt-story.js` 切到游戏画面后交给 `WA2.replay.startWith()` 从头回放，退出回标题。只有 `かずさ/雪菜` 保留 `ja` → 只给有语音模型的名字合成语音，其余名字只显示文字。P0 试点 4006（90 句）。**用户实测报三件事**（2026-12-02 截图）：对话框文字 4 行溢出、翻页光标位置乱、回想打不开 —— 根因都是剧本里的硬换行：`wt-text.revealTo()` 要求「图片高度 = ceil(字数/20)×32」（每行 20 字固定排版），带 `\n` 时高度对不上 → 打字机不生效、一页变 4 行；光标按字数算位置也跟着错。修法：`story_play._flat()` 生成时把显示文本的硬换行去掉（我们自己的对话框按像素折行）；回想改成剧本回放时用 `window.__storyLines` 重建（`wt-backlog.backlogSource()`，只给到当前进度不透剧），行点击走 `__storyJump` 从该句重播；回放期间 `body.storyOn` 藏输入栏、退出时按真 history 重建回想。自测 `tools/test_story.py` **20 项**（假剧本，真剧本文本不进仓库）；真 WebView2 探针验过：点条目 → 回放 active/story、名字牌按说话人变化（旁白隐藏）、文字图不溢出（96px 图 / 132px 框）、光标 `left/top` 与「第 N 字」的期望值逐像素一致、回想行数 = 进度+1、点第 3 行跳回 idx 2、`window.__history` 始终不变。**还没做**：15 部作品 ↔ 剧本 id 的完整映射、逐句 bg/BGM（要解 `.bnr` 的 LSCRD）。 |
| K46 | 逐句演出接进剧本播放器（2026-12-03） | 承接 K45「逐句 bg/BGM 还没做」：先按 `WA2Android` 的 `script_runtime.cpp` 把 LSCR/LSCRD **完整解释器**移植到本地分析脚本（栈/变量/表达式/if·while·for·switch·goto/close_flows、命令表 130 条、SLoad 换章 + SCall/call 子场景、SetGameFlag/SetGameTime/选项按第一个可用项），把 SC 的 12 部作品跑成逐行数据（13,562 行，背景命中 95.9%、立绘 100%、BGM 98.4%）；`tools/story_works.py` 再转成播放器数据：素材（背景/CG/立绘 → `res/assets/story/*.webp`，BGM 拷原 OGG，**本地素材不入库**）+ `<数据根>/story/<id>.json`（每条 message 带只写变化的 `fx{bg,cg,sprites,bgm,novel}`）；前端新增 `wt-storyfx.js`（`#storyFx` 图层：立绘按引擎公式 `x=(1280-w)/2+offset`、底边贴 0、0.625 缩放；CG 盖立绘上；背景走 `WA2.fade`、BGM 独立 audio），`wt-replay.step()` 逐句 `apply(fx)`、`stop()` 先 `clear()` 再快照还原、回想跳句用 `seek()` 快进状态；菜单 `STORY_MAP` 接电子小说 n0..n8（5000/5100/5200/5300/5400/7000/7100/7200/7300）+ Voice Drama v0..v2（4000/6001/6101），v3..v5 提示未收录。**用户实测报的五件事（2026-12-03）与修法**：①「啪啪响的翻页音效」——原作 SE 里混着翻页/系统音、逐句触发，生成剧本与播放器都不再输出/播放 SE；②③电子小说里人物的话显示不对 —— 台词/旁白改为按原文引号识别（「」=台词、保留括号），原文没给说话人的台词用 `noName` 只显示「」不挂名字牌（也不回落到当前角色名）；④Voice Drama 人名标错（「扇晃」）—— `WN/WNS` 名字是补丁字符表编码，改用同下标日文原文 token（`_or.txt`，与 CN 文本数组一一对应）还原真名并映射中文；⑤BGM 播几秒重播/两个 BGM —— 进剧本时暂停聊天/标题 BGM（记下原曲、退出恢复），剧本 BGM 独立播放。自测 `tools/test_story_works.py` **29 项**；真 WebView2 探针验过：点 n0 → storyOn/active、背景为 `assets/story/bg/*`、BGM 为 `assets/story/bgm/*`、`#spriteWrap` 隐藏；小说台词行（idx 9）文字显示且名字牌隐藏、旁白行照常；4000 快进 idx 87 立绘 2 张、`__storyJump(224)` 后 CG 显示；6101 第 0 句名字牌显示「春希」（不再乱码）；剧本播放期间 `setBgm` 调用 0 次、只播 1 条剧本 BGM；`stop()` 后 storyOn 清掉、立绘/CG 清空、背景还原、输入栏恢复。**没做**：全分支（只走第一个可用选项）、正片部分场景在选项等待处还没跑通、v3..v5 剧本映射、电子小说说话人推断（原文是散文、无说话人信息，目前只做到「识别台词」）。 |
| K47 | 作品演出素材与本地数据 | `assets/story/` 是**本地生成**（`story_works.py`），和 `res/assets` 一样不入库；缺的立绘（char.pak 里没有的编号）用同角色最近表情代替并记在 `assets/story/index.json` 的 `substituted`；缺的 BGM 记 `missing`。换解包目录用 `WA2_WORK_SRC` / `WA2_GAME_PAK`。 |
| K48 | Voice Drama 和电子小说一样按剧本回放（2026-12-03） | 走错一次又改回来：曾按「专辑 → 曲目单 + 播 24 条 9xxx OGG」做成音频播放器，用户否掉——**Voice Drama 也是剧本回放**（场景 / 立绘自动匹配，和电子小说同一套 `wt-storyfx`），不是放广播剧；那批 9xxx 语音也不该硬塞。回退掉 `#vdPage` / `wt-vd.js` / `tools/story_vd.py` / `/api/story/vd` / 本地 `assets/story/vd/`，`STORY_MAP` 恢复 v0..v2 = 4000 / 6001 / 6101（v3..v5 暂缺剧本）。**保留**同批修好的三个显示问题：翻页光标离末字 +8px；解释器 type 6 位置参数不再一律转文本（立绘不再全部居中叠一起，4000 三张立绘 95/290/449px）；没有 bg 的行保持上一张背景（不再整屏黑）。**待办**：VD 每句的原作语音（`解包/语音` 里只有正片 1xxx–3xxx 的逐句 OGG，4xxx/6xxx 章节没有）——等找到 VD 语音文件位置再接，接法参考 `wt-replay` 里 `m.ja` → TTS 那条路，改成优先播原 OGG。 |
| K50 | 电子小说同场景 2-3 位对话者同时显示（2026-12-17） | `story_works.py` 的 `_apply_scene_cast`：按「同一 scene + 同一张原始背景（黑屏换场也算）」切场景，把场景里说过台词的 cast 角色算在场（最多 3 位，超过 3 位取离当前句最近的 3 位），给这些行写 `fx.cast`（按出场顺序）/`fx.hl`（当前高亮，说话者优先，其次旁白里提到/延续的那位）/`fx.sprites`（高亮者的主图，匹配面板的逐句覆盖替换它），并在 `meta.cast` 落「角色名→固定立绘」；只有 0~1 位对话者的场景仍走旧单张逻辑。前端 `wt-storyfx.js` 的 `composeSprites` 按 `fx.cast` 用 meta 补上其他在场者：2 人摆 x=-288/+288、3 人摆 -384/0/+384，高亮者正常、其余用 `filter:brightness(0.72)` 压暗（不降透明度，opacity 仍 1），同一组人换说话者时只渐变亮度；手动覆盖成多张或清空时按原样不自动补。真 WebView2 探针验过：5400 开头雪菜+依绪左右各一张、切到依绪说话时亮度 1↔0.72 渐变；7300 餐厅雪菜+和纱两张；7100(含面板覆盖) 三人左/中/右、`koh002021` 主图亮、其余暗。旧版匹配面板留下的空覆盖（无 `clearScene`）在多人场景不再压掉整层，单人场景仍按旧语义清空；`clearScene` 才收起整层 | `tools/test_storyfx.js` 67 项 + `test_story_works.py` 36 项 + `ui_probe` |
| K49 | 电子小说立绘切换淡入淡出（2026-12-17） | `wt-storyfx.js` 的 `applySprites`：换图时新图叠一层 `#storySpritesNext`（主层上面、CG 下面），旧层 1→0、新层 0→1 同时过渡，淡完把新图搬回 `#storySprites`；`sprites: []` 旧图纯淡出；快速连切先把上一段就地收尾；`enter/seek` 传 `instant=true` 不播过渡；开关/时长跟 `WA2.fade`（`prefs.xfade` / `xfadeMs`）；同一张图只改透明度就地渐变。自测 `tools/test_storyfx.js` 67 项（假 DOM + 假定时器）；真 WebView2 探针验过：换图时主层 0.81/0.57/0.22、叠层 0.19/0.43/0.78 同时走，280ms 后只剩新图、叠层拆掉、opacity 复位；空列表淡出；连切最终只剩最后一张；seek 立即落图且不留定时器；关过渡硬切 | `tools/test_storyfx.js` + `ui_probe` |
| K52 | Voice Drama 未收录提示字模（2026-12-18） | 用户要求「voice drama 那里的提示弹窗也固定成字模」。`wt-nav.js` 的 `vd-item` 未映射分支调用 `__toast(..., 2600, {glyph:true})`；`scale.js` 的 toast 支持第三参：每次新建 span 交给 `window.__uiTextRender` 渲染 16px 字模，旧 span 先移除（旧的异步回调不会覆盖新提示）；普通调用不带 opts 保持原生。真机探针点 `v3`：`#__scaleToast` display=block、textContent 空、span 内 `img[data-uitxt]` =「这篇是原声 Voice Drama，解包里没有文本剧本」、无 error；2600ms 后自动隐藏 | `ui_probe` + `run_smoke` |
| K51 | 角色设定结构化编辑：提示词 / 记忆书状态 / 世界书（2026-12-17） | 用户要求「把软连接变成程序内硬格式，弹可视化窗口按固定字段输入」：设置 → OPTION 3 → 提示词/世界书/记忆书面板新增「编辑」按钮（`sp-panels.js`）→ `#spEdit` 弹窗（`sp-edit.js`，原生 DOM；保存按钮复用 `spSave` / `sp_save_btn.png`）。<br>· 记忆书：固定设定 + 状态卡「阶段 N」（状态名 / 判定事件 / 大致描述 / 台词风格），可加/删/上移下移（1~12 个）；保存写 `memory/stages.json` + `standing.json.fixed`（关系摘要/阶段保留）+ 老 `memory/*.txt` 同步（若老 txt 与 standing.fixed 本来不一致，先另存 `.bak-<时间>` 再同步，不静默丢字）；`struct_cfg.py` 校验空名/空事件/重名/超长。<br>· 提示词：基础人设 `base.txt`、风格摘句 `style.txt`、`persona_ic/cc/coda.txt` 四个固定字段。<br>· 世界书：名称/扫描深度/条数/字数 + 条目（名称、关键词、内容、优先级 0~100、时期 all/ic/cc/coda、区分大小写），校验后写 `worldbook.json`。<br>· 程序硬连接：有 `memory/stages.json` 时 `persona_stage` 用状态名/判定事件/描述生成分类提示词，阶段数为用户定义且**可前进可后退**（分手/离婚），`persona_ctx.persona_text` 不再读 `stageN.txt` 而拼当前状态层（name/desc/style）；没有 stages.json 时完全保留旧 1~4/只升不降。首次打开编辑器用旧 stageN 预填 4 卡（标题→状态名、正文→描述）；保存后才切机制。`/api/memory` 带当前状态只读显示。<br>· 弹窗 640×360；非输入文字（标题 / 页签 / 字段标签 / 阶段标题 / 按钮 / 提示）走 `uitext` 字模，输入框 / 文本域 / 下拉框保留原生文字（`data-no-uitext` 已从 `#spEdit` 移除）；长提示按 36 字一行拆开。<br>· 真机验证用临时角色数据（不碰用户 `characters/`）：OPTION 3 → 记忆书编辑（4 卡、加 1 张、改名/事件/描述/风格、保存）→ 提示词改 base/style/IC 保存 → 世界书加条目保存，`stages.json/standing.json/base.txt/worldbook.json` 全部按固定字段落盘；`test_struct.py` 63 项 + `test_persona_stage.py` 12 项 | `tools/test_struct.py` 63 项 + `tools/test_persona_stage.py` 12 项 + `ui_probe` |

## 发版前手动过一遍

1. `program\启动程序.bat`：标题栏、背景、立绘、字模、按钮音效、窗口按钮
2. 语音真出声（要 GPT-SoVITS）：一句日文，响度归一化后不炸、不削波
3. 存档缩略图；读档后时期 / 衣服 / 场景对不对
4. 拔耳机 / 切蓝牙：BGM 和语音能续上
5. 菜单关掉「演出过渡」再看换背景：应该是硬切，不再有淡入
6. 切角色：压黑 → 换人 → 淡回，期间点不动
7. 电子小说里人物换立绘：旧图淡出、新图淡入，不是硬切；关掉「演出过渡」后变硬切
8. 电子小说里 2-3 人对话的场景：所有在场立绘同时出现（2 人左右、3 人左中右），当前说话者亮、其余变暗；换说话者时亮度渐变；匹配面板里改/清空单句立绘后仍按新规则显示
9. 设置 → OPTION 3：提示词/世界书/记忆书各自点「编辑」都能打开弹窗；记忆书能看到阶段 1~N 的小窗，加/删/上移下移后保存，再打开还在；保存后进聊天，当前状态层的描述/风格确实进入提示词；提示词分层、世界书条目保存后重启仍在
10. Voice Drama 列表点 v3~v5 未收录条目：提示条是项目字模（不是系统字体），约 2.6 秒后消失

## 加用例的规矩

- 只测**会坏的地方**：解析、预算、降级、安全边界；不测样式像素（那交给 `ui_probe`）
- 必须能**离线跑**：不联网、不开窗口、不读本地角色数据（要数据就自己造临时目录）
- 有随机/时间因素的用例，断言写「关系」不写「绝对值」（比如 ≥ / ≤ / 单调）
