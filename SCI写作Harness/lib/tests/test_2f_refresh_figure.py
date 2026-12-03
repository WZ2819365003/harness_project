"""2F · runner 的 `refresh_records` 接上图复核记录（计划 §11-6 / §12 2C 验收段：`phase=="figure"` 调
`figure_kit.review_fingerprint(record, root)`）。

先红后绿：接线前 `refresh_records` 只看 preflight/section/final，`figure_*.json` 的 `status` 永远不被刷新，
`test_png_change_invalidates_then_revert_revalidates` 失败。
"""
from __future__ import annotations

import importlib
import json
import shutil
from pathlib import Path

import pytest

import review_core
from d2_helpers import run_script

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="module")
def f2_drawn_base(tmp_path_factory):
    from conftest import C2_SCRIPT
    from core.protocol import GateResult
    from figure_kit.spec import load_profile, read_json, spec_rows

    root = tmp_path_factory.mktemp("f2_refresh") / "proj"
    shutil.copytree(FIXTURES / "figures", root)
    df = importlib.import_module("scripts.draw_figures")
    fp = df.figure_paths(root)
    rows = spec_rows(read_json(fp["spec"], what="图规格 "))
    _p, prof = load_profile(root)
    df.prepare_workspace(root, fp, prof)
    (fp["work_src"] / "make_figures.py").write_text(C2_SCRIPT.read_text("utf-8"), encoding="utf-8")
    assert df.run_script(fp["work"]).returncode == 0
    assert df.finalize(root, fp, rows, list(rows), prof, GateResult(target="review")) == ["fig_ablation", "fig_trend"]
    return root


@pytest.fixture
def reviewed(f2_drawn_base, tmp_path, monkeypatch, c2_codex):
    root = tmp_path / "proj"
    shutil.copytree(f2_drawn_base, root)
    monkeypatch.setenv("SCI_PROJECT", str(root))
    # W5：运行期缺省复核后端改为 agent（驱动模型，--run 只导出证据包）；本文件测的是显式选择的 codex 后端（历史兼容）
    from test_w5_helpers import set_reviewer

    set_reviewer(root, "codex")
    c2_codex("pass")
    code, res = run_script("review_figures", ["--run"])
    assert code == 0, res
    return root


def _rec(root: Path, name: str) -> dict:
    return json.loads((root / "台账" / "reviews" / f"figure_{name}.json").read_text(encoding="utf-8"))


def test_valid_figure_records_are_left_alone(reviewed):
    before = _rec(reviewed, "fig_trend")
    assert review_core.refresh_records(reviewed, "review") == []
    assert _rec(reviewed, "fig_trend") == before


def test_png_change_invalidates_then_revert_revalidates(reviewed):
    png = reviewed / "figures" / "out" / "fig_trend.png"
    original = png.read_bytes()
    rid = _rec(reviewed, "fig_trend")["record_id"]
    png.write_bytes(original + b"\0")
    assert review_core.refresh_records(reviewed, "review") == [rid]
    assert _rec(reviewed, "fig_trend")["status"] == "invalidated"
    assert _rec(reviewed, "fig_ablation")["status"] == "valid"
    assert review_core.refresh_records(reviewed, "review") == []          # 已标过，不重复报
    png.write_bytes(original)                                              # 改回原样：结论针对的正是这份输入
    assert review_core.refresh_records(reviewed, "review") == []
    assert _rec(reviewed, "fig_trend")["status"] == "valid"
    code, _res = run_script("review_figures", ["--check", "--target", "review"])
    assert code == 0


def test_spec_row_change_invalidates(reviewed):
    p = reviewed / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["figures"][0]["caption_draft"] += " (revised)"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    changed = review_core.refresh_records(reviewed, "review")
    assert changed == [_rec(reviewed, "fig_ablation")["record_id"]]
    assert _rec(reviewed, "fig_trend")["status"] == "valid"


def test_superseded_and_foreign_files_untouched(reviewed):
    p = reviewed / "台账" / "reviews" / "figure_fig_trend.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    p.write_text(json.dumps({**doc, "status": "superseded"}, ensure_ascii=False), encoding="utf-8")
    junk = reviewed / "台账" / "reviews" / "figure_junk.json"
    junk.write_text('{"note": "不是图复核记录"}', encoding="utf-8")
    png = reviewed / "figures" / "out" / "fig_trend.png"
    png.write_bytes(png.read_bytes() + b"\0")
    before = {q.name: q.read_bytes() for q in (reviewed / "台账" / "reviews").glob("figure_*.json")}
    assert review_core.refresh_records(reviewed, "review") == []
    after = {q.name: q.read_bytes() for q in (reviewed / "台账" / "reviews").glob("figure_*.json")}
    assert after == before
