"""W9-3 · 重画任务书里的过期复核意见与打磨清单（Fable 对 W8-C 待裁决项的裁定；先红后绿）。

W8-C 只列 `status == valid` 的 needs_fix 记录。问题：改规格行回应意见 → runner 刷新 → 记录 invalidated → 重画任务书
不再带这些意见，而这正是最需要的时候。裁定：

- 记录 `status == invalidated`、且**只因为该图的规格行变了**（PNG / PDF / manifest 条目 / 判据版本 / 画像 / 契约 /
  结果 schema 都与复核时相同——按记录的指纹前像 `台账/reviews/packets/<record_id>/manifest.json` 与当前逐项比）时，
  复核方看到的就是现在这张图，意见仍适用：列在
  `#### 复核意见（记录因规格改动失效，图未变，意见仍适用）` 下（needs_fix 记录）；
- 有效 pass 记录的打磨意见（W9-2 `polish_items`，minor）列在 `#### 打磨清单（上一版 pass 的 minor 意见；顺手处理）` 下；
  只因规格改动失效、图未变的 pass + polish 记录同样列进打磨清单（注明记录已失效）。
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from d2_helpers import rules, run_script

GATE = "draw_figures"
STALE = "#### 复核意见（记录因规格改动失效，图未变，意见仍适用）"
POLISH = "#### 打磨清单（上一版 pass 的 minor 意见；顺手处理）"
W8C = "#### 复核意见（上一版；必须逐条解决，不解决的要在回复里说明理由）"
BLOCK_MSG = "参考线穿过「Mid-sample」标注，标注压在曲线上看不清。改法：标注移到参考线右侧空白处。"
MINOR_MSG = "负号用了连字符「-」，应为减号「−」。"
MINOR_2 = "图例与坐标区之间留白偏多。"


def _df():
    return importlib.import_module("scripts.draw_figures")


def _fr():
    return importlib.import_module("figure_kit.review")


def _rows(root):
    from figure_kit.spec import read_json, spec_rows

    return spec_rows(read_json(root / "figures" / "figure_spec.json", what="图规格 "))


def issue(sev, msg, kind="5-版式", name="fig_trend"):
    return {"file": f"figures/out/{name}.png", "line": 0, "kind": kind, "severity": sev, "message": msg}


def write_record(root: Path, name: str, *, verdict: str, issues: list, status: str = "valid",
                 tamper=None, packet: bool = True, packet_fingerprint_ok: bool = True) -> dict:
    """按当前产物写一条图复核记录，并像 review_figures 那样把指纹前像写进 `台账/reviews/packets/<id>/manifest.json`。

    `tamper(inputs)` 在算指纹前改前像（模拟复核时的 PNG / 契约与现在不同）。"""
    from figure_kit.spec import sha256_json

    b = _fr().current_binding(root, name)
    assert b is not None
    if tamper is not None:
        tamper(b)
    fp = sha256_json(b)
    rid = f"figure_{name}_{fp[:12]}"
    action = "redraw" if verdict == "needs_fix" else ("polish" if issues else "keep")
    doc = {
        "record_id": rid, "phase": "figure", "packet_fingerprint": fp, "criteria_version": b["criteria_version"],
        "session_id": None, "model": None, "tokens": None, "elapsed_s": None, "when": "2026-09-27T20:00:00",
        "target_ids": [f"fig:{name}"], "status": status, "outcome": "ok", "failure": None,
        "reviewer": {"kind": "agent", "label": "fresh-subagent-w93"},
        "result": {"verdict": verdict, "reason": None, "recommended_action": action,
                   "items": [{"item_id": f"fig:{name}", "verdict": verdict, "issues": issues}], "issues": [],
                   "evidence_seen": [f"figures/out/{name}.png", f"figures/figure_spec.json#{name}"]},
    }
    rev = root / "台账" / "reviews"
    rev.mkdir(parents=True, exist_ok=True)
    (rev / f"figure_{name}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    if packet:
        pm = {"packet_id": rid, "phase": "figure", "item_ids": [f"fig:{name}"], "criteria_version": b["criteria_version"],
              "files": [], "fingerprint": fp if packet_fingerprint_ok else "0" * 64,
              "created_at": "2026-09-27T20:00:00", "fingerprint_inputs": b}
        (rev / "packets" / rid).mkdir(parents=True, exist_ok=True)
        (rev / "packets" / rid / "manifest.json").write_text(json.dumps(pm, ensure_ascii=False, indent=2), encoding="utf-8")
    return doc


def change_spec_row(root: Path, name: str = "fig_trend") -> None:
    p = root / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text("utf-8"))
    row = next(r for r in doc["figures"] if r["name"] == name)
    row["caption_draft"] += " (revised after review)"
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def taskbook(root: Path, targets=("fig_trend",), redraw=("fig_trend",)) -> str:
    df = _df()
    return df.build_taskbook(root, df.figure_paths(root), _rows(root), list(targets), redraw=list(redraw))


def block_of(text: str, name: str) -> str:
    start = text.index(f"### {name}\n")
    rest = text[start + 1:]
    ends = [i for i in (rest.find("\n### "), rest.find("\n## ")) if i >= 0]
    return text[start: start + 1 + (min(ends) if ends else len(rest))]


@pytest.fixture
def drawn(c2_project, c2_draw):
    synced, res = c2_draw(c2_project)
    assert synced == ["fig_ablation", "fig_trend"] and not res.findings
    return c2_project


# ——————————————————————————— 规格改动失效、图未变 → 意见照列 ———————————————————————————

def test_record_invalidated_only_by_the_spec_row_is_listed(drawn):
    root = drawn
    rec = write_record(root, "fig_trend", verdict="needs_fix", issues=[issue("block", BLOCK_MSG), issue("minor", MINOR_MSG)])
    change_spec_row(root)
    rec["status"] = "invalidated"                                  # runner 刷新后
    (root / "台账" / "reviews" / "figure_fig_trend.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    assert _fr().spec_only_invalidated_record(root, "fig_trend")["record_id"] == rec["record_id"]
    text = taskbook(root)
    sec = block_of(text, "fig_trend")
    assert STALE in sec and W8C not in text
    assert sec.index('"name": "fig_trend"') < sec.index(STALE)       # 规格行之后
    assert rec["record_id"] in sec and BLOCK_MSG in sec and MINOR_MSG in sec
    assert "规格行" in sec[sec.index(STALE):]
    assert "已用 0 / 4" in sec                                      # 同样带重画预算
    rules_part = text[: text.index("## 要画的图")]
    assert "11. " in rules_part and "fig_trend" in rules_part.split("11. ", 1)[1].splitlines()[0]


@pytest.mark.parametrize("case", ["contract_changed", "criteria_changed", "schema_changed"])
def test_invalidated_by_contract_or_schema_with_unchanged_image_is_still_listed(drawn, case):
    """Fable 裁决（W9-3 验收）：图没变，意见仍适用——契约升版 / 判据版本 / 结果 schema 变化不丢意见。"""
    root = drawn

    def tamper(b):
        if case == "contract_changed":
            b["contract_sha256"] = "0" * 64
        elif case == "criteria_changed":
            b["criteria_version"] = "0.9"
        elif case == "schema_changed":
            b["schema_sha256"] = "0" * 64

    rec = write_record(root, "fig_trend", verdict="needs_fix", issues=[issue("block", BLOCK_MSG)],
                       status="invalidated", tamper=tamper)
    assert _fr().spec_only_invalidated_record(root, "fig_trend")["record_id"] == rec["record_id"]
    text = taskbook(root)
    assert STALE in text and BLOCK_MSG in text


@pytest.mark.parametrize("case", ["png_changed", "no_packet", "packet_mismatch", "superseded", "nothing_changed"])
def test_other_invalidated_records_are_not_listed(drawn, case):
    root = drawn

    def tamper(b):
        if case == "png_changed":
            b["files"][1][1] = "0" * 64
        elif case == "contract_changed":
            b["contract_sha256"] = "0" * 64
        elif case == "criteria_changed":
            b["criteria_version"] = "0.9"
        elif case == "schema_changed":
            b["schema_sha256"] = "0" * 64

    rec = write_record(root, "fig_trend", verdict="needs_fix", issues=[issue("block", BLOCK_MSG)],
                       status="superseded" if case == "superseded" else "invalidated", tamper=tamper,
                       packet=case != "no_packet", packet_fingerprint_ok=case != "packet_mismatch")
    if case != "nothing_changed":
        change_spec_row(root)
    assert rec["status"] in ("invalidated", "superseded")
    assert _fr().spec_only_invalidated_record(root, "fig_trend") is None
    text = taskbook(root)
    assert STALE not in text and BLOCK_MSG not in text


def test_valid_needs_fix_keeps_the_w8c_section_only(drawn):
    root = drawn
    write_record(root, "fig_trend", verdict="needs_fix", issues=[issue("block", BLOCK_MSG)])
    text = taskbook(root)
    assert W8C in text and STALE not in text and POLISH not in text and text.count(BLOCK_MSG) == 1


# ——————————————————————————— 打磨清单 ———————————————————————————

def test_valid_pass_with_minor_issues_gets_the_polish_list(drawn):
    root = drawn
    rec = write_record(root, "fig_trend", verdict="pass", issues=[issue("minor", MINOR_MSG), issue("minor", MINOR_2)])
    assert [i["message"] for i in _fr().polish_items(root, "fig_trend")] == [MINOR_MSG, MINOR_2]
    text = taskbook(root)
    sec = block_of(text, "fig_trend")
    assert POLISH in sec and W8C not in text and STALE not in text
    assert sec.index('"name": "fig_trend"') < sec.index(POLISH)
    assert rec["record_id"] in sec and MINOR_MSG in sec and MINOR_2 in sec
    assert sec.index(MINOR_MSG) < sec.index(MINOR_2)
    rules_part = text[: text.index("## 要画的图")]
    assert "打磨清单" in rules_part


def test_spec_only_invalidated_polish_record_is_listed_with_a_note(drawn):
    root = drawn
    rec = write_record(root, "fig_trend", verdict="pass", issues=[issue("minor", MINOR_MSG)], status="invalidated")
    change_spec_row(root)
    sec = block_of(taskbook(root), "fig_trend")
    assert POLISH in sec and MINOR_MSG in sec and rec["record_id"] in sec and "失效" in sec[sec.index(POLISH):]


@pytest.mark.parametrize("verdict,issues", [("pass", []), ("needs_fix", [issue("minor", MINOR_MSG), issue("block", BLOCK_MSG)])])
def test_no_polish_list_for_clean_pass_or_needs_fix(drawn, verdict, issues):
    root = drawn
    write_record(root, "fig_trend", verdict=verdict, issues=issues)
    assert POLISH not in taskbook(root)


def test_only_targets_get_sections(drawn):
    root = drawn
    write_record(root, "fig_trend", verdict="pass", issues=[issue("minor", MINOR_MSG)])
    write_record(root, "fig_ablation", verdict="pass", issues=[issue("minor", MINOR_2, name="fig_ablation")])
    text = taskbook(root, targets=("fig_trend",), redraw=())
    assert MINOR_MSG in text and MINOR_2 not in text


# ——————————————————————————— --go 记下交给 Codex 的记录 ———————————————————————————

def test_go_records_which_records_were_handed_over(drawn, monkeypatch, tmp_path):
    import review_core
    from review_core import CallResult

    root = drawn
    stale = write_record(root, "fig_trend", verdict="needs_fix", issues=[issue("block", BLOCK_MSG)])
    change_spec_row(root)
    stale["status"] = "invalidated"
    (root / "台账" / "reviews" / "figure_fig_trend.json").write_text(json.dumps(stale, ensure_ascii=False), encoding="utf-8")
    pol = write_record(root, "fig_ablation", verdict="pass", issues=[issue("minor", MINOR_2, name="fig_ablation")])
    seen = {}
    reply = tmp_path / "reply.txt"

    def call(kind, prompt, *, cwd, schema, images=(), sandbox, **kw):
        seen["prompt"] = prompt
        reply.write_text("SELFCHECK fig_ablation | viewed=yes | findings=0\nSELFCHECK fig_trend | viewed=yes | findings=0\n",
                         encoding="utf-8")
        return CallResult(outcome="ok", rc=0, session_id="fake", result_path=reply, elapsed=0.0, tokens=None,
                          failure=None, stderr_path=None, attempts=1)

    monkeypatch.setattr(review_core, "call", call)
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend", "--redraw", "fig_ablation"])
    assert (code, rules(res)) == (0, []), res
    assert STALE in seen["prompt"] and POLISH in seen["prompt"] and BLOCK_MSG in seen["prompt"] and MINOR_2 in seen["prompt"]
    rec = json.loads(_df().figure_paths(root)["draw_record"].read_text("utf-8"))
    assert rec["review_feedback"] == {"fig_trend": stale["record_id"]}
    assert rec["polish_feedback"] == {"fig_ablation": pol["record_id"]}
