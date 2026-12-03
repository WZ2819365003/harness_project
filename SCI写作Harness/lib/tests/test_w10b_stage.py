"""W10-B · 阶段表登记 S1_5「文献检索与知识库」、`{project}/…` 规则输入、S1_5 在夹具上真跑。

| 钉住什么 | 反例 |
|---|---|
| S1_5 在 S1 之后、S2 之前；v2 字段齐（products / rule_inputs / pre_gate_builders / gates） | S2 的闭包不含知识库，改了笔记 S2 照旧 PASS |
| `{project}/<路径>` 规则输入以**项目根**为基进指纹 | 写成 `config/positioning.md` 被解析到 harness 根下，永远 MISSING |
| check_kb 读的 `paper/refs.bib`（S2 产物）经 `{project}/paper/refs.bib` 进 S1_5 指纹；正文不进 | refs.bib 加了条目 S1_5 不失效；或改一句正文把 S1_5–S4 全冲成 STALE |
| `bib/kb_index.json` 是可重建索引（确定性、由 `bib/kb/**` 派生） | 构建器格式一改全链 STALE |
| S1_5 在知识库为空的夹具上 PASS 带缺口（review 1），补齐笔记后 0 | — |
"""
from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

import pytest

from core import state as st
from core.state import load_stage_table

import scripts.harness_run as harness_run
from test_2a_a1_chain import prepare_synthetic
from w10b_helpers import read_json, write_json, write_kb_entry

S1_5_PRODUCTS = ("bib/queries.json", "bib/candidates.json", "bib/kb/**", "bib/kb_index.json")


def test_s1_5_is_registered_between_s1_and_s2():
    t = load_stage_table()
    ids = t.ids
    assert ids.index("S1") < ids.index("S1_5") < ids.index("S2")
    s = t.stage("S1_5")
    assert s.name == "文献检索与知识库" and s.enabled
    assert s.depends == ("S1",)
    assert s.products == S1_5_PRODUCTS
    assert s.gates == ("check_kb.py",)
    assert s.pre_gate_builders == ("build_kb_index.py",)
    assert s.post_pass_builders == ()
    for item in ("{project}/config/positioning.md", "{project}/config/claims.json", "{project}/paper/refs.bib",
                 "assets/contracts/阶段表.json", "assets/schemas/queries.schema.json",
                 "assets/schemas/candidates.schema.json", "assets/schemas/kb_meta.schema.json",
                 "assets/journals/*/*/exemplar_profile.json"):
        assert item in s.rule_inputs, item


def test_s2_closure_includes_s1_5_products():
    t = load_stage_table()
    assert "S1_5" in t.stage("S2").hard_depends
    assert all(p in t.closure_products("S2") for p in S1_5_PRODUCTS)
    assert t.ancestors("S2") == ["S0", "S1", "S1_5"]
    assert "S1_5" in t.descendants("S1") and "S1_5" not in t.descendants("S2")


def test_kb_index_is_a_rebuildable_index():
    assert "bib/kb_index.json" in load_stage_table().rebuildable_indexes


def test_s5_gates_include_check_style_when_it_exists():
    """W10-A 的文风闸由 W10-B 统一登记：紧跟 check_numbers.py；`--source sections`——S5 的闸只读 S5 闭包里的
    正文与 refs.bib，不读 S6 后置构建器写的 build/docx/flat.tex（不在 S5 指纹里）。画像进 S5 规则输入。"""
    s5 = load_stage_table().stage("S5")
    scripts = [st.gate_argv(g)[0] for g in s5.gates]
    if (st.paths.HARNESS_ROOT / "lib" / "scripts" / "check_style.py").is_file():
        i = scripts.index("check_style.py")
        assert i == scripts.index("check_numbers.py") + 1
        assert st.gate_argv(s5.gates[i]) == ("check_style.py", "--source", "sections")
        assert "assets/journals/*/*/exemplar_profile.json" in s5.rule_inputs
    else:
        assert "check_style.py" not in scripts


# ——————————————————————————— {project}/… 规则输入 ———————————————————————————

def one_stage_table(rule_inputs):
    stage = st.Stage(id="S0", name="S0", enabled=True, depends=(), soft_depends=(), products=(), gates=(),
                     rule_inputs=tuple(rule_inputs))
    return st.StageTable(version=2, rebuildable_indexes=(), stages=(stage,))


def test_project_token_resolves_under_the_project_root(tmp_project):
    root = tmp_project("bib")
    table = one_stage_table(["{project}/config/positioning.md", "{project}/bib/nothing.json",
                             "{project}/bib/confirmations/*.txt"])
    pairs = dict(st.rule_input_pairs("S0", root=root, table=table))
    assert pairs["{project}/config/positioning.md"] == st._sha256_file(root / "config" / "positioning.md")
    assert pairs["{project}/bib/nothing.json"] == st.MISSING
    assert "{project}/bib/confirmations/ke2017.txt" in pairs
    before = st.rule_inputs_digest("S0", root=root, table=table)
    (root / "config" / "positioning.md").write_text("改了\n", encoding="utf-8")
    assert st.rule_inputs_digest("S0", root=root, table=table) != before


def test_refs_bib_edit_stales_s1_5_but_section_edit_does_not(tmp_project):
    dag = tmp_project("dag")
    before = st.rule_inputs_digest("S1_5", root=dag)
    p = dag / "paper" / "sections" / "experiments.tex"
    p.write_text(p.read_text(encoding="utf-8") + "\n% 改一句正文\n", encoding="utf-8")
    assert st.rule_inputs_digest("S1_5", root=dag) == before
    b = dag / "paper" / "refs.bib"
    b.write_text(b.read_text(encoding="utf-8") + "\n@misc{new2026, title={x}, year={2026}}\n", encoding="utf-8")
    assert st.rule_inputs_digest("S1_5", root=dag) != before


# ——————————————————————————— dag 夹具上的传播 ———————————————————————————

def dag_table():
    full = load_stage_table()
    return dataclasses.replace(full, stages=tuple(dataclasses.replace(s, rule_inputs=()) for s in full.stages))


def test_kb_note_change_stales_s1_5_and_downstream_only(tmp_project):
    dag = tmp_project("dag")
    table = dag_table()
    notes = next((dag / "bib" / "kb").glob("*/notes.md"))
    notes.write_text(notes.read_text(encoding="utf-8") + "\n补一句\n", encoding="utf-8")
    for slot in ("review", "submission"):
        cur = st.status(root=dag, table=table)
        stale = [sid for sid in table.ids if cur[sid][slot]["status"] == "STALE"]
        assert stale == ["S1_5", "S2", "S2_5", "S3", "S4", "S5", "S6", "S7", "S8"], slot
        assert cur["S0"][slot]["status"] == cur["S1"][slot]["status"] == "PASS"


def test_rebuilding_kb_index_stales_nothing(tmp_project):
    dag = tmp_project("dag")
    table = dag_table()
    (dag / "bib" / "kb_index.json").write_text('{"version": 1, "entries": {}}\n', encoding="utf-8")
    cur = st.status(root=dag, table=table)
    assert {cur[s][slot]["status"] for s in table.ids for slot in ("review", "submission")} == {"PASS"}


def test_migrate_gives_s1_5_blank_slots():
    from scripts.migrate_stages import convert

    v1 = {"S0": {"status": "PASS", "fingerprint": "0" * 64, "target": "review",
                 "summary": {"target": "review", "block": 0, "gap": 0, "warn": 0, "eligible": True,
                             "gap_ids": [], "warn_rules": []}}}
    doc, notes = convert(v1, load_stage_table())
    assert doc["S1_5"] == {"review": st.blank_slot(), "submission": st.blank_slot()}


# ——————————————————————————— S1_5 真跑（真 runner、真闸） ———————————————————————————

QUERIES = {"version": 1, "written_by": "test", "written_on": "2026-09-27",
           "basis": ["config/positioning.md", "config/claims.json"],
           "queries": [{"id": "q1", "text": "holiday load forecasting", "lang": "en"}]}


def s1_5_inputs(root: Path) -> None:
    write_json(root / "bib" / "queries.json", QUERIES)
    write_json(root / "bib" / "candidates.json", {"version": 1, "candidates": []})


def test_s1_5_passes_with_gaps_on_empty_kb_then_clean(tmp_project, capsys):
    root = prepare_synthetic(tmp_project)
    shutil.rmtree(root / "bib" / "kb")                                     # A1 链的准备会写齐知识库；这里要空的
    s1_5_inputs(root)
    for sid in ("S0", "S1"):
        assert harness_run.main(["run", sid, "--target", "review"]) in (0, 1)
    rc = harness_run.main(["run", "S1_5", "--target", "review"])
    out = capsys.readouterr().out
    assert rc == 1, out
    doc = read_json(root / "台账" / "stages.json")
    slot = doc["S1_5"]["review"]
    assert slot["status"] == "PASS" and slot["summary"]["eligible"] is False
    # gap_ids 合并 Gap.gap_id 与 gap 级 finding 的 rule（state.summarize 的口径）
    assert sorted(slot["summary"]["gap_ids"]) == ["kb_note_missing", "kb_note_missing:csg2026",
                                                   "kb_note_missing:hyndman2006", "kb_note_missing:ke2017"]
    assert read_json(root / "bib" / "kb_index.json")["entries"] == {}        # 闸前构建器写了索引
    # 下游同槽继承缺口
    assert harness_run.main(["run", "S2", "--target", "review"]) == 1
    capsys.readouterr()
    assert "upstream_gap:S1_5" in read_json(root / "台账" / "stages.json")["S2"]["review"]["summary"]["gap_ids"]

    write_kb_entry(root, "hyndman2006", doi="10.1016/j.ijforecast.2006.03.001", title="Another look", year=2006)
    write_kb_entry(root, "ke2017", doi=None, title="LightGBM", year=2017)
    write_kb_entry(root, "csg2026", doi=None, title="赛题说明", year=2026, license="internal-material",
                   source_url="file:bib/materials/csg2026_赛题说明_摘录.txt")
    assert st.status(root=root)["S1_5"]["review"]["status"] == "STALE"      # 知识库进了 S1_5 的指纹
    assert st.status(root=root)["S2"]["review"]["status"] == "STALE"
    rc = harness_run.main(["run", "S1_5", "--target", "review"])
    out = capsys.readouterr().out
    assert rc in (0, 1), out                                               # 只可能剩 warn（近 5 年占比随年份变）
    assert read_json(root / "台账" / "stages.json")["S1_5"]["review"]["summary"]["gap"] == 0
    idx = read_json(root / "bib" / "kb_index.json")
    assert sorted(idx["entries"]) == ["csg2026", "hyndman2006", "ke2017"]
    assert st.eligibility(root=root)["review"]["S1_5"] is True
