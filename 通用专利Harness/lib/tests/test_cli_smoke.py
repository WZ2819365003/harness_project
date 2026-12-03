"""CLI 冒烟：对每一道闸门脚本的**命令行入口**跑一遍，干净稿通过、坏稿报红。

上一轮事故：`check_formula_sanity.py` 的 `main()` 里一行 `return 1` 缩进丢了，
该闸对任何稿子都静默返回 1；450 个函数级测试全绿，因为几乎没有测试走 CLI 入口
（`subprocess` 调真实脚本，而不是 `import` 后调函数）。本文件专补这一层。

做法：`clean_project` 是一个 module 级 fixture，在 `tmp_path_factory` 下用
`PATENT_PROJECT` 环境变量钉住（不碰 `.current_project`、不进 `projects/`），
跑一遍与 `test_e2e_smoke.py` 相同的六阶段流水线，落到一个**能通过全部闸门**的
最小项目。正例用例直接在这份干净项目上跑各闸的 CLI；反例用例先
`shutil.copytree` 出一份私有副本，再注入该闸该拦的最小缺陷，绝不改动共享项目
或 `fixtures/小样本` 本身。

PNG 造图、授权前景分析表填写、图占位回填三个辅助函数直接从 `test_e2e_smoke.py`
里取（`importlib` 按文件路径加载，不依赖 pytest 的 sys.path 插入顺序），不重复
实现。
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "lib" / "scripts"
FIX = Path(__file__).resolve().parent / "fixtures"

# ── 复用 test_e2e_smoke.py 的造图 / 填表 / 回填函数（不重新实现） ──────────
_spec = importlib.util.spec_from_file_location(
    "_cli_smoke_e2e_helpers", Path(__file__).resolve().parent / "test_e2e_smoke.py")
_e2e = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_e2e)

HAVE_NODE = shutil.which("node") is not None
try:
    import docx  # noqa: F401
    HAVE_DOCX = True
except ImportError:
    HAVE_DOCX = False

requires_node = pytest.mark.skipif(not HAVE_NODE, reason="node 不可用，跳过依赖 generate_docx.js 的用例")
requires_docx = pytest.mark.skipif(not HAVE_DOCX, reason="python-docx 不可用，跳过依赖 docx 的用例")


def run(script: str, *args: str, project, timeout: int = 60) -> tuple[int, str]:
    """跑一个 CLI 脚本；用 PATENT_PROJECT 钉住项目根，不碰 `.current_project`。"""
    exe = ["node"] if script.endswith(".js") else [sys.executable]
    env = os.environ.copy()
    env["PATENT_PROJECT"] = str(project)
    r = subprocess.run(exe + [str(SCRIPTS / script), *args],
                       capture_output=True, text=True, cwd=str(ROOT), env=env, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


# ─────────────────────────── 建干净项目 ───────────────────────────────────

def _build_clean_project(proj: Path) -> None:
    for sub in ("inputs", "config", "草稿", "输出", "素材库"):
        (proj / sub).mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIX / "小样本_config.json", proj / "config" / "项目配置.json")
    shutil.copy2(FIX / "小样本_大纲.md", proj / "草稿" / "00_大纲.md")
    for f in sorted((FIX / "小样本").glob("*.md")):
        shutil.copy2(f, proj / "草稿" / f.name)

    # check_figure_diversity 读 assets/presets/配图骨架黑名单.md；小样本原图名
    # 「循环水泵群能效调节全链路示意图」的骨架「全链路|全链路示意图」恰好在册
    # （被判定为模板腔），这不是脚本的 bug——只是共享 fixture 的图名撞了黑名单，
    # 换一个不落在版面型图型词表里的图名即可，不影响其它闸（大纲与正文的图名
    # 允许不同，装配对账按标记数不按图名文本比对）。
    ch6 = proj / "草稿" / "06_实施例.md"
    t6 = ch6.read_text(encoding="utf-8")
    assert "循环水泵群能效调节全链路示意图]" in t6
    t6 = t6.replace("循环水泵群能效调节全链路示意图]", "循环水泵群能效调节现场实景图]")
    # 给数值复算闸挂一个可复算的干净事实（装机功率合计，见下面的台账）
    t6 = t6.rstrip("\n") + "\n\n三条支路的装机功率合计为3400千瓦。\n"
    ch6.write_text(t6, encoding="utf-8")

    # check_formula_sanity 发现（详见本文件末尾的 test_formula_sanity_unicode_greek_vs_latex_symbol_bug）：
    # 共享 fixture 里 Q_{cor}/Q_{mea}/P_{total} 三个公式符号从未在正文命名过，
    # rho_{ref}/eta_i 虽有定义句，但定义句用的是裸 Unicode 希腊字母（ρref／ηi），
    # 检查器的符号归一只把反斜杠 LaTeX 命令 `\rho`→`rho`，不认 Unicode 字符，
    # 于是两处合法定义句也被判"未定义"。这里给干净项目的私有副本把这几处都
    # 显式补全（用与公式一致的 $…$ 记号），不是绕过判据——是把内容真正写完整。
    ch5 = proj / "草稿" / "05_技术方案.md"
    t5 = ch5.read_text(encoding="utf-8")
    assert "式中 ρ(T) 为当前介质温度下的密度、ρref 为参比密度，修正系数取值范围为0.96~1.04。" in t5
    t5 = t5.replace(
        "式中 ρ(T) 为当前介质温度下的密度、ρref 为参比密度，修正系数取值范围为0.96~1.04。",
        "式中 $Q_{cor}$ 为密度修正后的流量、$Q_{mea}$ 为按压差换算得到的原始流量，"
        "ρ(T) 为当前介质温度下的密度、$\\rho_{ref}$（即 ρref）为参比密度，"
        "修正系数取值范围为0.96~1.04。",
    )
    assert "其中 Qi 与 Hi 分别为第 i 台泵的流量与扬程、ηi 为该工况下的效率。" in t5
    t5 = t5.replace(
        "其中 Qi 与 Hi 分别为第 i 台泵的流量与扬程、ηi 为该工况下的效率。",
        "其中 $P_{total}$ 为泵群总输送功率，Qi 与 Hi 分别为第 i 台泵的流量与扬程、"
        "$\\eta_i$（即 ηi）为该工况下的效率。",
    )
    ch5.write_text(t5, encoding="utf-8")

    assert run("load_config.py", project=proj)[0] == 0
    run("preprocess.py", project=proj)
    assert run("retrieve_prior_art.py", "--init", project=proj)[0] == 0
    rc, _ = run("retrieve_prior_art.py", "--check", project=proj)
    assert rc == 1          # 待填骨架必须先报红

    p = proj / "config" / "现有技术.md"
    t = p.read_text(encoding="utf-8")
    t = t.replace(
        "## D1 <一句话概括这类现有技术>\n- 技术要点：<现有技术怎么做的>",
        "## D1 泵组工况辨识依赖铭牌参数\n"
        "- 技术要点：按铭牌额定流量与扬程静态换算判断当前工况，不采集运行数据在线校正",
    ).replace(
        "## D2 <一句话概括这类现有技术>\n- 技术要点：<现有技术怎么做的>",
        "## D2 转速分配不考虑管网阻力\n"
        "- 技术要点：按各泵组额定功率或额定流量比例均分转速指令，不建立支路阻力约束模型",
    )
    p.write_text(t, encoding="utf-8")
    assert run("retrieve_prior_art.py", "--check", project=proj)[0] == 0

    rc, out = run("check_outline_coverage.py", project=proj)
    assert rc == 0, out
    rc, out = run("check_pillar_alignment.py", project=proj)
    assert rc == 0, out

    run("build_search_queries.py", "--write", project=proj)
    assert run("analyze_grant_prospect.py", "--init", project=proj)[0] == 0
    rc, _ = run("check_grant_risk.py", project=proj)
    assert rc == 1          # 待填骨架必须先报红
    _e2e._fill_grant_report(proj)
    rc, out = run("check_grant_risk.py", project=proj)
    assert rc == 0, out

    n_fig = _e2e._backfill_figures(proj)
    assert n_fig == 3

    # 数值台账：与上面塞进 06 的那句"装机功率合计3400千瓦"对应
    ledger = {
        "常量": {"a": 1180, "b": 1240, "c": 980},
        "校验项": [{
            "名称": "三条支路装机功率合计",
            "表达式": "a + b + c",
            "容差": 0.5,
            "单位": "千瓦",
            "样本": [{"入": {}, "值": 3400, "出处": "6.1 参与调节的泵组接入情况统计表"}],
        }],
    }
    (proj / "config" / "数值台账.json").write_text(
        json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")

    # 配图复核记录：直接调用 check_figure_review 的 collect()/_sha()/_ref_digest()
    # 生成，而不是手算 sha256/引用摘要——与脚本自己的算法必然一致。
    prev_env = os.environ.get("PATENT_PROJECT")
    os.environ["PATENT_PROJECT"] = str(proj)
    for m in ("_paths", "check_figure_review", "load_config"):
        sys.modules.pop(m, None)
    sys.path.insert(0, str(SCRIPTS))
    try:
        import check_figure_review as cfr
        figs = cfr.collect()
        assert len(figs) == 3
        rec = {"复核": {}}
        for f in figs:
            key = Path(f["资产"]).name
            rec["复核"][key] = {
                "图名": f["图名"], "sha256": cfr._sha(f["路径"]),
                "引用摘要": cfr._ref_digest(f),
                "逐条": {k: "是" for k, _ in cfr.QUESTIONS}, "结论": "放行",
                "复核方式": "codex gpt-5.5 独立上下文", "时间": "2026-09-19 00:00:00",
            }
        (proj / "素材库" / "AI生图" / "审图记录.json").write_text(
            json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        for m in ("_paths", "check_figure_review", "load_config"):
            sys.modules.pop(m, None)
        if prev_env is None:
            os.environ.pop("PATENT_PROJECT", None)
        else:
            os.environ["PATENT_PROJECT"] = prev_env

    if HAVE_NODE:
        rc, out = run("generate_docx.js", project=proj)
        assert rc == 0, out


@pytest.fixture(scope="module")
def clean_project(tmp_path_factory):
    """能通过全部闸门的最小项目；模块内全部正例用例共用，不重建。"""
    proj = tmp_path_factory.mktemp("cli_smoke_clean")
    _build_clean_project(proj)
    return proj


@pytest.fixture(scope="module")
def docx_path(clean_project):
    cands = sorted((clean_project / "输出").glob("*.docx"))
    if not cands:
        pytest.skip("node 不可用，clean_project 没有生成 docx")
    return cands[0]


def _copy_project(clean_project: Path, dst: Path) -> Path:
    proj = dst / "proj"
    shutil.copytree(clean_project, proj)
    return proj


# ═══════════════════════════ 正例：干净稿逐个闸通过 ═══════════════════════

POSITIVE_CASES = [
    pytest.param("check_outline_coverage.py", (), "结构覆盖闸通过", id="outline_coverage"),
    pytest.param("check_pillar_alignment.py", (), "支柱贯通闸通过", id="pillar_alignment"),
    pytest.param("check_grant_risk.py", (), "授权风险闸通过", id="grant_risk"),
    pytest.param("check_draft_scope.py", ("--stage", "final"), "✅", id="draft_scope_final"),
    pytest.param("run_hooks.py", ("--stage", "after_formula"), "未发现问题", id="run_hooks_after_formula"),
    pytest.param("check_formula_sanity.py", (), "公式健全性闸通过", id="formula_sanity"),
    pytest.param("check_example_data.py", (), "数据一致性闸通过", id="example_data"),
    pytest.param("check_numeric_consistency.py", (), "数值复算闸通过", id="numeric_consistency"),
    pytest.param("check_figure_review.py", (), "配图复核闸通过", id="figure_review"),
    pytest.param("check_figure_diversity.py", (), "跨稿配图骨架闸通过", id="figure_diversity"),
    pytest.param("verify_patent.py", ("--final",), "终审门禁通过", id="verify_patent_final"),
    pytest.param("gen_image.py", ("--taskbook",), "没有待生成的", id="gen_image_taskbook_empty"),
    pytest.param("build_writing_tasks.py", ("--chapter", "5", "--write"), "✅", id="build_writing_tasks_ch5"),
    pytest.param("harness_start.py", ("--help",), "usage:", id="harness_start_help"),
]


@pytest.mark.parametrize("script,args,expect", POSITIVE_CASES)
def test_cli_positive(clean_project, script, args, expect):
    rc, out = run(script, *args, project=clean_project)
    assert rc == 0, out
    assert expect in out, out


@requires_node
@requires_docx
def test_acceptance_check_positive(clean_project):
    """acceptance_check.py 正被并行修改（标题措辞会变），只断言 rc 与「验收结论」这个通用字样。"""
    rc, out = run("acceptance_check.py", project=clean_project)
    assert rc == 0, out
    assert "验收结论" in out, out


@requires_node
@requires_docx
def test_check_assembly_positive(clean_project):
    rc, out = run("check_assembly.py", project=clean_project)
    assert rc == 0, out
    assert "装配对账通过" in out, out


@requires_node
@requires_docx
def test_check_table_headers_positive(clean_project, docx_path):
    rc, out = run("check_table_headers.py", str(docx_path), "--min", "0.70", project=clean_project)
    assert rc == 0, out
    assert "达标" in out, out


def test_replay_gates_all_runs_to_completion(clean_project):
    """只读真实 projects/，不写任何项目文件；rc 0 或 1 都算通过（只要求跑完不崩）。"""
    rc, out = run("replay_gates.py", "--all", project=clean_project, timeout=120)
    assert rc in (0, 1), out
    assert out.strip(), "应输出回放结果"


# ═══════════════════════════ 反例：每道闸各配一条最小缺陷 ═══════════════════

def test_outline_coverage_missing_chapter_is_blocked(clean_project, tmp_path):
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "草稿" / "00_大纲.md"
    p.write_text(p.read_text(encoding="utf-8").replace("## 2.所属技术领域\n", ""), encoding="utf-8")
    rc, out = run("check_outline_coverage.py", project=proj)
    assert rc == 1
    assert "缺第 2 章" in out


def test_pillar_alignment_missing_anchor_is_blocked(clean_project, tmp_path):
    """删掉 6.1 的支柱锚——贯通闸必须报红（与 test_e2e_smoke 的反例同款手法）。"""
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "草稿" / "00_大纲.md"
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            "### 6.1 循环水泵群能效协同调节实施 [P1]",
            "### 6.1 循环水泵群能效协同调节实施",
        ),
        encoding="utf-8",
    )
    rc, out = run("check_pillar_alignment.py", project=proj)
    assert rc == 1
    assert "P1" in out and "第 6 章" in out


def test_grant_risk_unresolved_high_risk_is_blocked(clean_project, tmp_path):
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "config" / "授权前景分析.md"
    p.write_text(p.read_text(encoding="utf-8").replace("- 风险等级：中", "- 风险等级：高"),
                encoding="utf-8")
    rc, out = run("check_grant_risk.py", project=proj)
    assert rc == 1
    assert "高风险" in out


def test_draft_scope_outline_label_residue_is_blocked(clean_project, tmp_path):
    """草稿正文行首残留大纲脚手架标签「收束段：」——写后闸必须拦。"""
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "草稿" / "03_背景技术.md"
    t = p.read_text(encoding="utf-8")
    assert "因此，亟需研究一种" in t
    p.write_text(t.replace("因此，亟需研究一种", "收束段：因此，亟需研究一种"), encoding="utf-8")
    rc, out = run("check_draft_scope.py", "--stage", "final", project=proj)
    assert rc == 1
    assert "outline_label_residue" in out


def test_formula_sanity_undefined_symbol_is_blocked(clean_project, tmp_path):
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "草稿" / "05_技术方案.md"
    t = p.read_text(encoding="utf-8").rstrip("\n")
    t += "\n\n[FORMULA: Y_{zzz} = 1]\n"      # 全文无定义的符号
    p.write_text(t + "\n", encoding="utf-8")
    rc, out = run("check_formula_sanity.py", project=proj)
    assert rc == 1
    assert "symbol_undefined" in out and "Y_{zzz}" in out


def test_example_data_sum_mismatch_is_blocked(clean_project, tmp_path):
    """给一张表添一行错的「合计」——分项之和对不上。"""
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "草稿" / "06_实施例.md"
    t = p.read_text(encoding="utf-8")
    needle = "| 三号支路 | 4 | 980 | 8.1 |\n"
    assert needle in t
    t = t.replace(needle, needle + "| 合计 | 14 | 3399 | — |\n")   # 正确合计应为 3400
    p.write_text(t, encoding="utf-8")
    rc, out = run("check_example_data.py", project=proj)
    assert rc == 1
    assert "sum_mismatch" in out


def test_numeric_consistency_ledger_mismatch_is_blocked(clean_project, tmp_path):
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "config" / "数值台账.json"
    ledger = json.loads(p.read_text(encoding="utf-8"))
    ledger["校验项"][0]["样本"][0]["值"] = 9999          # 台账值与公式复算不符
    p.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
    rc, out = run("check_numeric_consistency.py", project=proj)
    assert rc == 1
    assert "数字与公式对不上" in out or "复算" in out


def test_figure_review_missing_record_is_blocked(clean_project, tmp_path):
    proj = _copy_project(clean_project, tmp_path)
    (proj / "素材库" / "AI生图" / "审图记录.json").unlink()
    rc, out = run("check_figure_review.py", project=proj)
    assert rc == 1
    assert "无复核记录" in out


def test_figure_diversity_denylisted_skeleton_is_blocked(clean_project, tmp_path):
    """把图名换回黑名单里的模板腔骨架——跨稿配图骨架闸必须拦，且不依赖历史计数。"""
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "草稿" / "06_实施例.md"
    t = p.read_text(encoding="utf-8")
    assert "循环水泵群能效调节现场实景图]" in t
    p.write_text(t.replace("循环水泵群能效调节现场实景图]", "循环水泵群能效调节全链路示意图]"),
                encoding="utf-8")
    rc, out = run("check_figure_diversity.py", project=proj)
    assert rc == 1
    assert "入册禁用" in out or "配图骨架" in out


def test_verify_patent_leftover_placeholder_is_blocked(clean_project, tmp_path):
    """留一个没回填的 [FIGURE: x] 占位——终审门禁必须拦占位残留。"""
    proj = _copy_project(clean_project, tmp_path)
    p = proj / "草稿" / "06_实施例.md"
    t = p.read_text(encoding="utf-8")
    m = re.search(r"\[IMAGE_ASSET:[^\]]*\]", t)
    assert m
    t = t[:m.start()] + "[FIGURE: 遗留未回填的占位图]" + t[m.end():]
    p.write_text(t, encoding="utf-8")
    rc, out = run("verify_patent.py", "--final", project=proj)
    assert rc == 1


# ═══════════════════════════ 搭建过程中的发现（不是绕过，是记录） ═══════════

# 曾以 xfail(strict) 钉住的真 bug：正文用 Unicode 希腊字母（ρref）定义、公式用 LaTeX（\\rho_{ref}），
# 归一化两侧不一致，合法定义被判「未定义」——连 e2e 用的认可稿样例都中。已在 _flat() 里桥接，转为正式回归。
def test_formula_sanity_unicode_greek_vs_latex_symbol_bug(tmp_path):
    """最小复现：一条公式 + 一句用 Unicode 希腊字母写的定义句，与正文其余内容无关。

    合法定义应当被认：rc=0，且不报 symbol_undefined。
    """
    proj = tmp_path / "repro"
    proj.mkdir()
    draft = tmp_path / "repro.md"
    draft.write_text(
        "## 5.技术方案\n"
        "### 5.1 示例\n"
        "本节给出一个最小复现，用于核验符号定义匹配。\n\n"
        "[FORMULA: Q = \\rho_{ref} \\cdot V]\n\n"
        "式中 ρref 为参比密度，V 为体积，Q 为质量。\n",
        encoding="utf-8",
    )
    rc, out = run("check_formula_sanity.py", str(draft), project=proj)
    assert rc == 0, out
    assert "symbol_undefined" not in out, out
