"""2A · 证据缺口清单（切片 2 §3A-A2 / §6A-6；`core/gap_report.py` + `build_gap_report.py`）
与三处闸的 `owner` 统一文案。

清单规则：按 `gap_id` 去重分组、出现阶段按表序、闭合条件/责任取最早阶段；`upstream_gap:<S>`
展开成 S 的源缺口并合并「出现阶段」（记「经 S」）；S 没有源缺口时保留一行并附 summary.gap_ids；
未重验（STALE/PENDING）阶段在报告头标出；`not_implemented:*` 单独一段。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import gap_report
from core import state as st

import scripts.build_gap_report as build_gap_report  # noqa: F401  （脚本可导入）
from d2_helpers import run_script
from d3_helpers import make_pending, numbers, outline_gate, prepared

OWNER_PENDING = "研究团队（证据核验）"
OWNER_SCOPE = "研究团队（补泛化评估）"


def gap(gid, stage, *, claims=(), closing=None, owner=None):
    return {"gap_id": gid, "blocked_claims": list(claims),
            "closing_condition": closing or f"{stage} 的闭合条件", "owner": owner or f"{stage} 的责任",
            "status": "open", "extra": {"stage": stage}}


def summary(target, gap_ids, gap_n=None, eligible=False):
    return {"target": target, "block": 0, "gap": gap_n if gap_n is not None else len(gap_ids), "warn": 0,
            "eligible": eligible, "gap_ids": list(gap_ids), "warn_rules": []}


@pytest.fixture
def project(tmp_project):
    root = tmp_project("real_t1")
    table = st.load_stage_table()
    state = {sid: {s: st.blank_slot() for s in st.SLOTS} for sid in table.ids}
    for sid in ("S0", "S1", "S2", "S2_5", "S3", "S5"):
        slot = st.blank_slot("PASS")
        slot["fingerprint"] = "0" * 64                       # 故意对不上 → status() 判 STALE
        slot["summary"] = summary("review", [])
        state[sid]["review"] = slot
    state["S2"]["review"]["summary"] = summary("review", ["only_findings_rule"], gap_n=1)
    st.write_state(state, root=root)
    gaps = [
        gap("pending:k1", "S2_5", claims=["C1"], closing="补齐 k1 的核验", owner=OWNER_PENDING),
        gap("scope:C1:k1", "S2_5", claims=["C1"], owner=OWNER_SCOPE),
        gap("not_implemented:journal_scope", "S2_5", owner="未实施（切片 3）"),
        gap("upstream_gap:S2", "S2_5"),                       # S2 在台账里没有 Gap 对象 → 保留一行
        gap("upstream_gap:S2_5", "S3"),
        gap("pending:k1", "S3", claims=["C2"], closing="S3 的说法", owner="待指派"),
        gap("upstream_gap:S3", "S5"),
        gap("forced_upstream:S5", "S5", owner="opus"),
    ]
    (root / "台账" / "gaps.review.json").write_text(
        json.dumps({"version": 2, "target": "review", "gaps": gaps}, ensure_ascii=False), encoding="utf-8")
    return root


def row(rows, gid):
    return next(r for r in rows if r["gap_id"] == gid)


def test_groups_by_gap_id_with_earliest_stage_wins(project):
    data = gap_report.collect(project, "review")
    research = data["research"]
    ids = [r["gap_id"] for r in research]
    assert ids.count("pending:k1") == 1                                   # 去重
    r = row(research, "pending:k1")
    assert r["first_stage"] == "S2_5"
    assert (r["closing_condition"], r["owner"]) == ("补齐 k1 的核验", OWNER_PENDING)   # 取最早阶段
    assert r["blocked_claims"] == ["C1", "C2"]                             # 并集
    apps = [(a["stage"], a["via"]) for a in r["appearances"]]
    # S2_5 自己报、S3 既直接报又经 S2_5 继承（记直接）、S5 经 S3 继承
    assert apps == [("S2_5", None), ("S3", None), ("S5", "S3")]


def test_upstream_gap_is_not_listed_but_expanded(project):
    data = gap_report.collect(project, "review")
    assert not [r for r in data["research"] if r["gap_id"].startswith("upstream_gap:")]
    scope = row(data["research"], "scope:C1:k1")
    assert [(a["stage"], a["via"]) for a in scope["appearances"]] == [("S2_5", None), ("S3", "S2_5"), ("S5", "S3")]
    ni = row(data["not_implemented"], "not_implemented:journal_scope")
    assert [a["stage"] for a in ni["appearances"]] == ["S2_5", "S3", "S5"]
    assert row(data["research"], "forced_upstream:S5")["appearances"] == [
        {"stage": "S5", "via": None, "unverified": True}]


def test_upstream_without_source_gaps_is_kept_with_summary_ids(project):
    data = gap_report.collect(project, "review")
    assert data["unexpanded"] == [{
        "gap_id": "upstream_gap:S2", "stage": "S2_5", "source_stage": "S2",
        "summary_gap_ids": ["only_findings_rule"],
        "closing_condition": "S2_5 的闭合条件", "owner": "S2_5 的责任",
    }]


def test_unverified_stages_are_flagged(project):
    data = gap_report.collect(project, "review")
    # 记录的指纹是假的 → 全部 STALE；S4/S6 从没跑 → PENDING；S7/S8 未实施不列
    assert data["unverified"] == ["S0", "S1", "S1_5", "S2", "S2_5", "S3", "S4", "S5", "S6"]   # W10-B：S1_5 PENDING
    assert all(a["unverified"] for a in row(data["research"], "pending:k1")["appearances"])


def test_rendered_markdown(project):
    text = gap_report.render(gap_report.collect(project, "review"), now="2026-09-23T12:00:00")
    assert text.startswith("# 证据缺口清单 · review")
    assert "不是放行真源" in text
    assert "**未重验（review 槽 STALE/PENDING）：S0、S1、S1_5、S2、S2_5、S3、S4、S5、S6**" in text
    assert "| `pending:k1` | C1、C2 | S2_5（未重验） · S3（未重验） · S5（经 S3）（未重验） | 补齐 k1 的核验 | 研究团队（证据核验） |" in text
    assert "## 未实施的必要检查（not_implemented:*，共 1 条）" in text
    assert text.index("## 研究缺口") < text.index("## 未实施的必要检查")
    assert "upstream_gap:S2_5" not in text.split("### 未能展开的上游缺口")[0]


def test_cli_writes_the_per_target_file(project, capsys):
    code, result = run_script("build_gap_report", ["--target", "review"])
    assert code == 0 and result["execution_status"] == "ok"
    out = project / "输出" / "证据缺口清单.review.md"
    assert out.is_file() and "pending:k1" in out.read_text(encoding="utf-8")
    # 没有 submission 缺口台账也照样出一份（写明「缺口台账尚不存在」）
    code, _ = run_script("build_gap_report", ["--target", "submission"])
    assert code == 0
    text = (project / "输出" / "证据缺口清单.submission.md").read_text(encoding="utf-8")
    assert "缺口台账尚不存在" in text


def test_broken_gaps_file_is_an_error(project):
    (project / "台账" / "gaps.review.json").write_text("{坏", encoding="utf-8")
    code, result = run_script("build_gap_report", ["--target", "review"])
    assert code == 2 and result["execution_status"] == "error"


# ——————————————————————————— 三处闸的 owner 统一文案 ———————————————————————————

def test_readiness_owners(tmp_project, d4_ledger, d4_claims, b2_review_inputs):
    from core.protocol import gate_main
    import io
    import scripts.check_research_readiness as readiness

    root = tmp_project("real_t1")
    d4_ledger(root)
    b2_review_inputs(root)
    d4_claims(root, keep=("C1",), C1={"required_verification_scopes": ["source", "computation", "generalization"]})
    buf = io.StringIO()
    gate_main(readiness.main, ["--target", "review", "--json"], stream=buf)
    owners = {g["gap_id"]: g["owner"] for g in json.loads(buf.getvalue())["gaps"]}
    assert owners["pending:t1.city_monthly.delta"] == OWNER_PENDING
    assert owners["scope:C1:t1.city_monthly.delta"] == OWNER_SCOPE
    # W5：运行期复核由驱动模型做（导出证据包 → 新会话作答 → --ingest），owner 不再写具体模型名
    assert owners["preflight_missing:J1"] == "驱动模型（--run 导出证据包 → 不带写作上下文的新会话作答 → --ingest）"
    assert owners["not_implemented:journal_scope"] == owners["not_implemented:baseline_fairness"] == "未实施（切片 3）"


def test_outline_and_numbers_pending_owner(tmp_project):
    root = prepared(tmp_project, "synthetic")
    make_pending(root)
    for gate in (outline_gate, numbers):
        _, result = gate("review")
        pend = [g for g in result["gaps"] if g["gap_id"].startswith("pending:")]
        assert pend and {g["owner"] for g in pend} == {OWNER_PENDING}, gate.__name__
