"""wave 拼接测试。

codex 审计发现：该脚本从投标 Harness 移植时层级没改（写死 `#####`），而专利的最小写作
单元是 `#### （n）`，拼接一个都命中不了；且此前**完全没有测试覆盖**。
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import assemble_subsections as asub  # noqa: E402

DRAFT = """## 5.技术方案
### 5.1 建模方法 [P1]
引入段。

#### （1）参数映射 [P1-1]
旧内容甲。

[TABLE: 旧表]

#### （2）边界反推 [P1-2]
旧内容乙。

### 5.2 另一方法 [P2]
其它内容，不该被动到。
"""

PART = """#### （1）参数映射 [P1-1]
新内容甲，包含步骤①②③与取值范围0.1至0.9。

[TABLE: 新表]

| A | B |
|---|---|
| 1 | 2 |
"""


def test_detect_level_finds_patent_subpoint_level():
    """专利小点是 4 级标题——自动识别必须给出 4，不是投标的 5。"""
    assert asub.detect_level(PART) == 4


def test_detect_level_still_handles_bid_style_five():
    assert asub.detect_level("##### 子功能A\n内容\n") == 5


def test_split_subsections_by_detected_level():
    got = asub.split_subsections(PART)
    assert list(got) == ["（1）参数映射 [P1-1]"]
    assert "新内容甲" in got["（1）参数映射 [P1-1]"]


def test_replace_hits_patent_subpoint(tmp_path):
    lines = DRAFT.splitlines()
    out, ok = asub.replace_subsection(
        lines, "（1）参数映射 [P1-1]", "新内容甲。", level=4
    )
    assert ok, "4 级小点必须能命中——写死 5 级时这里永远 False"
    text = "\n".join(out)
    assert "新内容甲。" in text
    assert "旧内容甲" not in text


def test_replace_does_not_touch_sibling_or_parent(tmp_path):
    lines = DRAFT.splitlines()
    out, ok = asub.replace_subsection(lines, "（1）参数映射 [P1-1]", "新甲", level=4)
    text = "\n".join(out)
    assert ok
    assert "旧内容乙" in text, "兄弟小点被误删"
    assert "其它内容，不该被动到。" in text, "邻节被误删"
    assert "### 5.1 建模方法 [P1]" in text, "父节标题被误删"


def test_replace_stops_at_higher_level_heading():
    """替换范围必须止于下一个同级或更高级标题，不能吃掉后面的 ### 节。"""
    lines = DRAFT.splitlines()
    out, _ = asub.replace_subsection(lines, "（2）边界反推 [P1-2]", "新乙", level=4)
    text = "\n".join(out)
    assert "### 5.2 另一方法 [P2]" in text
    assert "新乙" in text


def test_idempotent(tmp_path):
    lines = DRAFT.splitlines()
    once, _ = asub.replace_subsection(lines, "（1）参数映射 [P1-1]", "新甲", level=4)
    twice, _ = asub.replace_subsection(once, "（1）参数映射 [P1-1]", "新甲", level=4)
    assert once == twice


def test_cli_reports_miss_and_exits_nonzero(tmp_path, capsys):
    draft = tmp_path / "05.md"
    draft.write_text(DRAFT, encoding="utf-8")
    part = tmp_path / "p.md"
    part.write_text("#### （9）不存在的小点 [P9-9]\n内容\n", encoding="utf-8")
    rc = asub.main(["--draft", str(draft), "--parts", str(part)])
    assert rc == 1
    assert "未命中" in capsys.readouterr().out


def test_cli_writes_and_warns_about_gate(tmp_path, capsys):
    draft = tmp_path / "05.md"
    draft.write_text(DRAFT, encoding="utf-8")
    part = tmp_path / "p.md"
    part.write_text(PART, encoding="utf-8")
    rc = asub.main(["--draft", str(draft), "--parts", str(part)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "新内容甲" in draft.read_text(encoding="utf-8")
    assert "check_draft_scope" in out, "拼接绕过写后闸，必须提示补跑"
