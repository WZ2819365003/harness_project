import json
from pathlib import Path

import pytest
from docx import Document

from extract_template_format import (
    build_format,
    extract_to_config,
    format_fingerprint,
    template_fingerprints,
)


def _template(path: Path, text: str = "这是一个足够长的正文段落，用于测量模板的实际生效格式。"):
    doc = Document()
    for _ in range(20):
        doc.add_paragraph(text)
    doc.save(path)


def test_binding_hashes_and_dry_run(tmp_path):
    template = tmp_path / "template.docx"
    _template(template)
    result = extract_to_config(tmp_path, template, dry_run=True)
    binding = result["binding"]
    assert binding["templates"] == template_fingerprints(template)
    assert binding["format_sha256"] == format_fingerprint({"格式": result["format"], "页眉页脚": result["config"]["页眉页脚"]})
    assert not (tmp_path / "config" / "格式配置.json").exists()

    template.write_bytes(template.read_bytes() + b"x")
    changed = extract_to_config(tmp_path, template, dry_run=True)
    assert changed["binding"]["templates"][0]["sha256"] != binding["templates"][0]["sha256"]


def test_equal_heading_and_body_font_is_accepted():
    preset = {
        "正文字体": {"eastAsia": "宋体", "ascii": "Times New Roman"},
        "标题字体": {"eastAsia": "黑体"},
        "章标题字号": 28, "节标题字号": 24, "子节标题字号": 20,
    }
    report = []
    result = build_format(
        {"样本段数": 20, "eastAsia": "宋体", "sz": "24", "_分布": {"sz": {"24": 20}}},
        {1: {"sz": "28", "eastAsia": "宋体"}, 2: {"sz": "24", "eastAsia": "宋体"}},
        {}, {}, {"页眉": None, "页脚": None}, preset, report, True,
    )
    assert result["标题字体"]["eastAsia"] == "宋体"


def test_missing_or_empty_template_fails(tmp_path):
    with pytest.raises(FileNotFoundError):
        extract_to_config(tmp_path, tmp_path / "missing.docx", dry_run=True)
    empty = tmp_path / "empty.docx"
    empty.touch()
    with pytest.raises(ValueError):
        extract_to_config(tmp_path, empty, dry_run=True)
