"""2F · 占位图模式（计划 §13；用户 2026-09-23 决定：Codex 无额度时先用占位图编进审阅稿）。

- `draw_figures.py --placeholder`：不调 Codex，给缺产物的图画同栏宽占位图（pdf + png600），manifest 条目
  `placeholder: true` + `placeholder_prompt`，过 `figure_manifest.schema.json`，不伪造数据（`data_files/series/plot_data` 为空）。
- `check_figure_style`：占位条目 → gap `figure_placeholder:<name>`（review 1 / submission 2），只核产物完整性。
- `review_figures --check`：占位图没有复核记录 → `figure_review_missing:<name>`（gap）。
- `draw_figures --go` 把占位图当「缺产物」（不用 `--redraw`、不计重画预算就会换成真图）。
- S6：占位图编进论文后 `check_assembly` 没有图相关的阻断。

先红后绿：本文件写于 `--placeholder` / `_check_placeholder` / `ManifestEntry.placeholder` 之前，全部失败。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from d2_helpers import run_script
from figure_kit.spec import schema_errors, sha256_file

FIG_NAMES = ("fig_ablation", "fig_trend")


def _manifest(root: Path) -> dict:
    return json.loads((root / "figures" / "figure_manifest.json").read_text(encoding="utf-8"))


def _rules(res: dict) -> list[str]:
    return [f["rule"] for f in res["findings"]]


@pytest.fixture
def ph_project(c2_project):
    code, res = run_script("draw_figures", ["--placeholder"])
    assert code == 0, res
    return c2_project


def test_placeholder_writes_schema_valid_honest_manifest(ph_project):
    doc = _manifest(ph_project)
    assert schema_errors(doc, "figure_manifest.schema.json") == []
    entries = {e["name"]: e for e in doc["figures"]}
    assert set(entries) == set(FIG_NAMES)
    for name, e in entries.items():
        assert e["placeholder"] is True
        assert e["placeholder_prompt"].startswith(f"### {name}") and '"caption_draft"' in e["placeholder_prompt"]
        # 不伪造数据：没读数据、没画系列、没有绘图数据
        assert e["data_files"] == [] and e["series"] == [] and e["plot_data"] == []
        assert {a["type"] for a in e["artists"]} >= {"Text", "Rectangle"}
        assert e["layers"]["raster_objects"] == 0 and e["layers"]["text_objects"] > 0
        pdf, png = (ph_project / o["path"] for o in e["outputs"])
        assert pdf.is_file() and png.is_file()
        out = {o["format"]: o for o in e["outputs"]}
        assert abs(out["pdf"]["width_in"] - 3.5) < 0.01 and abs(out["pdf"]["height_in"] - 2.2) < 0.01
        assert out["png"]["dpi"] == 600
        assert sha256_file(pdf) == out["pdf"]["sha256"]
    stub = ph_project / "figures" / "src" / "make_figures.py"
    assert stub.is_file() and "PLACEHOLDER-STUB" in stub.read_text(encoding="utf-8")


def test_placeholder_pdf_text_is_extractable(ph_project):
    pdf = ph_project / "figures" / "out" / "fig_trend.pdf"
    text = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    assert "PLACEHOLDER" in text and "fig_trend" in text


def test_placeholder_is_deterministic(ph_project):
    before = {n: sha256_file(ph_project / "figures" / "out" / f"{n}.pdf") for n in FIG_NAMES}
    code, res = run_script("draw_figures", ["--placeholder", "--redraw", "fig_trend", "--redraw", "fig_ablation"])
    assert code == 0, res
    after = {n: sha256_file(ph_project / "figures" / "out" / f"{n}.pdf") for n in FIG_NAMES}
    assert before == after


def test_check_figure_style_placeholder_is_gap_review_1_submission_2(ph_project):
    code, res = run_script("check_figure_style", ["--target", "review"])
    assert code == 1, res
    assert {g["gap_id"] for g in res["gaps"]} == {f"figure_placeholder:{n}" for n in FIG_NAMES}
    assert not [f for f in res["findings"] if f["severity"] in ("block", "error")]
    # 跳过了风格 / 绘图数据判定（占位图本来就没有系列）
    assert "plot_data_mismatch" not in _rules(res) and "series_without_label" not in _rules(res)
    code, res = run_script("check_figure_style", ["--target", "submission"])
    assert code == 2


def test_placeholder_integrity_is_still_checked(ph_project):
    png = ph_project / "figures" / "out" / "fig_trend.png"
    png.write_bytes(png.read_bytes() + b"\0")
    code, res = run_script("check_figure_style", ["--target", "review"])
    assert code == 2 and "manifest_mismatch" in _rules(res)


def test_placeholder_goes_stale_when_spec_row_changes(ph_project, c2_spec):
    c2_spec(ph_project, lambda d: d["figures"][1].update(caption_draft="Changed caption."))
    code, res = run_script("check_figure_style", ["--target", "review"])
    assert code == 2 and "manifest_mismatch" in _rules(res)


def test_review_figures_check_reports_missing_review_for_placeholders(ph_project):
    code, res = run_script("review_figures", ["--check", "--target", "review"])
    assert code == 1
    assert {g["gap_id"] for g in res["gaps"]} == {f"figure_review_missing:{n}" for n in FIG_NAMES}


def test_go_treats_placeholders_as_missing_products(ph_project):
    from d2_helpers import load_script
    from figure_kit.spec import read_json, spec_rows

    df = load_script("draw_figures")
    fp = df.figure_paths(ph_project)
    rows = spec_rows(read_json(fp["spec"], what="图规格 "))
    assert df.select_targets(fp, rows, []) == list(FIG_NAMES)                       # --go：占位 = 缺产物
    assert df.select_targets(fp, rows, [], placeholder_counts=True) == []          # --placeholder：已有占位


def test_placeholder_does_not_overwrite_a_real_script(c2_project):
    real = c2_project / "figures" / "src" / "make_figures.py"
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_text("# real Codex script\n", encoding="utf-8")
    code, res = run_script("draw_figures", ["--placeholder"])
    assert code == 0, res
    assert real.read_text(encoding="utf-8") == "# real Codex script\n"
    e = _manifest(c2_project)["figures"][0]
    assert e["script"]["path"] == "figures/src/placeholder_figures.py"


# ——————————————————————————— S6：占位图编进论文 ———————————————————————————

def test_placeholder_compiles_into_paper_and_passes_assembly(td_project):
    """tex 夹具：换成占位图（规格 1 行 fig_demo）→ build_main_tex → compile → check_assembly 无图相关阻断。"""
    from test_2d_helpers import build_and_compile

    spec = {"version": 1, "figures": [{
        "name": "fig_demo", "kind": "line",
        "question": "Synthetic demonstration series for the compilation fixture?",
        "allowed_conclusion": "Nothing beyond the fixture compiling with a placeholder figure.",
        "data": [{"file": "data/none.csv", "columns": ["x", "y"], "unit": "dimensionless", "evidence_keys": []}],
        "comparison": {"baseline_id": None, "split_id": None, "information_set": None},
        "transform": {"filter": None, "aggregate": None, "sort": None, "normalize": None},
        "error_bars": None, "width": "single",
        "series": [{"name": "Synthetic load", "role": "proposed", "column": "y", "symbol": None}],
        "emphasis": "placeholder", "panels": None, "style_overrides": [],
        "caption_draft": "Synthetic demonstration series.",
    }]}
    (td_project / "figures" / "figure_spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2),
                                                             encoding="utf-8")
    shutil.rmtree(td_project / "figures" / "out")
    (td_project / "figures" / "figure_manifest.json").unlink()
    code, res = run_script("draw_figures", ["--placeholder"])
    assert code == 0, res
    assert _manifest(td_project)["figures"][0]["placeholder"] is True
    code, res = build_and_compile(td_project)
    assert code == 0, res
    code, res = run_script("check_assembly", ["--target", "review"])
    figure_rules = {"figure_manifest_missing", "figure_file_missing", "figure_not_planned", "planned_figure_unused"}
    assert not figure_rules & set(_rules(res)), res
    assert code in (0, 1), res
    code, res = run_script("check_layout", ["--target", "review"])
    assert "effective_font_too_small" not in _rules(res)
