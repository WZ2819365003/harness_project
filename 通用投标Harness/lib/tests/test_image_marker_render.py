"""图位标记渲染：提示词里含方括号时不得静默丢图。

2026-09 试写实测：3.2 模块 md 里 3 处 [IMAGE:]，渲染只出 2 张，无任何报错。
根因是旧正则 `([^\]|]+?)` 在提示词首个 `]`（如"光伏[源]"）处提前截断、整条标记失配，
图被静默丢弃——不报错、不留痕，属最危险的一类缺陷。
"""
import json
import pathlib
import subprocess
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
GEN = ROOT / "lib" / "scripts" / "generate_docx.js"

DRAFT = """## 3.2 核心能源资产管理

四层能力框架对三类资产差异化落地，其对应关系如下图所示。

[IMAGE: 非实况图。核心能源资产管理能力框架示意图，白底专业风：纵向为监测、分析、控制、台账四层，横向为光伏[源]、储能[储]、配电与负荷[网荷]三类资产，16:9 横版，图中不加标题 | 图 四层能力框架图]

### 3.2.1 光伏电站管理

光伏侧以理论出力模型作为基准量，偏差归因收敛到可派工的具体对象。

[IMAGE: 实况图。光伏电站管理界面数据大屏，16:9，深蓝近黑底配青橙高亮，左上角为 logo 与系统名，中列为实际与理论出力对比曲线，图中不加图题 | 图 光伏电站管理实况图]
"""


@pytest.fixture
def project(tmp_path):
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        json.dumps({"项目名称": "测试项目"}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿" / "3_资产.md").write_text(DRAFT, encoding="utf-8")
    return tmp_path


def _render(project):
    out = project / "输出" / "out.docx"
    r = subprocess.run(["node", str(GEN), str(project / "草稿" / "3_资产.md"), "--out", str(out)],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    return out, r.stdout + r.stderr


def test_bracketed_prompt_still_renders(project):
    """提示词含 [源]/[储]/[网荷] 方括号时，两张图都要渲染出来，不能少。"""
    _, log = _render(project)
    assert "图:2" in log, f"含方括号的图位被静默丢弃，渲染日志：{log}"


def test_both_captions_present(project):
    """两条图注都应生成并自动编号。"""
    out, _ = _render(project)
    with zipfile.ZipFile(out) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    assert "四层能力框架图" in xml, "含方括号那张的图注丢失"
    assert "光伏电站管理实况图" in xml, "第二张图注丢失"


def test_unparsable_marker_warns_instead_of_silent_drop(project, tmp_path):
    """真解析不了时要出告警，不许静默跳过（本次缺陷的根本教训）。"""
    bad = tmp_path / "草稿" / "bad.md"
    bad.write_text("## 测试\n\n引出句。\n\n[IMAGE: 缺少右括号的标记 | 图 某图\n", encoding="utf-8")
    out = tmp_path / "输出" / "bad.docx"
    r = subprocess.run(["node", str(GEN), str(bad), "--out", str(out)],
                       capture_output=True, text=True, cwd=str(ROOT))
    log = r.stdout + r.stderr
    assert ("未闭合" in log or "未能解析" in log), f"标记失配时没有告警，会重演静默丢图：{log}"
