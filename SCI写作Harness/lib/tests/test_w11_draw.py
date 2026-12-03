"""W11 · 图像模型出图模式（计划 `2026-09-28-W11-图像模型出图模式.md` §1–§4；先红后绿）。

- `config/paper.json.figure_mode ∈ {script, image_model}`，缺省 script（脚本模式的任务书、流程一字不变）。
- image_model：控制器为每张图出**提示词**（示意图：逐字节点 + 编号边「恰好 N 条」；数据图：`plot_data.expected_series`
  的全部数据点、角色色 / 线型 / 纹理、坐标轴、图例；共同 IEEE 风格段；宽高比按规格），任务书固定规则禁止写或运行任何
  绘图代码；Codex 用内置 image_gen 出图并存成 `out/<name>.png`，最终消息逐图 `SELFCHECK <name> | viewed=yes |
  text_verbatim=… | edges=n/N | values=…`。
- 控制器：PNG 存在、是 PNG、长边 ≥ 1024 px；按栏宽把 PNG 原样包成单页 PDF（不重采样）；manifest `render: image_model`、
  `image_model{png_sha256, pdf_sha256, prompt_sha256, codex_call_id, effective_dpi, reproducible: false, …}`、
  `plot_data[].expected_sha256`（没有 actual）；灰度预览；同步。**逐图**判：一张图不过不连累同批其他图
  （写了代码文件除外——整批不同步）。
"""
from __future__ import annotations

import hashlib
import json

import pytest
from PIL import Image

from d2_helpers import rules, run_script
from w11_helpers import THREE, df, draw_prompts, entry, image_project, manifest, set_mode, sim_cmd

GATE = "draw_figures"


def _im():
    import importlib

    return importlib.import_module("figure_kit.image_model")


def sha(p) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def w11(c2_project, c2_codex, tmp_path):
    image_project(c2_project)
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    return c2_project


def synced(root) -> list[str]:
    fp = df().figure_paths(root)
    return sorted(p.stem for p in fp["out"].glob("*.png")) if fp["out"].is_dir() else []


# ——————————————————————————— 模式开关 ———————————————————————————

def test_default_mode_is_script_and_the_script_taskbook_is_unchanged(c2_project):
    assert _im().figure_mode(c2_project) == "script"
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res
    text = df().figure_paths(c2_project)["taskbook"].read_text("utf-8")
    assert "只能写** `src/make_figures.py`" in text and "## 脚本骨架" in text
    own = text.split("## 图表风格契约（全文）", 1)[0]                  # 契约全文（含 §十七）照附；任务书自己的部分不变
    assert "image_gen" not in own and "text_verbatim" not in own and "## 图像模型" not in own
    assert "SELFCHECK fig_trend | viewed=yes | findings=<n>" in own
    set_mode(c2_project, "script")
    run_script(GATE, ["--dry-run"])
    assert df().figure_paths(c2_project)["taskbook"].read_text("utf-8") == text


def test_unknown_figure_mode_is_an_execution_error(c2_project):
    set_mode(c2_project, "dalle")
    code, res = run_script(GATE, ["--dry-run"])
    assert code == 2 and res["execution_status"] == "error", res
    assert "figure_mode" in res["findings"][0]["message"] and "dalle" in res["findings"][0]["message"]
    with pytest.raises(ValueError, match="figure_mode"):
        _im().figure_mode(c2_project)


# ——————————————————————————— 任务书与提示词 ———————————————————————————

def test_image_taskbook_forbids_any_plotting_code(w11):
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res
    text = df().figure_paths(w11)["taskbook"].read_text("utf-8")
    assert "只用 Codex 内置的 `image_gen` 工具出图" in text
    assert "禁止写或运行任何绘图代码" in text
    for word in ("Python", "matplotlib", "SVG", "scripts/image_gen.py", "image_model_code_found"):
        assert word in text, word
    assert "只能写** `src/make_figures.py`" not in text and "## 脚本骨架" not in text
    assert "figure_kit API 摘要" not in text
    assert "`out/fig_ablation.png`" in text and "长边 ≥ 1024 px" in text
    assert "图像模型模式" in text                                   # 契约的「图像模型模式」节附在任务书里


def test_selfcheck_template_lines_carry_the_edge_count(w11):
    run_script(GATE, ["--dry-run"])
    text = df().figure_paths(w11)["taskbook"].read_text("utf-8")
    assert "SELFCHECK fig_flow | viewed=yes | text_verbatim=<yes/no> | edges=<n>/2 | values=n/a" in text
    for n in ("fig_ablation", "fig_trend"):
        assert f"SELFCHECK {n} | viewed=yes | text_verbatim=<yes/no> | edges=n/a | values=<ok/bad>" in text


def test_data_prompt_lists_every_expected_point(w11):
    run_script(GATE, ["--dry-run"])
    text = df().figure_paths(w11)["taskbook"].read_text("utf-8")
    ab = text.split("### fig_ablation", 1)[1].split("### fig_trend", 1)[0]
    # mean(ape) by model, ape desc：baseline 8.75、current (4+2+2+1.666667)/4 = 2.41666675
    assert "| baseline | 8.75 |" in ab and "| current | 2.41666675 |" in ab
    assert ab.index("| baseline | 8.75 |") < ab.index("| current | 2.41666675 |")
    assert '"Baseline"' in ab and '"Current"' in ab
    assert "#0072B2" in ab and "#999999" in ab                     # 角色色（proposed / baseline）
    assert "hatch" in ab.lower()                                    # 柱图纹理
    assert "value axis must start at 0" in ab
    tr = text.split("### fig_trend", 1)[1].split("### fig_flow", 1)[0]
    assert "| day | Baseline | Current |" in tr
    for row in ("| 1 | 10.0 | 4.0 |", "| 2 | 5.0 | 2.0 |", "| 3 | 10.0 | 2.0 |", "| 4 | 10.0 | 1.666667 |"):   # 按数据文件原文（W12 修正）
        assert row in tr, row
    for t in (ab, tr):
        assert "IEEE" in t and "white background" in t and "Times New Roman" in t
        assert "every point" in t.lower()
        assert "aspect ratio about 4:3" in t                        # 单栏、规格没写高度


def test_category_order_follows_the_transformed_table_not_the_series(w11, c2_spec):
    """行选择器拆出的系列各有一张表；类别轴顺序取变换后数据表的顺序（与脚本模式柱图原语同口径），不是系列拼接顺序。"""
    c2_spec(w11, lambda d: d["figures"][0]["transform"].update(sort="ape asc"))
    run_script(GATE, ["--dry-run"])
    text = df().figure_paths(w11)["taskbook"].read_text("utf-8")
    ab = text.split("### fig_ablation", 1)[1].split("### fig_trend", 1)[0]
    assert "2 categories; the category axis shows them in this order: current, baseline" in ab
    assert ab.index('### Series "Baseline"') < ab.index('### Series "Current"')        # 系列表仍按规格系列顺序


def test_source_table_drops_non_english_columns(tmp_path):
    """变换后的源表只列 ASCII 取值的列：中文取值会被图像模型画进图里（标出省略了哪些列）。"""
    IM = _im()
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "t.csv").write_text("tick,v,verdict,mark\nA†,1.5,有效,†\nB,-0.25,有害,\n", encoding="utf-8")
    row = {"name": "fig_t", "kind": "bar", "data": [{"file": "data/t.csv", "columns": ["tick", "v", "verdict", "mark"],
                                                      "unit": "points"}],
           "transform": {"filter": None, "aggregate": None, "sort": None, "normalize": None},
           "series": [{"name": "Delta", "role": "proposed", "column": "v"}], "emphasis": "见 data/t.csv"}
    md = IM.expected_data_md(row, tmp_path)
    assert "| A† | 1.5 |" in md and "| B | -0.25 |" in md
    assert "| tick | v | mark |" in md and "有效" not in md and "有害" not in md
    assert "(columns with non-English values not shown: verdict)" in md


def test_schematic_prompt_lists_nodes_verbatim_and_numbered_edges(w11):
    run_script(GATE, ["--dry-run"])
    text = df().figure_paths(w11)["taskbook"].read_text("utf-8")
    fl = text.split("### fig_flow", 1)[1]
    assert "exactly these 2 arrows and NO others" in fl
    assert "1. [input] -> [model]" in fl
    assert '2. [model] -> [out], labelled "x0.96"' in fl              # {MF:t.scale} 已替换
    assert '"GBDT, clip [0.8, 1.2]"' in fl and '"MAPE 2.4%"' in fl    # 占位已替换，逐字
    assert '(a) "Pipeline"' in fl and '(b) "Checks"' in fl
    assert "{MF:" not in fl.split("```json")[0]


def test_aspect_follows_width_and_the_height_hint():
    IM = _im()
    prof = {"column_width_in": 3.5, "double_column_width_in": 7.16}
    assert IM.aspect({"width": "single", "emphasis": "x"}, prof) == pytest.approx((3.5, 3.5 * 3 / 4))
    assert IM.aspect({"width": "double", "emphasis": "x"}, prof) == pytest.approx((7.16, 7.16 * 2 / 3))
    assert IM.aspect({"width": "single", "emphasis": "单栏一面板，高约 2.4–2.6 in。"}, prof) == pytest.approx((3.5, 2.5))
    assert IM.aspect({"width": "double", "emphasis": "双栏 7.16 in，高约 4.8 in"}, prof) == pytest.approx((7.16, 4.8))


def test_taskbook_mode_writes_read_only_prompt_files(w11):
    code, res = run_script(GATE, ["--taskbook"])
    assert (code, rules(res)) == (0, []), res
    fp = df().figure_paths(w11)
    book = fp["taskbook"].read_text("utf-8")
    for n in THREE:
        p = fp["work"] / "prompts" / f"{n}.md"
        assert p.is_file(), n
        assert p.read_text("utf-8").strip() in book
        assert not (p.stat().st_mode & 0o222), n                    # 只读
    assert not (fp["work_src"] / "make_figures.py").exists()


def test_photo_is_not_generated_by_an_image_model(w11, c2_spec):
    c2_spec(w11, lambda d: d["figures"].append({
        "name": "fig_rig", "kind": "photo", "question": "测试台长什么样（真实照片）？",
        "allowed_conclusion": "只展示真实设备外观，不支撑数值结论。", "width": "single", "series": [],
        "emphasis": "real photo", "style_overrides": [], "caption_draft": "Test rig."}))
    code, res = run_script(GATE, ["--dry-run"])
    assert code == 2 and rules(res) == ["image_model_kind_unsupported"], res
    assert "fig_rig" in res["findings"][0]["message"]
    assert "### fig_rig" not in df().figure_paths(w11)["taskbook"].read_text("utf-8")


# ——————————————————————————— --go：同步、PDF、manifest ———————————————————————————

def test_go_syncs_png_pdf_and_writes_the_image_model_manifest(w11):
    from figure_kit import plot_data
    from figure_kit.spec import contract_version, read_json, schema_errors, spec_rows

    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    fp = df().figure_paths(w11)
    assert synced(w11) == THREE
    calls = [json.loads(x) for x in (w11 / "台账" / "codex_calls.jsonl").read_text("utf-8").splitlines()]
    call_ids = {c["call_id"] for c in calls if c["kind"] == "draw"}
    assert len(call_ids) == 1
    rows = spec_rows(read_json(fp["spec"], what="规格"))
    for n in THREE:
        png, pdf = fp["out"] / f"{n}.png", fp["out"] / f"{n}.pdf"
        assert png.is_file() and pdf.is_file() and (fp["gray"] / f"{n}.png").is_file()
        e = entry(w11, n)
        assert e["render"] == "image_model"
        im = e["image_model"]
        assert im["reproducible"] is False
        assert im["png_sha256"] == sha(png) and im["pdf_sha256"] == sha(pdf)
        outs = {o["format"]: o for o in e["outputs"]}
        assert outs["png"]["sha256"] == sha(png) and outs["pdf"]["sha256"] == sha(pdf)
        prompt = w11 / "figures" / "src" / "image_prompts" / f"{n}.md"
        assert e["script"] == {"path": f"figures/src/image_prompts/{n}.md", "sha256": sha(prompt)}
        assert im["prompt_sha256"] == sha(prompt)
        assert im["codex_call_id"] in call_ids
        assert im["png_px"] == [1536, 1024]
        assert im["print_width_in"] == 3.5
        assert im["effective_dpi"] == pytest.approx(1536 / 3.5, abs=0.1)
        assert e["style_version"] == contract_version()
        assert e["layers"]["raster_objects"] == 1 and e["artists"] == [] and e["series"] == []
        assert "layout" not in e and not e.get("placeholder")
        exp = {s.series: s for s in plot_data.expected_series(rows[n], w11 / "evidence")}
        got = {p["series"]: p for p in e["plot_data"]}
        assert set(got) == set(exp)
        for s, p in got.items():
            assert p["expected_sha256"] == exp[s].sha256 and p["actual_sha256"] is None
            assert p["x"] == [] and p["y"] == [] and p["n_points"] == exp[s].n_points
    assert entry(w11, "fig_flow")["schematic"] == {
        "texts": [], "resolved": {"{MF:t.clip}": "[0.8, 1.2]", "{EV:syn.mape.current@percent_1}": "2.4%",
                                  "{MF:t.scale}": "0.96"}}
    assert schema_errors(manifest(w11), "figure_manifest.schema.json") == []
    rec = json.loads(fp["draw_record"].read_text("utf-8"))
    assert rec["mode"] == "image_model" and rec["batches"][0]["synced"] == THREE


def test_the_png_is_copied_byte_for_byte(w11):
    run_script(GATE, ["--go"])
    fp = df().figure_paths(w11)
    for n in THREE:
        assert sha(fp["out"] / f"{n}.png") == sha(fp["work_out"] / f"{n}.png")


def test_pdf_wrapper_keeps_every_pixel_at_the_column_width(tmp_path):
    from pypdf import PdfReader

    from pdf_kit import figure_probe

    IM = _im()
    src = Image.new("RGB", (1536, 1024))
    src.putdata([((x * 7) % 256, (y * 3) % 256, (x + y) % 256) for y in range(1024) for x in range(1536)])
    png = tmp_path / "a.png"
    src.save(png)
    pdf = tmp_path / "a.pdf"
    w, h = IM.wrap_png_pdf(png, pdf, 3.5)
    assert (w, h) == pytest.approx((3.5, 3.5 * 1024 / 1536))
    assert figure_probe.page_box_in(pdf) == pytest.approx((3.5, 3.5 * 1024 / 1536), abs=1e-3)
    (r,) = figure_probe.raster_objects(pdf)
    assert (r.width, r.height) == (1536, 1024)                       # 不重采样
    assert r.min_ppi == pytest.approx(1536 / 3.5, abs=1)
    embedded = PdfReader(str(pdf)).pages[0].images[0].image
    assert embedded.size == (1536, 1024) and embedded.convert("RGB").tobytes() == src.tobytes()   # 无损
    pdf2 = tmp_path / "b.pdf"
    IM.wrap_png_pdf(png, pdf2, 3.5)
    assert pdf.read_bytes() == pdf2.read_bytes()                     # 逐字节确定


def test_pdf_wrapper_flattens_alpha_onto_white(tmp_path):
    from pypdf import PdfReader

    IM = _im()
    png = tmp_path / "t.png"
    im = Image.new("RGBA", (1200, 900), (0, 0, 0, 0))
    im.putpixel((5, 5), (0, 114, 178, 255))
    im.save(png)
    IM.wrap_png_pdf(png, tmp_path / "t.pdf", 7.16)
    got = PdfReader(str(tmp_path / "t.pdf")).pages[0].images[0].image.convert("RGB")
    assert got.getpixel((0, 0)) == (255, 255, 255) and got.getpixel((5, 5)) == (0, 114, 178)


# ——————————————————————————— 逐图判：自检行、PNG、代码 ———————————————————————————

def test_missing_selfcheck_line_refuses_only_that_figure(w11, c2_codex, tmp_path):
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), SELFCHECK_OMIT="fig_trend")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_selfcheck_missing"], res
    assert "fig_trend" in res["findings"][0]["message"]
    assert synced(w11) == ["fig_ablation", "fig_flow"]


def test_selfcheck_reporting_bad_values_refuses_the_data_figures(w11, c2_codex, tmp_path):
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_VALUES="bad")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["image_selfcheck_failed", "image_selfcheck_failed"], res
    assert sorted(f["extra"]["figure"] for f in res["findings"]) == ["fig_ablation", "fig_trend"]
    assert synced(w11) == ["fig_flow"]


def test_selfcheck_with_a_wrong_edge_count_refuses_the_schematic(w11, c2_codex, tmp_path):
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_EDGES="1/2")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["image_selfcheck_failed"], res
    assert res["findings"][0]["extra"]["figure"] == "fig_flow"
    assert synced(w11) == ["fig_ablation", "fig_trend"]


def test_selfcheck_text_not_verbatim_or_not_viewed(w11, c2_codex, tmp_path):
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_TEXT="no")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["image_selfcheck_failed"] * 3, res
    assert synced(w11) == []
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_TEXT=None, SELFCHECK_VIEWED="no")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_selfcheck_missing"], res
    assert synced(w11) == []


def test_png_problems_refuse_only_that_figure(w11, monkeypatch):
    monkeypatch.setenv("W11_PNG_SMALL", "fig_trend")
    monkeypatch.setenv("W11_PNG_JPEG", "fig_ablation")
    monkeypatch.setenv("W11_PNG_SKIP", "fig_flow")
    code, res = run_script(GATE, ["--go"])
    assert code == 2, res
    got = sorted((f["rule"], f["extra"].get("figure")) for f in res["findings"])
    assert got == [("image_model_png_invalid", "fig_ablation"), ("image_model_png_invalid", "fig_trend"),
                   ("targets_not_drawn", "fig_flow")], res
    msgs = " ".join(f["message"] for f in res["findings"])
    assert "800×600" in msgs and "1024" in msgs and "JPEG" in msgs
    assert synced(w11) == []


def test_a_matplotlib_png_is_refused(w11, monkeypatch):
    monkeypatch.setenv("W11_PNG_MPL", "fig_trend")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["image_model_code_found"], res
    assert res["findings"][0]["extra"]["figure"] == "fig_trend" and "Matplotlib" in res["findings"][0]["message"]
    assert synced(w11) == ["fig_ablation", "fig_flow"]


def test_code_written_in_the_workspace_refuses_the_whole_batch(w11, monkeypatch):
    monkeypatch.setenv("W11_WRITE_CODE", "1")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["image_model_code_found"], res
    assert "src/plot.py" in res["findings"][0]["message"]
    assert synced(w11) == []
    assert not (w11 / "figures" / "figure_manifest.json").exists()


# ——————————————————————————— 分批、重画预算、额度、模式切换 ———————————————————————————

def test_batches_and_redraw_budget_are_reused(w11):
    code, res = run_script(GATE, ["--go", "--batch", "2"])
    assert (code, rules(res)) == (0, []), res
    prompts = draw_prompts(w11)
    assert len(prompts) == 2
    assert "SELFCHECK fig_ablation | viewed=yes" in prompts[0] and "SELFCHECK fig_trend | viewed=yes" in prompts[0]
    assert "SELFCHECK fig_flow | viewed=yes" in prompts[1] and "### fig_ablation" not in prompts[1]
    before = sha(w11 / "figures" / "out" / "fig_flow.png")
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert (code, rules(res)) == (0, []), res
    counts = json.loads((w11 / "figures" / "redraw_count.json").read_text("utf-8"))["figures"]
    assert {n: v["count"] for n, v in counts.items()} == {"fig_trend": 1}
    assert len(draw_prompts(w11)) == 3 and "### fig_ablation" not in draw_prompts(w11)[2]
    assert sha(w11 / "figures" / "out" / "fig_flow.png") == before


def test_quota_failure_is_not_charged(w11, c2_codex, tmp_path):
    run_script(GATE, ["--go"])
    c2_codex("quota", DRAW_CMD=sim_cmd(tmp_path))
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert code == 2 and rules(res) == ["draw_call_failed"], res
    p = w11 / "figures" / "redraw_count.json"
    assert not p.exists() or json.loads(p.read_text("utf-8"))["figures"].get("fig_trend", {}).get("count", 0) == 0


def test_switching_mode_makes_the_other_modes_figures_targets(w11):
    """模式切换后，另一模式画的图不算已有产物（与占位图同口径：不用 --redraw、不耗重画预算就会重画）。"""
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    fp = df().figure_paths(w11)
    set_mode(w11, "script")
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res
    text = fp["taskbook"].read_text("utf-8")
    for n in THREE:
        assert f"### {n}\n" in text, n
    fp["taskbook"].unlink()
    set_mode(w11, "image_model")
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res
    assert not fp["taskbook"].exists()                               # 同模式的产物都在：没有要画的


def test_script_figures_are_targets_in_image_mode(c2_project, c2_draw, c2_codex, tmp_path):
    c2_draw(c2_project)                                               # 脚本模式画好两张图
    set_mode(c2_project, "image_model")
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    assert {entry(c2_project, n)["render"] for n in ("fig_ablation", "fig_trend")} == {"image_model"}
    counts = c2_project / "figures" / "redraw_count.json"
    assert not counts.exists()                                         # 模式切换不耗重画预算


def test_placeholder_mode_does_not_replace_figures_of_the_other_mode(c2_project, c2_draw):
    """`--placeholder`（无额度时的占位图）只补缺产物的图：脚本模式画好的真图在切到 image_model 后不能被占位图覆盖。"""
    c2_draw(c2_project)
    before = {n: entry(c2_project, n)["outputs"][0]["sha256"] for n in ("fig_ablation", "fig_trend")}
    set_mode(c2_project, "image_model")
    code, res = run_script(GATE, ["--placeholder"])
    assert (code, rules(res)) == (0, []), res
    assert {n: entry(c2_project, n)["outputs"][0]["sha256"] for n in before} == before
    assert not any(entry(c2_project, n).get("placeholder") for n in before)


def test_expected_data_keeps_the_recorded_precision(tmp_path):
    """W12 实跑：期望数据表按数据文件原文显示数值（−0.030 不能变成 −0.03，+0.34 不能变成 +0.340）。"""
    from figure_kit import image_model as IM

    ev = tmp_path / "evidence"
    (ev / "data").mkdir(parents=True)
    (ev / "data" / "t.csv").write_text("id,delta\nA,+0.34\nB,-0.030\nC,+0.020\n", encoding="utf-8")
    row = {"name": "fig_t", "kind": "bar", "width": "single",
           "data": [{"file": "data/t.csv", "columns": ["id", "delta"], "unit": "points", "evidence_keys": []}],
           "transform": {"filter": None, "aggregate": None, "sort": None, "normalize": None},
           "series": [{"name": "Delta", "role": "proposed", "column": "delta"}]}
    md = IM.expected_data_md(row, ev)
    assert "| A | +0.34 |" in md and "| B | -0.030 |" in md and "| C | +0.020 |" in md
    assert "0.340" not in md and "| B | -0.03 |" not in md
