"""W3 · flatten 为 IEEE 版式留的标记：`\\IEEEPARstart` → 首字下沉标记；`figure*`/`table*` → 前后单栏节标记。行号不变。"""
from __future__ import annotations

from docx_kit.flatten import flatten


def test_parstart_and_wide_float_markers(w3_rich):
    r = flatten(w3_rich)
    assert "\\label{harness-dropcap-1}Short\\label{harness-dropcap-1-end}-term" in r.text
    assert "\\par\\label{harness-wide-begin-1}\\par \\begin{figure*}" in r.text
    assert "\\end{figure*}\\par\\label{harness-wide-end-1}\\par " in r.text
    assert r.text.count("harness-wide-begin") == 1 and "\\begin{table*}" not in r.text


def test_markers_do_not_shift_lines(w3_rich):
    """标记只在行内插入：flat.tex 的行与源行一一对应（报错清单的「文件:行」照样准）。"""
    src = (w3_rich / "paper" / "sections" / "experiments.tex").read_text(encoding="utf-8").splitlines()
    r = flatten(w3_rich)
    lines = r.text.splitlines()
    i = next(k for k, ln in enumerate(lines) if "harness-wide-begin-1" in ln)
    j = next(k for k, ln in enumerate(src) if "\\begin{figure*}" in ln)
    assert lines[i + 1].strip() == src[j + 1].strip() == "\\centering"
