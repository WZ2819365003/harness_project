"""W11 · 图像模型图的 S4 机械闸与附图复核（计划 §5–§6；先红后绿）。

`check_figure_style` 对 `render: image_model` 条目：**跳过**矢量 / 字体 / 栅格策略 / 实测绘图数据 / 系列 / 覆盖 / 版式 lint /
示意图 gid 逐字（这些对位图无从判）；**照核**产物 sha 与 manifest（`image_model.png_sha256` / `pdf_sha256`）、规格行 / 数据文件 /
提示词文件的绑定、PDF 页框宽 = 栏宽、`effective_dpi`（与盘上重算一致；< 300 → warn `figure_raster_low_dpi`）、
预期绘图数据摘要（规格或数据改了 → `plot_data_mismatch`）、示意图占位值（事实改了 → `schematic_text_mismatch`）；
每图记缺口 `figure_image_model:<name>`（review 1 / submission 2）。

`review_figures`：图像模型图的待作答包另带 `expected_data.md`（期望数据表）与 `schematic_spec.md`（节点 / 边清单），
prompt 加「逐字 / 逐边 / 逐值」三条 block 判据并内嵌两张表；两份文件的摘要进记录指纹。脚本模式的绑定不变。
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import shutil

import pytest

from conftest import FIXTURES
from d2_helpers import rules, run_script
from w11_helpers import FACTS, THREE, entry, image_project, manifest, sim_cmd

GATE = "check_figure_style"


def _im():
    return importlib.import_module("figure_kit.image_model")


def _fr():
    return importlib.import_module("figure_kit.review")


@pytest.fixture(scope="module")
def drawn_base(tmp_path_factory):
    import review_core

    base = tmp_path_factory.mktemp("w11_gate")
    root = base / "proj"
    shutil.copytree(FIXTURES / "figures", root)
    image_project(root)
    with pytest.MonkeyPatch.context() as mp:
        for k in list(os.environ):
            if k.startswith(("FAKE_CODEX_", "W11_")):
                mp.delenv(k)
        mp.setenv("SCI_PROJECT", str(root))
        mp.setenv("CODEX_BIN", str(review_core.FAKE_CODEX_PATH))
        mp.setenv("FAKE_CODEX_MODE", "pass")
        mp.setenv("FAKE_CODEX_DRAW_CMD", sim_cmd(base))
        code, res = run_script("draw_figures", ["--go"])
        assert (code, rules(res)) == (0, []), res
    return root


@pytest.fixture
def drawn(drawn_base, tmp_path, monkeypatch):
    root = tmp_path / "proj"
    shutil.copytree(drawn_base, root)
    monkeypatch.setenv("SCI_PROJECT", str(root))
    return root


def check(target="review"):
    return run_script(GATE, ["--target", target])


def write_manifest(root, doc):
    (root / "figures" / "figure_manifest.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), "utf-8")


def sha(p) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ——————————————————————————— S4 机械闸 ———————————————————————————

@pytest.mark.parametrize("target,code_want", [("review", 1), ("submission", 2)])
def test_each_image_figure_is_a_gap_and_nothing_else(drawn, target, code_want):
    code, res = check(target)
    assert code == code_want, res
    assert rules(res) == ["figure_image_model"] * 3, res
    assert sorted(g["gap_id"] for g in res["gaps"]) == [f"figure_image_model:{n}" for n in THREE]
    msg = res["findings"][0]["message"]
    assert "位图出图" in msg and "数值与文字由复核核对" in msg and "投稿前需矢量或 600 dpi 线稿" in msg


def test_low_effective_dpi_is_a_warning(c2_project, c2_codex, tmp_path, monkeypatch):
    image_project(c2_project)
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    monkeypatch.setenv("W11_PNG_SIZE", "1024x768")                   # 1024 px / 3.5 in ≈ 292.6 dpi
    code, res = run_script("draw_figures", ["--go"])
    assert (code, rules(res)) == (0, []), res
    code, res = check()
    assert code == 1, res
    low = [f for f in res["findings"] if f["rule"] == "figure_raster_low_dpi"]
    assert sorted(f["extra"]["figure"] for f in low) == THREE and all(f["severity"] == "warn" for f in low)
    assert "292.6" in low[0]["message"] and "300" in low[0]["message"]


def test_replaced_png_is_a_manifest_mismatch(drawn):
    from PIL import Image

    Image.new("RGB", (1536, 1024), "white").save(drawn / "figures" / "out" / "fig_trend.png")
    code, res = check()
    assert code == 2 and "manifest_mismatch" in rules(res), res
    assert any(f["extra"].get("figure") == "fig_trend" and "sha256" in f["message"]
               for f in res["findings"] if f["rule"] == "manifest_mismatch")


def test_pdf_page_width_must_be_the_column_width(drawn):
    IM = _im()
    out = drawn / "figures" / "out"
    w, h = IM.wrap_png_pdf(out / "fig_trend.png", out / "fig_trend.pdf", 3.0)
    doc = manifest(drawn)
    e = next(x for x in doc["figures"] if x["name"] == "fig_trend")
    for o in e["outputs"]:
        if o["format"] == "pdf":
            o.update(sha256=sha(out / "fig_trend.pdf"), width_in=round(w, 4), height_in=round(h, 4))
    e["image_model"]["pdf_sha256"] = sha(out / "fig_trend.pdf")
    write_manifest(drawn, doc)
    code, res = check()
    assert code == 2, res
    bad = [f for f in res["findings"] if f["severity"] != "gap"]
    assert {f["rule"] for f in bad} <= {"width_mismatch", "manifest_mismatch"} and "width_mismatch" in rules(res), res
    assert all(f["extra"].get("figure") == "fig_trend" for f in bad)


def test_recorded_effective_dpi_must_match_the_disk(drawn):
    doc = manifest(drawn)
    next(x for x in doc["figures"] if x["name"] == "fig_ablation")["image_model"]["effective_dpi"] = 600.0
    write_manifest(drawn, doc)
    code, res = check()
    assert code == 2 and "manifest_mismatch" in rules(res), res
    assert any("effective_dpi" in f["message"] for f in res["findings"])


def test_prompt_file_is_bound(drawn):
    p = drawn / "figures" / "src" / "image_prompts" / "fig_ablation.md"
    p.write_text(p.read_text("utf-8") + "\nextra\n", encoding="utf-8")
    code, res = check()
    assert code == 2 and "manifest_mismatch" in rules(res), res
    assert any("image_prompts/fig_ablation.md" in f["message"] for f in res["findings"])


def test_changed_data_invalidates_the_expected_plot_data(drawn):
    p = drawn / "evidence" / "data" / "synthetic_ape_daily.csv"
    p.write_text(p.read_text("utf-8").replace("4,10.0,1.666667", "4,9.0,1.666667"), encoding="utf-8")
    code, res = check()
    assert code == 2 and "plot_data_mismatch" in rules(res), res
    assert {f["extra"].get("figure") for f in res["findings"] if f["rule"] == "plot_data_mismatch"} == {"fig_trend"}


def test_changed_method_fact_invalidates_the_schematic(drawn):
    facts = json.loads(json.dumps(FACTS))
    facts["facts"][0]["value"] = "[0.7, 1.3]"
    (drawn / "config" / "method_facts.json").write_text(json.dumps(facts), encoding="utf-8")
    code, res = check()
    assert code == 2 and rules(res).count("schematic_text_mismatch") == 1, res
    f = next(f for f in res["findings"] if f["rule"] == "schematic_text_mismatch")
    assert f["extra"]["figure"] == "fig_flow" and "[0.7, 1.3]" in f["message"]


def test_changed_spec_row_is_a_manifest_mismatch(drawn, c2_spec):
    c2_spec(drawn, lambda d: d["figures"][1].update(caption_draft="Changed caption."))
    code, res = check()
    assert code == 2 and "manifest_mismatch" in rules(res), res


def test_script_mode_entries_are_still_checked_in_full(c2_project, c2_draw):
    """脚本模式的条目照旧全套判（不因新增的图像模型分支而放松）：删掉 layout 记录 → layout_lint_failed。"""
    c2_draw(c2_project)
    code, res = check()
    assert (code, rules(res)) == (0, []), res
    doc = manifest(c2_project)
    doc["figures"][0].pop("layout")
    write_manifest(c2_project, doc)
    code, res = check()
    assert code == 2 and rules(res) == ["layout_lint_failed"], res


def test_render_field_cannot_be_faked_on_a_script_figure(c2_project, c2_draw):
    """脚本条目改写成 render=image_model 但没有 image_model 块 → 不过 schema（manifest_mismatch），不能借此跳过风格判定。"""
    c2_draw(c2_project)
    doc = manifest(c2_project)
    doc["figures"][0]["render"] = "image_model"
    write_manifest(c2_project, doc)
    code, res = check()
    assert code == 2 and rules(res) and set(rules(res)) == {"manifest_mismatch"}, res


# ——————————————————————————— 附图复核 ———————————————————————————

def test_review_packet_carries_the_expected_data_and_the_schematic_spec(drawn):
    code, res = run_script("review_figures", ["--run"])
    assert code == 1 and all(r.startswith("review_pending:figure:") for r in rules(res)), res
    pending = drawn / "台账" / "reviews" / "pending"
    dirs = {d.name.split("_", 1)[1].rsplit("_", 1)[0]: d for d in pending.iterdir()}
    assert sorted(dirs) == THREE
    ab = dirs["fig_ablation"]
    data_md = (ab / "expected_data.md").read_text("utf-8")
    assert "| baseline | 8.75 |" in data_md and "| current | 2.41666675 |" in data_md
    assert (ab / "schematic_spec.md").is_file()
    prompt = (ab / "prompt.md").read_text("utf-8")
    for rule in ("任何文字与规格不逐字一致", "任何箭头与边清单不符", "任何数值与数据表不符"):
        assert rule in prompt, rule
    assert "| baseline | 8.75 |" in prompt                            # 表内嵌进 prompt（冷启动只读本文件 + 图）
    assert "expected_data.md" in prompt and "schematic_spec.md" in prompt
    fl = (dirs["fig_flow"] / "schematic_spec.md").read_text("utf-8")
    assert "1. [input] -> [model]" in fl and '2. [model] -> [out], labelled "x0.96"' in fl
    assert '"GBDT, clip [0.8, 1.2]"' in fl and "exactly 2" in fl
    assert "| baseline | 8.75 |" not in (dirs["fig_flow"] / "expected_data.md").read_text("utf-8")
    man = json.loads((ab / "packet_manifest.json").read_text("utf-8"))
    logical = [f["logical"] for f in man["files"]]
    assert "expected_data.md#fig_ablation" in logical and "schematic_spec.md#fig_ablation" in logical


def test_fingerprint_includes_the_packet_documents(drawn):
    fr = _fr()
    b = fr.current_binding(drawn, "fig_trend")
    files = dict((k, v) for k, v in b["files"])
    docs = _im().review_docs(drawn, json.loads((drawn / "figures" / "figure_spec.json").read_text("utf-8"))["figures"][1])
    assert files["expected_data.md#fig_trend"] == hashlib.sha256(docs["expected_data.md"].encode("utf-8")).hexdigest()
    assert files["schematic_spec.md#fig_trend"] == hashlib.sha256(docs["schematic_spec.md"].encode("utf-8")).hexdigest()
    before = {n: fr.figure_fingerprint(drawn, n) for n in THREE}
    p = drawn / "evidence" / "data" / "synthetic_ape_daily.csv"
    p.write_text(p.read_text("utf-8").replace("4,10.0,1.666667", "4,9.0,1.666667"), encoding="utf-8")
    after = {n: fr.figure_fingerprint(drawn, n) for n in THREE}
    assert after["fig_trend"] != before["fig_trend"]                 # 数据变了：期望数据表变了，复核记录失效
    assert after["fig_ablation"] == before["fig_ablation"] and after["fig_flow"] == before["fig_flow"]
    facts = json.loads(json.dumps(FACTS))
    facts["facts"][1]["value"] = "0.95"
    (drawn / "config" / "method_facts.json").write_text(json.dumps(facts), encoding="utf-8")
    assert fr.figure_fingerprint(drawn, "fig_flow") != after["fig_flow"]


def test_script_figure_binding_is_unchanged(c2_project, c2_draw):
    c2_draw(c2_project)
    b = _fr().current_binding(c2_project, "fig_trend")
    assert [k for k, _ in b["files"]] == ["figures/figure_spec.json#fig_trend", "figures/out/fig_trend.png",
                                          "figures/out/fig_trend.pdf", "figures/figure_manifest.json#fig_trend"]
    prompt = importlib.import_module("scripts.review_figures").build_prompt(
        "fig_trend", json.loads((c2_project / "figures" / "figure_spec.json").read_text("utf-8"))["figures"][1],
        next(e for e in _fr().load_manifest(c2_project).figures if e.name == "fig_trend"))
    own = prompt.split("## 十二、", 1)[0]                              # 契约 §十二 全文照附（含「图像模型图」小节）
    assert "## 图像模型出图" not in own and "### 期望数据表" not in own and "| 4 | 10 |" not in prompt
    assert "的 PNG（600 dpi" in own


def test_codex_backend_prompt_also_inlines_the_tables(drawn):
    rf = importlib.import_module("scripts.review_figures")
    rows = {r["name"]: r for r in json.loads((drawn / "figures" / "figure_spec.json").read_text("utf-8"))["figures"]}
    e = next(x for x in _fr().load_manifest(drawn).figures if x.name == "fig_trend")
    prompt = rf.build_prompt("fig_trend", rows["fig_trend"], e)
    assert "| 4 | 10.0 | 1.666667 |" in prompt and "任何数值与数据表不符" in prompt
    assert "图像模型位图 1536×1024 px" in prompt and "的 PNG（600 dpi" not in prompt   # 附图行不再冒称 600 dpi
