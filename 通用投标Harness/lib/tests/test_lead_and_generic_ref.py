import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_lead_paragraphs as L
import generic_reference as G

GOOD = "本节说明项目质量保证措施，从质量体系与质量计划、代码质量与评审控制、阶段质量门禁与缺陷闭环三个方面展开，坚持过程合规、门禁量化、问题前移原则，各阶段以量化指标作为准出判据，前一阶段不达标不得进入下一阶段。"

def _probs(body):
    return L.blocking(L.check("## 质量保证措施\n\n" + body + "\n"))

def test_short_lead_blocked():
    assert _probs("质量保证如下表所示。")

def test_colloquial_blocked():
    assert _probs(GOOD.replace("本节", "其实咱们这一节"))

def test_good_lead_passes():
    assert 80 <= L.cjk(GOOD) <= 150 and not _probs(GOOD)

def test_heading_followed_by_subheading_skipped():
    assert not L.blocking(L.check("## 甲\n\n### 乙\n\n" + GOOD + "\n"))

def test_generic_routes():
    assert G.route(["项目建议书", "培训方案"]) is not None
    assert G.route(["项目建议书", "运维服务方案"]) is not None

def test_specific_returns_none():
    assert G.route(["项目建议书", "系统功能"]) is None
    assert G.reference_for(["项目建议书", "总体架构"]) in (None, "")

def test_verify_bid_wires_lead_check():
    src = (Path(__file__).resolve().parents[1] / "scripts" / "verify_bid.py").read_text(encoding="utf-8")
    assert "check_lead_paragraphs" in src and "引子段不合格" in src

def test_build_packs_uses_generic_reference():
    src = (Path(__file__).resolve().parents[1] / "scripts" / "build_packs.py").read_text(encoding="utf-8")
    assert "generic_reference_for" in src


def test_sensitive_terms_gate_and_lint():
    import sensitive_terms as S, lint_image_prompts as LI
    assert S.find_sensitive("安全管理实行三权分立，现场支持兜底") == ["三权分立", "兜底"]
    assert not S.find_sensitive("系统管理员、安全管理员、审计管理员三员分离")
    assert "三权分立" in LI.BANNED_ALL
    src = (Path(__file__).resolve().parents[1] / "scripts" / "verify_bid.py").read_text(encoding="utf-8")
    assert "find_sensitive(own_text)" in src
