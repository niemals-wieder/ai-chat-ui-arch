# -*- coding: utf-8 -*-
"""角色设定结构化编辑（struct_cfg / 自定义状态）自测（不联网）。

跑法：
    cd program
    build_env/venv/Scripts/python.exe tools/test_struct.py

验的是：
  1. 旧数据迁移：没有 stages.json 时，用 stageN.txt 预填出 4 个状态（标题→状态名、正文→描述）
  2. 保存：memory/stages.json + standing.fixed + memory/*.txt 同步；字段校验（空、重名、超长）
  3. 读取/校验：提示词 base/style/时期补丁 分层写回；世界书条目按固定字段读写
  4. 程序硬连接：有 stages.json 后，当前状态层来自状态定义（不再读 stageN.txt）；
     persona_stage 用状态名/判定事件分类，且允许前进/后退；没有 stages.json 仍是旧的 1~4 只升不降
"""
import hashlib
import json
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP = tempfile.mkdtemp(prefix="wa2_struct_test_")
os.environ["WA2_USER_DIR"] = _TMP
os.environ["WA2_CACHE_DIR"] = os.path.join(_TMP, "cache")
os.environ["WA2_SESS_DIR"] = os.path.join(_TMP, "sessions")

import characters  # noqa: E402
import persona_ctx  # noqa: E402
import persona_stage  # noqa: E402
import standing  # noqa: E402
import struct_cfg  # noqa: E402
import struct_prompt  # noqa: E402
import struct_world  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name +
          (("  " + str(extra)[:220]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def sha(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError:
        return ""


def rounds(n=2):
    out = []
    for i in range(n):
        out.append({"role": "user", "content": "第%d句" % i})
        out.append({"role": "assistant", "content": "「嗯」"})
    return out


def msgs(text):
    return [{"role": "user", "content": text}, {"role": "assistant", "content": "「…」"}]


def main():
    cid = "测试角色"
    root = os.path.join(characters.root(), cid)
    write(os.path.join(characters.root(), "active.json"), json.dumps({"id": cid}, ensure_ascii=False))
    write(os.path.join(root, "name.txt"), cid)
    write(os.path.join(root, "prompt", "base.txt"), "BASE_TEXT 基础人设")
    write(os.path.join(root, "prompt", "style.txt"), "STYLE_TEXT 风格摘句")
    write(os.path.join(root, "prompt", "persona_ic.txt"), "PERIOD_IC 时期补丁")
    for i, nm in enumerate(("旧阶段一", "旧阶段二", "旧阶段三", "旧阶段四"), 1):
        write(os.path.join(root, "prompt", "stage%d.txt" % i),
              "【现在的关系阶段：%s】\nOLD_STAGE_%d 旧内容" % (nm, i))
    write(os.path.join(root, "memory", "记忆书.txt"), "FIXED_TEXT 固定设定")
    wb0 = {"name": "测试世界书", "version": 3, "scan_depth": 8, "max_entries": 4,
           "max_chars": 1200,
           "entries": [{"name": "旧条目", "keywords": ["旧词"], "content": "旧内容",
                        "priority": 80, "period": "all", "case_sensitive": False}]}
    write(os.path.join(root, "worldbook", "worldbook.json"),
          json.dumps(wb0, ensure_ascii=False, indent=1))

    print("[1] 旧数据预填")
    d = struct_cfg.memory_draft()
    check("fixed 从 memory/*.txt 来", d["fixed"] == "FIXED_TEXT 固定设定", d["fixed"])
    check("预填 4 个阶段", len(d["stages"]) == 4, d["stages"])
    check("阶段标题 → 状态名", d["stages"][0]["name"] == "旧阶段一", d["stages"][0])
    check("正文 → 描述（去掉旧标题）",
          d["stages"][0]["desc"] == "OLD_STAGE_1 旧内容", d["stages"][0])
    check("旧数据标记：has_stages=False / source=legacy",
          d["has_stages"] is False and d["stages_source"] == "legacy", d)
    check("旧 stageN 列表被标出来", d["legacy_stage_files"] == [1, 2, 3, 4], d["legacy_stage_files"])
    check("还没 stages.json 时 standing 不注入状态（仍走旧 stageN）",
          "OLD_STAGE_1" not in standing.text())

    print("\n[2] 保存记忆书状态")
    new_stages = [
        {"name": "初识", "event": "认识", "desc": "DESC1", "style": "STYLE1"},
        {"name": "告白", "event": "告白", "desc": "DESC2", "style": "STYLE2"},
        {"name": "分手", "event": "分手", "desc": "DESC3", "style": "STYLE3"},
    ]
    res = struct_cfg.save_memory({"fixed": "FIXED_NEW", "stages": new_stages})
    check("保存成功", res.get("ok") and res.get("stages") == 3, res)
    check("memory/stages.json 落盘", os.path.isfile(struct_cfg.stages_path()))
    check("standing.json 的 fixed 写入", standing.load().get("fixed") == "FIXED_NEW", standing.load())
    check("旧 memory/*.txt 同步", open(os.path.join(root, "memory", "记忆书.txt"), encoding="utf-8").read().strip() == "FIXED_NEW")
    check("standing.text 仍是固定设定", standing.text().strip() == "FIXED_NEW", standing.text())
    # 关系摘要/阶段是程序数据：再存一次不能丢
    st = standing.load()
    st["relation_summary"] = "SUMMARY_X"
    st["stage"] = 2
    write(struct_cfg.standing_path(), json.dumps(st, ensure_ascii=False))
    struct_cfg.save_memory({"fixed": "FIXED_NEW2", "stages": new_stages})
    st2 = standing.load()
    check("再存只改 fixed，关系摘要/阶段保留",
          st2.get("fixed") == "FIXED_NEW2" and st2.get("relation_summary") == "SUMMARY_X"
          and st2.get("stage") == 2, st2)
    check("load_stages 读回 3 个", len(struct_cfg.load_stages() or []) == 3)
    d2 = struct_cfg.memory_draft()
    check("有 stages.json 后 source=stages", d2["has_stages"] and d2["stages_source"] == "stages", d2)
    check("关系摘要提示词也换成自定义状态名/判定事件",
          "告白" in standing._stage_label(2) and "判定事件" in standing._stage_label(2),
          standing._stage_label(2))
    # 老 txt 和 standing.fixed 本来就不一致（老数据常见）：先备份再同步，别静默丢字
    write(os.path.join(root, "memory", "记忆书.txt"), "LEGACY_EXTRA 旧内容")
    res3 = struct_cfg.save_memory({"fixed": "FIXED_NEW3", "stages": new_stages})
    baks = sorted(f for f in os.listdir(os.path.join(root, "memory")) if f.startswith("记忆书.txt.bak-"))
    check("旧 txt 与 standing.fixed 不一致时先备份",
          res3.get("ok") and len(baks) == 1
          and "LEGACY_EXTRA" in open(os.path.join(root, "memory", baks[0]), encoding="utf-8").read(), baks)
    check("当前 txt 同步成新 fixed",
          open(os.path.join(root, "memory", "记忆书.txt"), encoding="utf-8").read().strip() == "FIXED_NEW3")

    print("\n[3] 记忆书校验")
    check("空状态列表被拒", not struct_cfg.save_memory({"fixed": "x", "stages": []})["ok"])
    bad = [dict(new_stages[0], event="")]
    check("缺判定事件被拒", "判定事件" in struct_cfg.save_memory({"fixed": "x", "stages": bad})["error"])
    bad = [dict(new_stages[0], name="")]
    check("缺状态名被拒", "状态名" in struct_cfg.save_memory({"fixed": "x", "stages": bad})["error"])
    bad = [dict(new_stages[0]), dict(new_stages[1], name=new_stages[0]["name"])]
    check("重名被拒", "重复" in struct_cfg.save_memory({"fixed": "x", "stages": bad})["error"])
    bad = [dict(new_stages[0], desc="x" * 4001)]
    check("描述超长被拒", "太长" in struct_cfg.save_memory({"fixed": "x", "stages": bad})["error"])
    check("校验失败不会改掉已存文件", len(struct_cfg.load_stages() or []) == 3)

    print("\n[4] 提示词 / 世界书表单")
    pd = struct_prompt.prompt_draft()
    check("提示词分层读回", pd["base"] == "BASE_TEXT 基础人设" and pd["style"] == "STYLE_TEXT 风格摘句"
          and pd["periods"]["ic"] == "PERIOD_IC 时期补丁", pd)
    check("提示词草稿标出旧 stage 文件", pd["legacy_stage_files"] == [1, 2, 3, 4], pd["legacy_stage_files"])
    res = struct_prompt.save_prompt({"base": "BASE_NEW", "style": "STYLE_NEW",
                                  "periods": {"ic": "IC_NEW", "cc": "", "coda": "CODA_NEW"}})
    check("提示词保存成功", res.get("ok"), res)
    check("base.txt 写入", open(os.path.join(root, "prompt", "base.txt"), encoding="utf-8").read().strip() == "BASE_NEW")
    check("空的 cc 补丁被移除", not os.path.isfile(os.path.join(root, "prompt", "persona_cc.txt")))
    check("coda 补丁写入", open(os.path.join(root, "prompt", "persona_coda.txt"), encoding="utf-8").read().strip() == "CODA_NEW")
    check("基础人设为空被拒", not struct_prompt.save_prompt({"base": "  ", "style": "", "periods": {}})["ok"])
    check("base 没被空保存覆盖", open(os.path.join(root, "prompt", "base.txt"), encoding="utf-8").read().strip() == "BASE_NEW")
    # 原样保存：不改写字节；不带 periods/style 时不要删掉已有文件
    names = ("base.txt", "style.txt", "persona_ic.txt", "persona_coda.txt")
    before_sha = {n: sha(os.path.join(root, "prompt", n)) for n in names}
    struct_prompt.save_prompt(struct_prompt.prompt_draft())
    check("原样保存不改写 prompt 文件", all(sha(os.path.join(root, "prompt", n)) == before_sha[n] for n in names))
    struct_prompt.save_prompt({"base": struct_prompt.prompt_draft()["base"]})
    check("不带 periods/style 的保存不删已有文件",
          all(os.path.isfile(os.path.join(root, "prompt", n)) for n in ("style.txt", "persona_ic.txt", "persona_coda.txt")))

    wd = struct_world.worldbook_draft()
    check("世界书读回旧条目", wd["entries"][0]["name"] == "旧条目" and wd["scan_depth"] == 8, wd)
    check("世界书 period 统一成 all", wd["entries"][0]["period"] == "all", wd["entries"][0])
    wb1 = {"name": "新世界书", "scan_depth": 6, "max_entries": 3, "max_chars": 900,
           "entries": [
               {"name": "条目A", "keywords": "甲,乙", "content": "内容A", "priority": 90,
                "period": "ic", "case_sensitive": True},
               {"name": "条目B", "keywords": ["丙", " 丁 "], "content": "内容B", "priority": 50,
                "period": "all", "case_sensitive": "false"},
           ]}
    res = struct_world.save_worldbook(wb1)
    check("世界书保存成功", res.get("ok") and res.get("entries") == 2, res)
    wd2 = struct_world.worldbook_draft()
    check("世界书字段回读", wd2["name"] == "新世界书" and wd2["scan_depth"] == 6
          and wd2["max_entries"] == 3 and wd2["max_chars"] == 900, wd2)
    check("关键词字符串被拆成数组、去空白",
          wd2["entries"][0]["keywords"] == ["甲", "乙"] and wd2["entries"][1]["keywords"] == ["丙", "丁"],
          [e["keywords"] for e in wd2["entries"]])
    check("priority/period/case_sensitive 保留",
          wd2["entries"][0]["priority"] == 90 and wd2["entries"][0]["period"] == "ic"
          and wd2["entries"][0]["case_sensitive"] is True, wd2["entries"][0])
    check("case_sensitive 字符串 'false' 按 False 处理",
          wd2["entries"][1]["case_sensitive"] is False, wd2["entries"][1]["case_sensitive"])
    bad = {"name": "x", "scan_depth": 8, "max_entries": 4, "max_chars": 1200,
           "entries": [{"name": "无关键词", "keywords": [], "content": "c", "priority": 80}]}
    check("世界书缺关键词被拒", "关键词" in struct_world.save_worldbook(bad)["error"])
    bad = {"name": "x", "scan_depth": 8, "max_entries": 4, "max_chars": 1200,
           "entries": [{"name": "无内容", "keywords": ["k"], "content": "", "priority": 80}]}
    check("世界书缺内容被拒", "内容" in struct_world.save_worldbook(bad)["error"])
    bad = {"name": "x", "scan_depth": 8, "max_entries": 4, "max_chars": 1200,
           "entries": [{"name": "a", "keywords": ["k"], "content": "c", "priority": 101}]}
    check("世界书优先级越界被拒", "优先级" in struct_world.save_worldbook(bad)["error"])
    # 程序确实读新世界书：关键词命中
    ctx, names = persona_ctx.worldbook_context(msgs("来聊聊甲吧"), depth=2, max_entries=4, max_chars=500)
    check("新世界书被程序命中", "条目A" in names and "内容A" in ctx, (names, ctx))
    # 坏 worldbook.json 覆盖前先留现场
    wp = struct_cfg.worldbook_path()
    write(wp, "{broken json")
    resb = struct_world.save_worldbook(wb1)
    damaged = sorted(f for f in os.listdir(os.path.dirname(wp)) if f.startswith("worldbook.json.damaged-"))
    check("世界书损坏时保存先留现场",
          resb.get("ok") and len(damaged) == 1
          and "broken json" in open(os.path.join(os.path.dirname(wp), damaged[0]), encoding="utf-8").read(), damaged)

    print("\n[5] 状态层：程序用自定义状态，不再读 stageN.txt")
    old_current = persona_stage.current
    try:
        persona_stage.current = lambda messages=None: 2
        txt = persona_ctx.persona_text(msgs("随便"), period="ic")
        check("基础人设仍在", "BASE_NEW" in txt, txt[:120])
        check("状态标题来自 memory/stages.json", "【现在的关系状态：告白】" in txt, txt)
        check("状态描述/台词风格注入", "DESC2" in txt and "STYLE2" in txt, txt)
        check("旧 stageN 内容不再注入", "OLD_STAGE_1" not in txt and "OLD_STAGE_2" not in txt)
        check("其它状态内容不混入", "DESC1" not in txt and "DESC3" not in txt)
        check("风格摘句 + 时期补丁仍叠加", "STYLE_NEW" in txt and "IC_NEW" in txt, txt)
    finally:
        persona_stage.current = old_current

    print("\n[6] 状态分类：可前进也可后退（分手/离婚）")
    calls = []

    def fake_llm(system, user):
        calls.append((system, user))
        return fake_llm.answer

    persona_stage.set_llm(fake_llm)
    persona_stage.reset()
    fake_llm.answer = "2"
    got = persona_stage.classify_now(rounds(2))
    check("自定义状态：从 1 升到 2", got == 2, got)
    check("提示词里带状态名/判定事件/描述",
          "告白" in calls[-1][0] and "判定事件" in calls[-1][0] and "DESC2" in calls[-1][0], calls[-1][0])
    fake_llm.answer = "1"
    got = persona_stage.classify_now(rounds(2))
    check("自定义状态：2 可以退回 1（分手/离婚）", got == 1, got)
    dbg = persona_stage.debug_state()
    check("debug_state 标出 custom / max_stage / 状态名",
          dbg.get("custom") is True and dbg.get("max_stage") == 3 and dbg.get("stage_name") == "初识", dbg)

    print("\n[7] 没有 stages.json 时保留旧的 1~4 只升不降")
    os.remove(struct_cfg.stages_path())
    persona_stage.reset()
    persona_stage.set_llm(lambda s, u: "3")
    check("旧行为：1 升到 3", persona_stage.classify_now(rounds(2)) == 3)
    persona_stage.set_llm(lambda s, u: "2")
    check("旧行为：3 不降回 2", persona_stage.classify_now(rounds(2)) == 3)
    dbg = persona_stage.debug_state()
    check("debug_state 旧行为：custom=False / max_stage=4",
          dbg.get("custom") is False and dbg.get("max_stage") == 4, dbg)

    print("\n[8] 没有 stages.json 时，提示词回到旧 stageN")
    persona_stage.current = old_current
    try:
        persona_stage.current = lambda messages=None: 2
        txt = persona_ctx.persona_text(msgs("随便"), period="ic")
        check("旧 stage2 重新生效", "OLD_STAGE_2" in txt, txt)
        check("自定义状态描述不再注入", "【现在的关系状态：告白】" not in txt)
    finally:
        persona_stage.current = old_current

    print("\n[9] 老长记忆书：编辑器读到全文，不被注入上限截断")
    os.remove(struct_cfg.standing_path())
    long_txt = "长" * 3300
    write(os.path.join(root, "memory", "记忆书.txt"), long_txt)
    d9 = struct_cfg.memory_draft()
    check("草稿读到老 txt 全文（不被 1500 截断）", len(d9["fixed"]) == 3300, len(d9["fixed"]))
    res9 = struct_cfg.save_memory({"fixed": d9["fixed"], "stages": d9["stages"]})
    new_txt = open(os.path.join(root, "memory", "记忆书.txt"), encoding="utf-8").read().strip()
    check("原样保存不丢老 txt 后半段", res9.get("ok") and len(new_txt) == 3300, (len(new_txt), res9))

    print("\n" + ("全部通过" if not FAILS else "失败 %d 项：%s" % (len(FAILS), "、".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
