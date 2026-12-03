"""W3 · compare_layout：Word 稿渲染成 PDF（优先真 Word，失败回退 LibreOffice）后与 LaTeX PDF 比几何与页数、出并排图。

真 Word 只在本机装了 Microsoft Word 时跑；不可用时同一条测试改用 LibreOffice 并断言渲染器字段。
"""
from __future__ import annotations

import json

import pytest
from PIL import Image

from docx_kit import render as RD
from scripts.compare_layout import compare
from test_w2_helpers import docx_path, findings, rules
from test_2d_helpers import run


def _cmp(root, *argv):
    # W5：compare_layout 也是 S6 后置构建器，缺省只在 config/paper.json.word_compare: true 时跑；手动比对加 --always
    return run("compare_layout", ["--always", *argv], root=root)


def _read(root):
    return json.loads((root / "build" / "docx" / "layout_compare.json").read_text(encoding="utf-8"))


def test_compare_pure_function():
    latex = {"pages": 5, "margin_left_in": 0.68, "margin_right_in": 0.68, "column_width_in": 3.487,
             "column_gap_in": 0.166, "text_top_in": 0.788, "text_bottom_in": 10.39, "body_font_pt": 10.0,
             "per_page": []}
    word = dict(latex, pages=7, column_gap_in=0.20, text_top_in=0.80, body_font_pt=10.08)
    c = compare(latex, word)
    assert c["pages"] == {"latex": 5, "word": 7, "diff": 2}
    assert c["max_column_geometry_error_in"] == pytest.approx(0.034, abs=1e-4)
    assert c["geometry_diff_in"]["column_gap_in"] == pytest.approx(0.034, abs=1e-4)
    assert c["max_vertical_error_in"] == pytest.approx(0.012, abs=1e-4)
    assert c["body_font_pt"]["diff"] == pytest.approx(0.08)
    assert compare(latex, dict(latex, column_gap_in=None))["column_geometry_unmeasured"] == ["column_gap_in"]


def test_libreoffice_render_and_side_by_side(w2_project):
    code, res = _cmp(w2_project, "--renderer", "libreoffice")
    assert code in (0, 1), res
    out = _read(w2_project)
    assert out["renderer"] == "libreoffice" and out["renderer_requested"] == "libreoffice"
    assert out["fallback_reason"] is None
    assert out["latex"]["pages"] == 1 and out["word"]["pages"] >= 1
    assert out["pages"]["diff"] == out["word"]["pages"] - out["latex"]["pages"]
    for k in ("margin_left_in", "margin_right_in", "column_width_in", "column_gap_in"):
        assert k in out["geometry_diff_in"]
    assert out["docx"] == "输出/可编辑稿/paper_editable.docx"
    imgs = [w2_project / p for p in out["images"]]
    assert imgs and all(p.is_file() for p in imgs)
    assert imgs[0].name == "layout_compare_p1.png"
    im = Image.open(imgs[0])
    # 左 LaTeX、右 Word，同 dpi（60）：宽 ≈ 2 × 8.5 in × 60 + 分隔条
    assert im.width == pytest.approx(2 * 510 + 10, abs=4)
    assert (w2_project / "build" / "docx" / "layout_compare_render.pdf").is_file()
    assert out["per_page"][0]["image"] == "build/docx/layout_compare_p1.png"


def test_auto_prefers_word_else_libreoffice(w2_project):
    """auto：装了 Word 就用真 Word（失败回退并写原因）；没装就是 LibreOffice。"""
    code, res = _cmp(w2_project)
    assert code in (0, 1, 2), res
    assert res["execution_status"] == "ok", res
    out = _read(w2_project)
    assert out["renderer_requested"] == "auto"
    if RD.word_available():
        if out["renderer"] == "word":
            assert out["fallback_reason"] is None and out["renderer_detail"].startswith("Microsoft Word")
        else:
            assert out["renderer"] == "libreoffice" and "Word" in out["fallback_reason"]
            assert "layout_renderer_fallback" in rules(res)
    else:
        assert out["renderer"] == "libreoffice" and out["fallback_reason"]


def test_word_unavailable_falls_back_with_reason(w2_project, monkeypatch):
    monkeypatch.setenv(RD.WORD_APP_ENV, "/nonexistent/Microsoft Word.app")
    code, res = _cmp(w2_project)
    out = _read(w2_project)
    assert out["renderer"] == "libreoffice" and "Word" in out["fallback_reason"]
    (f,) = findings(res, "layout_renderer_fallback")
    assert f["severity"] == "warn"


def test_word_timeout_falls_back(monkeypatch, tmp_path, w2_project):
    """Word 卡住（AppleScript 超时）→ RenderError → 回退 LibreOffice，不重试。"""
    calls = []

    def stuck(docx, pdf, *, timeout=60):
        calls.append(timeout)
        raise RD.RenderError(f"AppleScript 超过 {timeout} s 没返回")

    monkeypatch.setattr(RD, "render_word", stuck)
    info = RD.render(docx_path(w2_project), tmp_path / "x.pdf", renderer="auto", timeout=60)
    assert calls == [60]
    assert info["renderer"] == "libreoffice" and "超过 60 s" in info["fallback_reason"]
    assert (tmp_path / "x.pdf").is_file()


def test_word_only_does_not_fall_back(monkeypatch, tmp_path, w2_project):
    monkeypatch.setattr(RD, "render_word", lambda *a, **k: (_ for _ in ()).throw(RD.RenderError("denied")))
    with pytest.raises(RD.RenderError):
        RD.render(docx_path(w2_project), tmp_path / "x.pdf", renderer="word")


def test_page_count_rule(w2_project, monkeypatch):
    """Word 页数比 LaTeX 多 2 页 → layout_page_count（W5：S6 后置构建器，超出容差是警告，退 1、不阻断）。"""
    import scripts.compare_layout as CL

    real = CL.measure_pdf

    def fake(pdf, **kw):
        g = real(pdf, **kw)
        if "layout_compare_render" in str(pdf):
            g["pages"] = g["pages"] + 2
        return g

    monkeypatch.setattr(CL, "measure_pdf", fake)
    code, res = _cmp(w2_project, "--renderer", "libreoffice")
    assert code == 1 and "layout_page_count" in rules(res)
    assert findings(res, "layout_page_count")[0]["severity"] == "warn"


def test_compare_writes_only_layout_compare_files(w2_project):
    from test_w2_helpers import snapshot

    before = snapshot(w2_project)
    _cmp(w2_project, "--renderer", "libreoffice")
    after = snapshot(w2_project)
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    assert changed and all(k.startswith("build/docx/layout_compare") for k in changed)
