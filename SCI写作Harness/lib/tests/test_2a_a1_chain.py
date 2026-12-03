"""2A · 验收 A1 整链（切片 2 §4 A1）：真阶段表 v2、真 runner CLI、合成夹具、**真闸**。

review 全链 PASS 之后 `run S5 --target submission` → `upstream_not_passed`（S3/S4 在 submission 槽
非 PASS）退 2，**review 槽原封不动、不再需要复位**。

2A 写这条时 6 个闸（`check_bib`、`check_figure_spec`、`check_figure_style`、`review_figures`、
`review_judgment`、`check_citations`）还没交付，用的是影子 harness 树里的「恒 ok」桩；2F（计划 §9-10 /
§12.6-14）把桩换回**真闸**：S2 的文献产物取自 2E 夹具 `fixtures/bib` 的离线基线（`verify_bib --offline`
+ 夹具里的**模拟**人工确认文件——设计稿 §3.6：模拟确认只允许在测试夹具里），S3/S4 用空图规格与空 manifest
（style_version = 契约版本），S5 的节级复核没有记录 → 真闸记缺口 `section_review_missing:*`（review 1）。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from core import paths
from core import state as st

import scripts.harness_run as harness_run
from d2_helpers import run_script
from d3_helpers import prepared
from test_schemas import check

FIXTURES = Path(__file__).resolve().parent / "fixtures"

#: 从 2E 夹具复制的 S2 产物（refs.bib、核验缓存、模拟确认与材料、定位表）。
BIB_FILES = ("paper/refs.bib", "config/positioning.md", "bib/cache", "bib/confirmations", "bib/materials")


def _style_version() -> str:
    from figure_kit.spec import contract_version

    return contract_version()


#: 各阶段的非 glob 产物里，合成夹具没有的：放最小合法内容（真闸照常判它们）。
def placeholders() -> dict[str, str]:
    return {
        "config/symbols.json": '{"version": 1, "symbols": []}\n',   # 2B：J8 preflight 的必需输入
        "figures/figure_spec.json": '{"version": 1, "figures": []}\n',
        "figures/src/make_figures.py": "# 本链没有图（S4 产物占位）\n",
        "figures/figure_manifest.json": json.dumps(
            {"version": 1, "style_version": _style_version(), "figures": []}) + "\n",
    }


#: W10-B：S1_5 的非 glob 产物（检索式、候选）与 refs.bib 三条的知识库笔记——链上 S1_5 干净，S2 资格不受影响。
S1_5_QUERIES = {"version": 1, "written_by": "A1 链夹具", "written_on": "2026-09-27",
                "queries": [{"id": "q1", "text": "load forecasting accuracy measures", "lang": "en"}]}


def prepare_kb(root: Path) -> None:
    from w10b_helpers import write_json, write_kb_entry

    write_json(root / "bib" / "queries.json", S1_5_QUERIES)
    write_json(root / "bib" / "candidates.json", {"version": 1, "candidates": []})
    write_kb_entry(root, "hyndman2006", doi="10.1016/j.ijforecast.2006.03.001",
                   title="Another look at measures of forecast accuracy", year=2006,
                   source_url="https://doi.org/10.1016/j.ijforecast.2006.03.001")
    write_kb_entry(root, "ke2017", doi=None, title="LightGBM", year=2017,
                   source_url="https://papers.nips.cc/paper/6907", license="unknown")
    write_kb_entry(root, "csg2026", doi=None, title="赛题说明", year=2026, license="internal-material",
                   source_url="file:bib/materials/csg2026_赛题说明_摘录.txt")


def prepare_synthetic(tmp_project) -> Path:
    root = prepared(tmp_project, "synthetic")                    # + build_ledger
    assert run_script("build_evidence_tex")[0] == 0
    (root / "config" / "method_facts.json").write_text(json.dumps({"version": 1, "facts": []}), encoding="utf-8")
    assert run_script("build_method_facts_tex")[0] == 0          # 2G：S1 products += paper/method_facts.tex
    for rel in BIB_FILES:
        src, dst = FIXTURES / "bib" / rel, root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if src.is_dir() else shutil.copyfile)(src, dst)
    for rel, text in placeholders().items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    # 2E 夹具的离线基线：verify_bib --offline → 两条人工确认 → 一条论断确认（夹具 README）
    for script, argv in (("verify_bib", ["--offline"]), ("bib_confirm", ["--key", "csg2026"]),
                         ("bib_confirm", ["--key", "ke2017"]),
                         ("bib_confirm", ["--key", "hyndman2006", "--claims-only"])):
        code, res = run_script(script, argv)
        assert code == 0, (script, argv, res)
    prepare_kb(root)
    return root


def slots(root) -> dict:
    return json.loads((root / "台账" / "stages.json").read_text(encoding="utf-8"))


CHAIN = ("S0", "S1", "S1_5", "S2", "S2_5", "S3", "S4", "S5")   # W10-B：S1_5 在 S1 与 S2 之间


def test_a1_submission_probe_is_upstream_not_passed_and_needs_no_reset(tmp_project, capsys):
    root = prepare_synthetic(tmp_project)
    for name in ("check_bib.py", "check_figure_spec.py", "check_figure_style.py", "review_figures.py",
                 "review_judgment.py", "check_citations.py"):
        assert (paths.HARNESS_ROOT / "lib" / "scripts" / name).is_file()   # 真闸，不再有桩

    codes = {}
    for sid in CHAIN:
        codes[sid] = harness_run.main(["run", sid, "--target", "review"])
    out = capsys.readouterr().out
    assert all(c in (0, 1) for c in codes.values()), (codes, out)
    cur = st.status(root=root)
    assert [cur[s]["review"]["status"] for s in CHAIN] == ["PASS"] * len(CHAIN)
    assert all(cur[s]["submission"]["status"] == "PENDING" for s in CHAIN)
    before = slots(root)["S5"]["review"]

    rc = harness_run.main(["run", "S5", "--target", "submission"])
    out = capsys.readouterr().out
    assert rc == 2, out
    assert "upstream_not_passed" in out and "upstream_target_mismatch" not in out
    doc = slots(root)
    check("stages.v2.schema.json", doc)
    assert doc["S5"]["review"] == before                        # 不再需要复位
    assert doc["S5"]["submission"]["status"] == "FAIL"
    assert st.status(root=root)["S5"]["review"]["status"] == "PASS"

    # 缺口清单：review 一份（S2.5 起每次 run 后写）、submission 一份（被挡住的 run 也写）
    review_md = (root / "输出" / "证据缺口清单.review.md").read_text(encoding="utf-8")
    assert "preflight_missing:J8" in review_md and "S2_5 · S3（经 S2_5）" in review_md
    assert (root / "输出" / "证据缺口清单.submission.md").is_file()

    # 资格：review 槽 S0–S2 干净（S0 只有 warn；S1_5 知识库齐全）→ 合格；S2.5 起带缺口 → 不合格（PASS ≠ eligible）；
    # submission 槽没跑 → 全不合格
    elig = st.eligibility(root=root)
    assert [s for s in CHAIN if elig["review"][s]] == ["S0", "S1", "S1_5", "S2"]
    assert not any(elig["submission"].values())
