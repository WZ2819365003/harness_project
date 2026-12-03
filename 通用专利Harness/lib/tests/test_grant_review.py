import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import build_search_queries as bsq  # noqa: E402
import analyze_grant_prospect as agp  # noqa: E402
import check_grant_risk as cgr  # noqa: E402
from conftest import make_cfg  # noqa: E402

CFG = make_cfg(n_pillars=2)


def _write_hits(tmp_path, pid, n=5, with_id=True):
    d = tmp_path / "检索结果"; d.mkdir(exist_ok=True)
    lines = ["# 检索结果", ""]
    for i in range(n):
        ident = f"CN11{i}234567A " if with_id else ""
        lines.append(f"- {ident}《某某方法》——技术要点若干，与本支柱的异同判断")
    (d / f"{pid}.md").write_text("\n".join(lines), encoding="utf-8")



def _report(risk="低", extra="") -> str:
    secs = []
    for p in CFG["支柱"]:
        secs.append(
            f"""## {p['id']} {p['名称']}
- 最接近对比文件：CN114123456A《一种空调负荷聚合调控方法》——以静态额定容量评估可调能力
- 共同特征：均对空调负荷做聚合建模并下发调控指令
- 区别特征：{p['关键区别']}
- 风险等级：{risk}
- 规避建议：在独权中限定热动态方程的反向映射步骤{extra}
"""
        )
    return "# 授权前景分析\n\n" + "\n".join(secs)


def test_build_queries_covers_every_pillar():
    q = bsq.build(CFG)
    assert set(q) == {"P1", "P2"}
    for pid, queries in q.items():
        assert len(queries) >= 3, f"{pid} 检索式太少，形不成检索面"
        assert any("IPC" in x for x in queries), "应给出 IPC 分类号建议行"


def test_build_queries_uses_key_difference_terms():
    q = bsq.build(CFG)
    joined = " ".join(q["P1"])
    assert "空调" in joined or "虚拟电厂" in joined


def test_init_report_has_section_per_pillar_with_placeholders():
    md = agp.init_report(CFG)
    assert "## P1" in md and "## P2" in md
    assert md.count("<待填>") >= 2 * 5, "五个字段都应留占位符待填"


def test_parse_report_reads_all_five_fields():
    got = agp.parse_report(_report())
    assert set(got) == {"P1", "P2"}
    assert got["P1"]["风险等级"] == "低"
    assert got["P1"]["最接近对比文件"].startswith("CN114123456A")


def test_low_and_medium_risk_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(cgr.load_config, "CONFIG_DIR", tmp_path)
    for pid in ("P1", "P2"):
        _write_hits(tmp_path, pid)
    for risk in ("低", "中"):
        assert cgr.check(CFG, agp.parse_report(_report(risk))) == []


def test_high_risk_blocks_without_resolution():
    errs = cgr.check(CFG, agp.parse_report(_report("高")))
    assert any("高风险" in e for e in errs)
    assert len(errs) >= 2, "两个支柱都是高风险应各报一条"


def test_high_risk_passes_when_resolved(tmp_path, monkeypatch):
    monkeypatch.setattr(cgr.load_config, "CONFIG_DIR", tmp_path)
    for pid in ("P1", "P2"):
        _write_hits(tmp_path, pid)
    md = _report("高", extra="\n- 已处理：已将区别特征下位化为「以热动态方程反向映射」，并追加启停间隔约束")
    assert cgr.check(CFG, agp.parse_report(md)) == []


def test_placeholder_field_reports_error():
    md = _report().replace(
        "- 区别特征：" + CFG["支柱"][0]["关键区别"], "- 区别特征：<待填>"
    )
    errs = cgr.check(CFG, agp.parse_report(md))
    assert any("区别特征" in e and "P1" in e for e in errs)


def test_missing_pillar_section_reports_error():
    md = _report().split("## P2")[0]
    errs = cgr.check(CFG, agp.parse_report(md))
    assert any("P2" in e for e in errs)


def test_invalid_risk_level_reports_error():
    md = _report().replace("- 风险等级：低", "- 风险等级：还行")
    errs = cgr.check(CFG, agp.parse_report(md))
    assert any("风险等级" in e for e in errs)


# ---------- 检索证据链（codex + GPT 两轮审计独立指出的漏洞）----------

def test_missing_retrieval_file_is_blocked(tmp_path, monkeypatch):
    """检索结果目录为空却放行——这是审计抓到的真实漏洞。"""
    monkeypatch.setattr(cgr.load_config, "CONFIG_DIR", tmp_path)
    errs = cgr.check(CFG, agp.parse_report(_report()))
    assert any("没有检索结果文件" in e for e in errs)


def test_too_few_hits_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(cgr.load_config, "CONFIG_DIR", tmp_path)
    for pid in ("P1", "P2"):
        _write_hits(tmp_path, pid, n=2)
    errs = cgr.check(CFG, agp.parse_report(_report()))
    assert any("检索面不足" in e for e in errs)


def test_hits_without_identifier_are_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(cgr.load_config, "CONFIG_DIR", tmp_path)
    for pid in ("P1", "P2"):
        _write_hits(tmp_path, pid, n=5, with_id=False)
    errs = cgr.check(CFG, agp.parse_report(_report()))
    assert any("可定位标识" in e for e in errs)


def test_complete_evidence_chain_passes(tmp_path, monkeypatch):
    monkeypatch.setattr(cgr.load_config, "CONFIG_DIR", tmp_path)
    for pid in ("P1", "P2"):
        _write_hits(tmp_path, pid, n=5)
    assert cgr.check(CFG, agp.parse_report(_report())) == []


def test_formula_composition_not_compared_for_non_algorithmic():
    """非算法类不与算法类范例比公式密度。

    硬判据已按 `算法类: false` 关闭，构成对照若仍照比并打「明显偏薄」，
    等于一边放行一边劝人去凑公式——工艺稿的推导本就落在步骤与参数上。
    """
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
    import verify_patent as vp
    text = "## 5.技术方案\n### 5.1 甲 [P1]\n" + "工艺步骤。" * 200 + "\n"
    cfg = {"支柱": [{"id": "P1"}], "算法类": False}
    line = [x for x in vp.advisories(text, cfg) if x.strip().startswith("公式")][0]
    assert "非算法类" in line and "明显偏薄" not in line

    cfg_algo = dict(cfg, 算法类=True)
    line2 = [x for x in vp.advisories(text, cfg_algo) if x.strip().startswith("公式")][0]
    assert "范例" in line2
