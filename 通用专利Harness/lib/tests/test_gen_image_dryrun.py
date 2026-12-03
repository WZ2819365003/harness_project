"""生图脚本的安全阀测试：批量生图是花钱操作，默认必须只 dry-run。"""
import sys
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "scripts"))
import gen_image  # noqa: E402

DRAFT = """## 5.技术方案
本方法的流程如下图所示。
[IMAGE: 流程图。白底黑线方法流程示意图，纵向三阶段串联：统一参数映射到功率边界反推再到可调容量求解 | 建模方法流程图]

## 6.实施例
系统驾驶舱如下图所示。
[IMAGE: 界面示意图。调控系统驾驶舱版面示意图，顶部四个指标卡显示接入总量47625个与聚合能力1234.13MW | 驾驶舱首页]
"""


@pytest.fixture
def draft(tmp_path):
    for sub in ("config", "草稿", "素材库"):
        (tmp_path / sub).mkdir()
    p = tmp_path / "草稿" / "05_技术方案.md"
    p.write_text(DRAFT, encoding="utf-8")
    return p


@pytest.fixture
def no_network(monkeypatch):
    """任何真实网络调用都让测试炸掉——安全阀失效必须被发现。"""
    calls = []

    def boom(*a, **k):
        calls.append(a)
        raise AssertionError("安全阀失效：dry-run 竟然发起了真实 API 调用（花钱）")

    monkeypatch.setattr(gen_image, "_curl", boom)
    return calls


def test_two_paradigms_are_defined():
    assert "界面示意图" in gen_image.STYLE
    assert "流程图" in gen_image.STYLE
    assert "白底黑线" in gen_image.STYLE["流程图"]
    assert "不出现任何公司名与品牌" in gen_image.STYLE["界面示意图"]


def test_appendix_paradigm_has_no_dark_screen_style():
    """1–5 章的附图范式绝不能带深色大屏风格——那样出的图不能当正式附图。"""
    for typ in ("技术路线图", "流程图", "架构图", "示意图"):
        style = gen_image.STYLE[typ]
        for bad in ("深色", "深蓝", "辉光", "大屏"):
            assert bad not in style, f"{typ} 范式里混入了界面词「{bad}」"


def test_wrap_prompt_appends_common_constraints():
    p = gen_image.wrap_prompt("流程图", "白底黑线方法流程示意图，纵向三阶段串联")
    assert "16:9横版" in p
    assert "图中不加任何标题" in p
    assert "全中文标注" in p


def test_dry_run_lists_placeholders_without_network(draft, no_network, capsys):
    gen_image.batch(draft, go=False, apply=False, only=None,
                    size=gen_image.DEFAULT_SIZE, quality="low", force=False)
    out = capsys.readouterr().out
    assert "建模方法流程图" in out
    assert "驾驶舱首页" in out
    assert "dry-run" in out


def test_go_is_refused_when_project_switch_is_off(draft, no_network, capsys):
    (draft.parent.parent / "config" / "项目配置.json").write_text(
        json.dumps({"发明名称": "x", "AI生图": {"启用": False}}, ensure_ascii=False),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as ei:
        gen_image.batch(draft, go=True, apply=False, only=None,
                        size=gen_image.DEFAULT_SIZE, quality="low", force=False)
    # 必须是"开关未开"这个原因，不能是缺 API key 之类的巧合退出
    assert "AI生图" in str(ei.value) and "未开" in str(ei.value)


def test_default_quality_is_low():
    """minirouter 网关 60s 掐连接：quality 必须是 low，medium 以上必超时。"""
    src = (ROOT / "lib" / "scripts" / "gen_image.py").read_text(encoding="utf-8")
    assert '"low"' in src
    assert "--http1.1" in src, "底层必须走 curl+http1.1（Cloudflare 按 TLS 指纹掐 urllib）"
