"""v3 用户复审：生图提示词 lint、图表粘连/承诺书框线闸、指导委员会禁用、出件图片压缩。"""
import re, subprocess, tempfile, unittest, zipfile
from pathlib import Path

import lint_image_prompts as L
import check_layout_adjacency as A
import compress_image as C

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
S1 = '虚拟电厂交易辅助平台“风险监控”页面截图，意图是展示交易员一眼看清头寸、风险敞口与限额占用并及时处置预警；布局为真实产品截图：顶栏导航、一排KPI卡、下方三列面板栅格，图表数值带单位；密度适中、面板不超过9个，风格参照成品深色产品界面，无装饰底图'
S2 = '虚拟电厂运营及交易辅助系统总体架构图，意图是讲清自资源接入到展示交互的分层结构，以及资源聚合、负荷响应、交易辅助三大模块共用同一底座；布局为自下而上分层横条并配右侧安全竖条，铺满16:9画面；密度≤6层、只写短标签，风格参照成品分层架构图'
S3 = '交易规则版本化适配流程图，意图是说明流程链：规则发布→参数集配置（交易品种＋生效日期形成版本）→业务确认→仿真校验（不通过退回参数集配置）→版本生效并留痕→申报校验、偏差考核与策略回测按交易日取参；16:9铺满画面，密度适中、短标签，风格参照成品流程图，具体视觉形式自定'
S3B = '需求响应邀约日端到端流程图，意图是说明流程链：接收邀约→生成事件与预估基线→读取可执行容量推荐组合并仿真→确认冻结基线并通知用户→定稿最终基线→安全校验与操作票审核后下发指令→执行监视（偏差超阈值告警）→核定响应量并结算报送；16:9铺满画面，密度适中、短标签，风格参照成品流程图，具体视觉形式自定'

class PromptLintTests(unittest.TestCase):
    def test_approved_samples_pass(self):
        self.assertEqual(L.lint_one({"type": "实况", "prompt": S1}), [])
        self.assertEqual(L.lint_one({"type": "非实况", "prompt": S2}), [])
        self.assertEqual(L.lint_one({"type": "流程", "prompt": S3}), [])
        self.assertEqual(L.lint_one({"type": "流程", "prompt": S3B}), [])

    def test_must_have_names_exempt(self):
        p = "组织架构图，意图是说明三层组织「必含：需求设计组、开发组、测试组、实施运维组、综合保障组」；布局为树状层级，铺满16:9画面；密度≤9块、短标签"
        self.assertEqual(L.lint_one({"type": "非实况", "prompt": p}), [])

    def test_long_arrow_chain_not_listing(self):
        chain = "→".join(f"步骤{i}" for i in range(14))
        p = f"示例流程图，意图是说明流程链：{chain}；16:9铺满画面，密度适中、短标签，风格参照成品流程图，具体视觉形式自定"
        self.assertEqual(L.lint_one({"type": "流程", "prompt": p}), [])

    def test_requires_intent_layout_density(self):
        errs = L.lint_one({"type": "非实况", "prompt": "总体架构图，白底蓝色"})
        for part in ("意图", "布局", "密度"):
            self.assertTrue(any(part in e for e in errs), part)

    def test_over_enumeration_fails(self):
        p = "架构图，意图是展示分层；布局为分层横条；密度≤6层，" + "、".join(f"模块{i}" for i in range(9))
        self.assertTrue(any("逐项" in e for e in L.lint_one({"type": "非实况", "prompt": p})))

    def test_crowded_diagram_fails(self):
        dense = "白底架构图，意图是展示模块，布局为分层，密度短标签，依据下面正文。每块列职责。"
        errs = L.lint_one({"type": "非实况", "prompt": dense})
        self.assertTrue(any("依据下面正文" in e for e in errs))

    def test_live_requires_screenshot_layout_and_no_scenery(self):
        errs = L.lint_one({"type": "实况", "prompt": "深色大屏，四个面板，底部城市夜景"})
        self.assertTrue(any("意图" in e for e in errs))
        self.assertTrue(any("夜景" in e for e in errs))

    def test_ratio_and_banned_org(self):
        self.assertTrue(any("16:9" in e for e in L.lint_one({"type": "流程", "prompt": "白底流程图，4:3，节点仅短标签"})))
        self.assertTrue(any("领导小组" in e for e in L.lint_one({"type": "非实况", "prompt": "组织架构图，顶部项目指导委员会"})))

    def test_gen_image_wires_lint(self):
        self.assertIn("from lint_image_prompts import lint_one", (SCRIPTS / "gen_image.py").read_text(encoding="utf-8"))


def _docx(body_xml: str) -> str:
    d = tempfile.mkdtemp()
    f = Path(d) / "x.docx"
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("word/document.xml", f'<w:document {W}><w:body>{body_xml}</w:body></w:document>')
    return str(f)


P = lambda t: f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>"
IMG = "<w:p><w:r><w:drawing/></w:r></w:p>"
TBL = lambda r=2, c=2: "<w:tbl>" + ("<w:tr>" + "<w:tc>" + P("x") + "</w:tc>" * 1 + ("<w:tc>" + P("y") + "</w:tc>") * (c - 1) + "</w:tr>") * r + "</w:tbl>"
GAP = "<w:p/>"


class LayoutAdjacencyTests(unittest.TestCase):
    def test_image_then_table_is_stuck(self):
        stuck, _ = A.check_docx(_docx(IMG + P("图25-1 示意") + P("表25-1 指标") + TBL()))
        self.assertEqual(len(stuck), 1)

    def test_body_sentence_or_gap_separates(self):
        ok = IMG + P("图25-1 示意") + P("各项指标如下表所示，按日更新。这是一段足够长的正文说明文字。") + P("表25-1 指标") + TBL() + GAP + IMG
        self.assertEqual(A.check_docx(_docx(ok))[0], [])
        self.assertEqual(len(A.check_docx(_docx(TBL() + IMG))[0]), 1)

    def test_commitment_must_be_boxed(self):
        self.assertEqual(A.check_docx(_docx(P("25.6.1 系统性能承诺书") + P("致：某公司")))[1], ["25.6.1 系统性能承诺书"])
        self.assertEqual(A.check_docx(_docx(P("25.6.1 系统性能承诺书") + TBL(1, 1)))[1], [])

    def test_generate_docx_autobox_and_gap(self):
        src = (SCRIPTS / "generate_docx.js").read_text(encoding="utf-8")
        fn = re.search(r"const BOX_HEAD_RE = .*?\nfunction autoBox\(lines\) \{.*?\n\}", src, re.S).group(0)
        js = fn + ";console.log(JSON.stringify(autoBox(['### 服务响应承诺书','致：甲方','正文','### 保障措施','x'])))"
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, '["### 服务响应承诺书","[BOX]","致：甲方","正文","[/BOX]","### 保障措施","x"]')
        self.assertIn("elements.push(gapPara())", src)


class BannedOrgTermTests(unittest.TestCase):
    def test_find(self):
        import verify_bid
        self.assertEqual(verify_bid.find_banned_org_terms("报项目指导委员会审批"), ["报项目指导委员会"])
        self.assertEqual(verify_bid.find_banned_org_terms("报项目领导小组审批"), [])


class CompressTests(unittest.TestCase):
    def test_resize_to_jpeg(self):
        from PIL import Image
        d = Path(tempfile.mkdtemp())
        src = d / "a.png"
        Image.effect_noise((3200, 1800), 60).convert("RGB").save(src)
        out = C.compress(src, d / "cache")
        self.assertEqual(out.suffix, ".jpg")
        self.assertEqual(Image.open(out).width, 1600)
        self.assertLess(out.stat().st_size, src.stat().st_size)
        self.assertEqual(C.compress(src, d / "cache"), out)   # 缓存命中


if __name__ == "__main__":
    unittest.main()


class RatioTests(unittest.TestCase):
    def test_ratio(self):
        from PIL import Image
        d = Path(tempfile.mkdtemp())
        Image.new("RGB", (1600, 900)).save(d / "a.png"); Image.new("RGB", (2048, 768)).save(d / "b.png")
        self.assertEqual(len(L.check_ratio([d / "a.png", d / "b.png"])), 1)
