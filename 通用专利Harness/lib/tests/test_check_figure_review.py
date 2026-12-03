"""配图复核闸的机械校验部分（不触发 codex 调用）。

只测「记录是否有效」这一层：闸的价值在于**没有有效记录就不许出件**，
以及**图一重画旧记录立即失效**——这两条堵的是「看过了」这句话本身不可查。
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


PNG = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    """建一个最小项目：一章草稿、一张成图。"""
    p = tmp_path / "proj"
    (p / "草稿").mkdir(parents=True)
    (p / "素材库" / "AI生图").mkdir(parents=True)
    (p / "素材库" / "AI生图" / "01_流程图.png").write_bytes(PNG)
    (p / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n归集流程如下图所示。\n\n"
        "[IMAGE_ASSET: 素材库/AI生图/01_流程图.png | 归集流程图]\n",
        encoding="utf-8")
    monkeypatch.setenv("PATENT_PROJECT", str(p))
    for m in ("_paths", "check_figure_review"):
        sys.modules.pop(m, None)
    mod = importlib.import_module("check_figure_review")
    return p, mod


def _write_record(p: Path, mod, sha: str, concl: str = "放行", per=None):
    per = per or {k: "是" for k, _ in mod.QUESTIONS}
    (p / "素材库" / "AI生图" / "审图记录.json").write_text(json.dumps(
        {"复核": {"01_流程图.png": {"图名": "归集流程图", "sha256": sha,
                                   "逐条": per, "结论": concl}}},
        ensure_ascii=False), encoding="utf-8")


def test_missing_record_blocks(proj, capsys):
    """没有复核记录 → 阻断。「看过了」不落盘就等于没看过。"""
    p, mod = proj
    assert mod.main([]) == 1
    assert "无复核记录" in capsys.readouterr().out


def test_valid_record_passes(proj, capsys):
    p, mod = proj
    _write_record(p, mod, mod._sha(p / "素材库" / "AI生图" / "01_流程图.png"))
    assert mod.main([]) == 0
    assert "配图复核闸通过" in capsys.readouterr().out


def test_redrawn_figure_invalidates_record(proj, capsys):
    """图重画之后旧记录必须失效——否则「换了图但记录还在」就是一条绕过路径。"""
    p, mod = proj
    f = p / "素材库" / "AI生图" / "01_流程图.png"
    _write_record(p, mod, mod._sha(f))
    assert mod.main([]) == 0
    f.write_bytes(PNG + b"\x01")
    assert mod.main([]) == 1
    assert "旧记录失效" in capsys.readouterr().out


def test_redraw_verdict_blocks_and_names_the_item(proj, capsys):
    """判了重画就阻断，并点名是哪一条不合格。"""
    p, mod = proj
    per = {k: "是" for k, _ in mod.QUESTIONS}
    per["无绕过"] = "否"
    _write_record(p, mod, mod._sha(p / "素材库" / "AI生图" / "01_流程图.png"),
                  concl="重画", per=per)
    assert mod.main([]) == 1
    assert "无绕过" in capsys.readouterr().out


def test_missing_asset_file_blocks(proj, capsys):
    p, mod = proj
    (p / "素材库" / "AI生图" / "01_流程图.png").unlink()
    assert mod.main([]) == 1
    assert "资产文件不存在" in capsys.readouterr().out


def test_no_figures_is_not_a_failure(proj, capsys):
    """还没到配图阶段的稿子不该被这道闸拦住。"""
    p, mod = proj
    (p / "草稿" / "05_技术方案.md").write_text("## 5.技术方案\n正文。\n", encoding="utf-8")
    assert mod.main([]) == 0
    assert "跳过" in capsys.readouterr().out


def test_contradictory_verdict_is_tightened(proj, monkeypatch):
    """模型答了「否」却给「放行」——自相矛盾一律从严改判重画。"""
    p, mod = proj
    per = {k: "是" for k, _ in mod.QUESTIONS}
    per["无错字"] = "否"
    out = "\n".join("Q%d: %s —— 依据" % (i + 1, per[k])
                    for i, (k, _) in enumerate(mod.QUESTIONS)) + "\n结论: 放行\n"

    class R:
        stdout = out
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: R())
    got = mod.review_one({"图名": "x", "正文": "y",
                          "路径": p / "素材库" / "AI生图" / "01_流程图.png"})
    assert got["结论"] == "重画"


def test_codex_invocation_separates_images_from_prompt(proj, monkeypatch):
    """`-i` 是变长参数：图片列表与提示词之间必须有 `--`，否则提示词被当成图片路径，
    codex 转去读 stdin、空输入退出——踩过一次，九张图全部「复核失败」。"""
    p, mod = proj
    seen = {}

    class R:
        stdout = "\n".join("Q%d: 是 —— 依据" % i for i in range(1, len(mod.QUESTIONS) + 1)) \
                 + "\n结论: 放行\n"
    monkeypatch.setattr(mod.subprocess, "run",
                        lambda cmd, **k: (seen.setdefault("cmd", cmd), R())[1])
    mod.review_one({"图名": "x", "正文": "y",
                    "路径": p / "素材库" / "AI生图" / "01_流程图.png"})
    cmd = seen["cmd"]
    assert "--" in cmd and cmd.index("-i") < cmd.index("--") < len(cmd) - 1


def test_context_covers_whole_section_not_just_neighbouring_lines(proj):
    """证据窗按节取：同节另一个小点里的术语也要给到复核方。

    只取前后几行栽过一次假阳性——图上引出的「摆动幅度」写在同节的下一个小点里，
    窗口没截到，复核方据此判「图上出现正文没有的指标名」，把好图判了重画。
    """
    p, mod = proj
    (p / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n"
        "### 5.3 热惯性传递\n"
        "#### （2）时间常数标定\n"
        "时间常数由冷冻水系统的热容与换热能力标定。\n\n"
        "[IMAGE_ASSET: 素材库/AI生图/01_流程图.png | 合成流程图]\n\n"
        "#### （3）摆动幅度\n"
        "摆动幅度为年均折算误差的上界。\n"
        "### 5.4 另一节\n"
        "本节内容与该图无关，不该进入证据窗。\n",
        encoding="utf-8")
    ctx = mod.collect()[0]["正文"]
    assert "热容与换热能力" in ctx        # 同节上文
    assert "摆动幅度为年均折算误差的上界" in ctx  # 同节下文，旧窗口截不到
    assert "不该进入证据窗" not in ctx     # 邻节不进来


def test_order_question_carries_materiality_clause(proj):
    """次序题必须带「肉眼可辨」的限定，否则复核方会按像素级判，把瑕疵当硬伤。

    栽过一次：两点相差 0.0015、占纵轴跨度 0.4%、且各自标了准确数值，被判重画。
    """
    _, mod = proj
    q = dict(mod.QUESTIONS)["次序一致"]
    assert "百分之二" in q and "标出准确数值" in q


def test_chapter_level_figure_gets_whole_chapter_as_evidence(proj):
    """章引言里的总览图不在任何 5.x 节内，证据窗必须放到整章。

    栽过一次：整体技术路线图坐在 5.1 之前，按节取只截到章引言，
    而图上的「适用区间」写在 5.2 里，复核方据此判「出现正文没有的名称」。
    """
    p, mod = proj
    (p / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n"
        "本章分三段展开。\n\n"
        "[IMAGE_ASSET: 素材库/AI生图/01_流程图.png | 整体技术路线图]\n\n"
        "### 5.1 计量\n"
        "此处给出请求级归集。\n"
        "### 5.2 标度\n"
        "此处给出适用区间与空载标定。\n",
        encoding="utf-8")
    ctx = mod.collect()[0]["正文"]
    assert "本章分三段展开" in ctx
    assert "适用区间与空载标定" in ctx   # 后面几节的术语也要给到


def test_only_filter_limits_what_gets_reviewed(proj, monkeypatch):
    """改了闸之后只重核受影响的那张，别把好图重烧一遍。"""
    p, mod = proj
    called = []
    monkeypatch.setattr(mod, "review_one",
                        lambda f: called.append(f["图名"]) or {"结论": "放行", "逐条": {}})
    mod.main(["--run", "--only", "不存在的名字"])
    assert called == []
    mod.main(["--run", "--only", "01_流程图"])
    assert called == ["归集流程图"]


def test_arrow_question_exempts_flow_direction_arrows(proj):
    """箭头题必须放过流向指示箭头，否则每张管路图、剖视图都会被判重画。

    栽过一次：管路系统图上标「净烟气流向」的三个箭头按惯例指向开阔处，
    被判成「箭头指向空白」——那是流向箭头的正常画法，不是缺陷。
    """
    _, mod = proj
    q = dict(mod.QUESTIONS)["箭头落框"]
    assert "流向指示箭头不在此列" in q


def test_ch6_figure_also_gets_the_same_pillar_ch5_section(proj):
    """第 6 章实施例图画的是第 5 章定义的构件，证据窗要按支柱把两章接起来。

    栽过一次：实景图上标「配氨总管」，该名定义在 5.3 节，而窗口只给了 6.3 节，
    复核方据此判「图上出现正文没有的名称」，把好图打回。
    """
    p, mod = proj
    (p / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n"
        "### 5.3 配氨结构 [P3]\n"
        "支管自配氨总管分出，其上设可调配氨阀。\n"
        "### 5.1 无关节 [P1]\n"
        "本节与该图无关。\n", encoding="utf-8")
    (p / "草稿" / "06_实施例.md").write_text(
        "## 6.实施例\n"
        "### 6.3 配氨结构的实施 [P3]\n"
        "分区与相位取值见下。\n\n"
        "[IMAGE_ASSET: 素材库/AI生图/01_流程图.png | 配氨支管实景图]\n",
        encoding="utf-8")
    ctx = [f for f in mod.collect() if f["图名"] == "配氨支管实景图"][0]["正文"]
    assert "分区与相位取值见下" in ctx          # 本节
    assert "配氨总管" in ctx                    # 同支柱的第 5 章节
    assert "本节与该图无关" not in ctx          # 别的支柱不进来


def test_bypass_question_exempts_parallel_split_topology(proj):
    """绕过题必须放过分流与并联拓扑，否则每张工艺回路图都会被判重画。

    栽过一次：两级磁选并联回收，一级的磁性产物直接返床、二级只处理一级的非磁性物，
    被判成「绕过二级磁选」——那是正常的分流拓扑，不是流程被短路。
    """
    _, mod = proj
    q = dict(mod.QUESTIONS)["无绕过"]
    assert "分流不算绕过" in q and "同一股物料" in q


def test_redraw_prints_the_reason_of_the_failed_item(proj, capsys):
    """判重画时必须打出**答「否」那一条**的理由。此前只写死打印 Q2/Q3，
    真因（这里是第 6 问「次序一致」）看不到，只能盲改提示词重画。"""
    p, mod = proj
    per = {k: "是" for k, _ in mod.QUESTIONS}
    per["次序一致"] = "否"
    why = ["Q%d %s：%s" % (i, k, "丙组右柱画得比左柱矮" if k == "次序一致" else "无问题")
           for i, (k, _) in enumerate(mod.QUESTIONS, 1)]
    sha = mod._sha(p / "素材库" / "AI生图" / "01_流程图.png")
    (p / "素材库" / "AI生图" / "审图记录.json").write_text(json.dumps(
        {"复核": {"01_流程图.png": {"图名": "x", "sha256": sha, "逐条": per,
                                   "结论": "重画", "依据": why}}},
        ensure_ascii=False), encoding="utf-8")
    assert mod.main([]) == 1
    out = capsys.readouterr().out
    assert "丙组右柱画得比左柱矮" in out
    assert "无问题" not in out          # 答「是」的条目不刷屏


def test_codex_failure_is_reported_as_such(proj, monkeypatch):
    """codex 本身没跑起来（未登录/断网）要照实报，不能说成「第 1 问未按格式作答」。"""
    p, mod = proj

    class R:
        stdout, stderr, returncode = "", "not logged in", 1
    monkeypatch.setattr(mod, "_codex_cmd", lambda: ["codex"])
    monkeypatch.setattr(mod.subprocess, "run", lambda cmd, **k: R())
    got = mod.review_one({"图名": "x", "正文": "y",
                          "路径": p / "素材库" / "AI生图" / "01_流程图.png"})
    assert got["结论"] == "复核失败" and "调用失败" in got["原因"]
    assert "not logged in" in got["原文"]


def test_codex_path_honours_env_override(proj, monkeypatch, tmp_path):
    """写死 node 版本号的路径一升级就哑；环境变量要能接管。"""
    p, mod = proj
    fake = tmp_path / "codex.js"
    fake.write_text("")
    monkeypatch.setenv("CODEX_BIN", str(fake))
    assert mod._codex_cmd() == ["node", str(fake)]


def test_lead_in_sentence_is_handed_to_the_reviewer(proj, monkeypatch):
    """图改了引出句没改，只有同时看见图与那一句话才查得出——那一句必须单独递给复核者。"""
    p, mod = proj
    fig = mod.collect()[0]
    assert fig["引出句"] == "归集流程如下图所示。"
    seen = {}

    class R:
        stdout = "\n".join("Q%d: 是 —— 依据" % i for i in range(1, len(mod.QUESTIONS) + 1)) + "\n结论: 放行\n"
    monkeypatch.setattr(mod, "_codex_cmd", lambda: ["codex"])
    monkeypatch.setattr(mod.subprocess, "run", lambda cmd, **k: (seen.setdefault("cmd", cmd), R())[1])
    got = mod.review_one(fig)
    assert "归集流程如下图所示。" in seen["cmd"][-1] and "引出句一致" in got["逐条"]


def test_old_records_stay_valid_but_are_flagged(proj, capsys):
    """加新问不许让历史项目集体翻红，但要提示记录早于新判据。"""
    p, mod = proj
    per = {k: "是" for k, _ in mod.QUESTIONS if k != "引出句一致"}
    _write_record(p, mod, mod._sha(p / "素材库" / "AI生图" / "01_流程图.png"), per=per)
    assert mod.main([]) == 0
    assert "引出句一致" in capsys.readouterr().out


def test_prefix_lookalike_answers_are_not_accepted(proj, monkeypatch):
    """「是非不明」不是「是」，「放行不了」不是「放行」。"""
    p, mod = proj

    class R:
        returncode = 0
        stdout = "\n".join("Q%d: 是非不明" % i for i in range(1, len(mod.QUESTIONS) + 1)) + "\n结论: 放行不了\n"
    monkeypatch.setattr(mod, "_codex_cmd", lambda: ["codex"])
    monkeypatch.setattr(mod.subprocess, "run", lambda cmd, **k: R())
    got = mod.review_one(mod.collect()[0])
    assert got["结论"] == "复核失败"


def test_nonzero_exit_is_failure_even_with_stdout(proj, monkeypatch):
    p, mod = proj

    class R:
        returncode, stderr = 2, "boom"
        stdout = "\n".join("Q%d: 是 —— 依据" % i for i in range(1, len(mod.QUESTIONS) + 1)) + "\n结论: 放行\n"
    monkeypatch.setattr(mod, "_codex_cmd", lambda: ["codex"])
    monkeypatch.setattr(mod.subprocess, "run", lambda cmd, **k: R())
    assert mod.review_one(mod.collect()[0])["结论"] == "复核失败"


def test_changed_lead_in_invalidates_record(proj, capsys):
    """图片字节没变、引出句改了：「引出句一致」的旧结论不再成立。"""
    p, mod = proj
    fig = mod.collect()[0]
    per = {k: "是" for k, _ in mod.QUESTIONS}
    (p / "素材库" / "AI生图" / "审图记录.json").write_text(json.dumps(
        {"复核": {"01_流程图.png": {"sha256": mod._sha(fig["路径"]), "引用摘要": mod._ref_digest(fig),
                                   "逐条": per, "结论": "放行"}}}, ensure_ascii=False), encoding="utf-8")
    assert mod.main([]) == 0
    d = p / "草稿" / "05_技术方案.md"
    d.write_text(d.read_text(encoding="utf-8").replace("归集流程如下图所示", "结算流程如下图所示"), encoding="utf-8")
    capsys.readouterr()
    assert mod.main([]) == 1
    assert "引出句" in capsys.readouterr().out


def test_lead_in_survives_blank_lines(proj):
    p, mod = proj
    lines = ["## 5.技术方案", "归集流程如下图所示。", "", "", "", "", "", "", "[IMAGE_ASSET: a.png | x]"]
    assert mod._lead_in(lines, 8) == "归集流程如下图所示。"


def test_failed_record_is_retried_on_run(tmp_path, monkeypatch):
    """上次调用失败的记录，--run 必须重跑（曾因跳过而反复复读 out of credits）。"""
    import check_figure_review as cfr
    src = (Path(cfr.__file__)).read_text(encoding="utf-8")
    assert 'old.get("结论") != "复核失败"' in src


def test_codex_fail_reason_surfaces_credit_exhaustion():
    import check_figure_review as cfr
    msg = cfr.codex_fail_reason(1, "hook: x\nERROR: Your workspace is out of credits. Ask your workspace owner\n")
    assert "out of credits" in msg and "额度" in msg
    assert cfr.codex_fail_reason(2, "") == "codex 调用失败（退出码 2）"
