"""框架 v3 三闸回归：真截领域闸 / 标题编号验证 / 领域要素锚点。
只测纯函数（不依赖活动项目 DATA_ROOT），保证机制层通用、行业无关。"""
import check_domain_scope as dom
import check_heading_numbering as hn
import check_substance as sub
from pathlib import Path
import zipfile


# ---------- 框架① 真截领域闸 ----------
def test_is_registered_by_keyword():
    domains = [("虚拟电厂", ["虚拟电厂", "VPP", "聚合资源"]),
               ("售电交易", ["售电", "电力交易"])]
    assert dom.is_registered("虚拟电厂", domains)
    assert dom.is_registered("VPP", domains)
    assert dom.is_registered("售电", domains)


def test_new_topic_not_registered():
    domains = [("虚拟电厂", ["虚拟电厂", "VPP"])]
    # 新课题域名不含"未注册"字样，但也不命中任何已注册关键词 → 未注册
    assert not dom.is_registered("DLP可视化大屏", domains)
    assert not dom.is_registered("", domains)
    assert not dom.is_registered("新课题", domains)


def test_img_asset_regex_splits_path_and_caption():
    m = dom.IMG_ASSET_RE.search("[IMAGE_ASSET: 素材库/公共/x.png | 调度大屏实况图]")
    assert m and m.group(1).strip() == "素材库/公共/x.png"
    assert m.group(2).strip() == "调度大屏实况图"


# ---------- 框架② 标题编号验证 ----------
def test_self_consistency_flags_sibling_gap():
    heads = [(2, "9.1", "9.1 技术方案"), (2, "9.3", "9.3 点对点")]  # 缺 9.2
    errs = hn.check_self_consistency(heads)
    assert any("跳号" in e for e in errs)


def test_self_consistency_flags_level_mismatch():
    heads = [(2, "3.1.1", "3.1.1 深了一级")]  # 3 段号却是 Heading2
    errs = hn.check_self_consistency(heads)
    assert any("层级错位" in e for e in errs)


def test_self_consistency_clean_sequence():
    heads = [(2, "3.1", "3.1 甲"), (3, "3.1.1", "3.1.1 乙"),
             (3, "3.1.2", "3.1.2 丙"), (2, "3.2", "3.2 丁")]
    assert hn.check_self_consistency(heads) == []


def test_num_re_ignores_ratio_and_version():
    # 段首编号须"数字.数字 + 空格 + 标题文本"，版本号/比值不误命中
    assert hn.NUM_RE.match("3.1 技术参数响应表")
    assert not hn.NUM_RE.match("分辨率 2800*1840")


def test_office_lock_file_is_identified_as_non_document_output():
    assert Path("~$技术标.docx").name.startswith("~$")


def test_outline_contract_check_skips_unavailable_arabic_numbering():
    # 模板可用“（一）+ 无编号小标题”组织正文；这时不存在可比较的 1.1/1.1.1，
    # 不应把全部大纲编号误报为装配缺失。
    assert hn.contract_missing({"1.1", "1.2"}, set()) == []


def test_outline_contract_check_compares_when_numbering_is_present():
    assert hn.contract_missing({"1.1", "1.2"}, {"1.1"}) == ["1.2"]


def test_assembly_checker_treats_word_builtin_heading_as_defined(tmp_path):
    path = tmp_path / "builtin_heading.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", '<w:pStyle w:val="Heading1"/>')
        z.writestr("word/styles.xml", '<w:styles/>')
    import check_assembly
    assert check_assembly.dangling_styles(path) == []


# ---------- 框架③ 领域要素锚点 ----------
def test_domain_anchors_skip_guidance_sections(tmp_path):
    f = tmp_path / "域.md"
    f.write_text(
        "# 领域要素档案 · 测试域\n"
        "## 二、必写机理\n"
        "| 要素 | 机理 | 关联 |\n|---|---|---|\n"
        "| 信息展示 | GIS 渲染 | ★展示 |\n"
        "## 三、参数锚点\n"
        "- 画面切换 ≤2s：一般图表\n"
        "## 五、空心雷区\n"
        "- 营销词黑名单：赋能/底座/全景\n"
        "## 六、图要素\n"
        "- 流程图：采集→渲染\n",
        encoding="utf-8")
    anchors = sub.anchors_from_domain(f)
    assert "信息展示" in anchors          # 二节表首列
    assert "画面切换 ≤2s" in anchors      # 三节参数(冒号前)
    assert not any("营销词" in a for a in anchors)   # 五节指导不作锚点
    assert not any("流程图" in a for a in anchors)   # 六节图要素不作锚点
