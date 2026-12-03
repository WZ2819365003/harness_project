import base64
import io
import tempfile
import unittest
from pathlib import Path

from docx import Document

import check_assembly

# 1×1 透明 PNG，用于嵌图对账用例
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

CH1 = {"标题": "科技项目技术服务方案", "out": "1_方案.docx", "章号": 1}
CH2 = {"标题": "组织机构框图", "out": "2_组织.docx", "章号": 2}

PARA1 = "本项目以一期平台原生扩展为核心思路，覆盖发电类与储能类聚合单元的接入与调控，形成统一管控格局。"
PARA2 = "系统按感知层网络层平台层应用层分层设计，各层职责清晰且可独立迭代，保障规模化接入的稳定性。"
PARA3 = "项目组织由项目负责人统筹，下设四个专业方向专项组，并派驻现场实施组承担部署与验收支撑工作。"


def _chapter1(with_image: bool = True) -> Document:
    d = Document()
    d.add_heading("科技项目技术服务方案", level=1)
    d.add_heading("总体技术方案", level=2)
    d.add_paragraph(PARA1)
    d.add_heading("网络安全拓扑方案", level=2)
    d.add_paragraph(PARA2)
    if with_image:
        d.add_picture(io.BytesIO(PNG_1PX))
    return d


def _chapter2() -> Document:
    d = Document()
    d.add_heading("组织机构框图", level=1)
    d.add_paragraph(PARA3)
    return d


def _assembled(include_ch2: bool = True, drop_para: bool = False,
               drop_heading: bool = False, with_image: bool = True) -> Document:
    d = Document()
    d.add_heading("科技项目技术服务方案", level=1)
    d.add_heading("总体技术方案", level=2)
    if not drop_para:
        d.add_paragraph(PARA1)
    if not drop_heading:
        d.add_heading("网络安全拓扑方案", level=2)
    d.add_paragraph(PARA2)
    if with_image:
        d.add_picture(io.BytesIO(PNG_1PX))
    if include_ch2:
        d.add_heading("组织机构框图", level=1)
        d.add_paragraph(PARA3)
    return d


class CheckAssemblyTests(unittest.TestCase):
    def _run(self, assembled_doc: Document, chapters=(CH1, CH2)) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            _chapter1().save(str(out / CH1["out"]))
            _chapter2().save(str(out / CH2["out"]))
            asm = out / "整本.docx"
            assembled_doc.save(str(asm))
            return check_assembly.check(asm, list(chapters), out)

    def test_intact_assembly_passes(self):
        r = self._run(_assembled())
        self.assertEqual(r["errors"], [])
        self.assertEqual(len(r["passed"]), 2)

    def test_missing_chapter_detected(self):
        r = self._run(_assembled(include_ch2=False))
        self.assertTrue(any("缺章" in e and "组织机构框图" in e for e in r["errors"]))

    def test_char_loss_detected(self):
        r = self._run(_assembled(drop_para=True))
        self.assertTrue(any("字数缩水" in e for e in r["errors"]))

    def test_image_loss_detected(self):
        r = self._run(_assembled(with_image=False))
        self.assertTrue(any("丢图" in e for e in r["errors"]))

    def test_heading_loss_detected(self):
        r = self._run(_assembled(drop_heading=True))
        self.assertTrue(any("丢标题" in e and "网络安全拓扑方案" in e for e in r["errors"]))

    def test_missing_source_docx_is_warning_not_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            _chapter1().save(str(out / CH1["out"]))  # 只生成第 1 章
            asm = out / "整本.docx"
            _assembled().save(str(asm))
            r = check_assembly.check(asm, [CH1, CH2], out)
        self.assertEqual(r["errors"], [])
        self.assertTrue(any("跳过对账" in w for w in r["warnings"]))

    def test_duplicate_image_in_chapter_banned(self):
        # 同一张图（相同二进制）在同一章内出现两次 → 【重复配图】ERROR
        d = Document()
        d.add_heading("科技项目技术服务方案", level=1)
        d.add_heading("总体技术方案", level=2)
        d.add_paragraph(PARA1)
        d.add_picture(io.BytesIO(PNG_1PX))
        d.add_heading("网络安全拓扑方案", level=2)
        d.add_paragraph(PARA2)
        d.add_picture(io.BytesIO(PNG_1PX))  # 同一张图在第 1 章内第二次出现
        d.add_heading("组织机构框图", level=1)
        d.add_paragraph(PARA3)
        r = self._run(d)
        self.assertTrue(any("重复配图" in e and "科技项目技术服务方案" in e for e in r["errors"]))

    def test_same_image_across_chapters_not_flagged(self):
        # 跨章各用一次同图不算重复（只 ban 同章内重复）
        d = _assembled()
        d.add_picture(io.BytesIO(PNG_1PX))  # 第二次出现在第 2 章切片
        r = self._run(d)
        self.assertFalse(any("重复配图" in e for e in r["errors"]))

    def test_dangling_style_detected(self):
        from docx.oxml.ns import qn
        d = _assembled()
        p = d.add_paragraph("样式悬空的段落")
        pPr = p._p.get_or_add_pPr()
        pStyle = pPr.makeelement(qn("w:pStyle"), {qn("w:val"): "SrcOnlyStyle"})
        pPr.append(pStyle)
        r = self._run(d)
        self.assertTrue(any("悬空样式" in e and "SrcOnlyStyle" in e for e in r["errors"]))

    def test_banned_font_in_tech_slice_flagged(self):
        d = _assembled()
        # 第 2 章切片内塞一个 Calibri run
        p = d.add_paragraph()
        r = p.add_run("字体违规的段落内容")
        r.font.name = "Calibri"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            _chapter1().save(str(out / CH1["out"]))
            _chapter2().save(str(out / CH2["out"]))
            asm = out / "整本.docx"
            d.save(str(asm))
            res = check_assembly.check(asm, [CH1, CH2], out,
                                       banned_fonts={"calibri"}, allowed_ea={"宋体"})
        self.assertTrue(any("违禁字体" in e and "组织机构框图" in e for e in res["errors"]))

    def test_framework_own_fonts_outside_chapters_not_flagged(self):
        d = Document()
        p = d.add_paragraph()  # 章外（框架商务部分）用 Calibri，不应报
        r = p.add_run("框架封面文字")
        r.font.name = "Calibri"
        d.add_heading("科技项目技术服务方案", level=1)
        d.add_heading("总体技术方案", level=2)
        d.add_paragraph(PARA1)
        d.add_heading("网络安全拓扑方案", level=2)
        d.add_paragraph(PARA2)
        d.add_picture(io.BytesIO(PNG_1PX))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            _chapter1().save(str(out / CH1["out"]))
            asm = out / "整本.docx"
            d.save(str(asm))
            res = check_assembly.check(asm, [CH1], out,
                                       banned_fonts={"calibri"}, allowed_ea={"宋体"})
        self.assertFalse(any("违禁字体" in e for e in res["errors"]))

    def test_numbered_chapter_heading_still_matched(self):
        # 框架里的章标题常带"（一）"等前缀编号，归一化后仍应命中
        d = Document()
        d.add_heading("（一）科技项目技术服务方案", level=1)
        d.add_heading("总体技术方案", level=2)
        d.add_paragraph(PARA1)
        d.add_heading("网络安全拓扑方案", level=2)
        d.add_paragraph(PARA2)
        d.add_picture(io.BytesIO(PNG_1PX))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            _chapter1().save(str(out / CH1["out"]))
            asm = out / "整本.docx"
            d.save(str(asm))
            r = check_assembly.check(asm, [CH1], out)
        self.assertEqual(r["errors"], [])


if __name__ == "__main__":
    unittest.main()
