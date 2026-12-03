"""行间公式渲染：范例交底书有 62 个行间公式，公式必须是真正的 Word 公式对象。"""
import json
import re
import subprocess
import zipfile
import pathlib

import pytest
from docx import Document

ROOT = pathlib.Path(__file__).resolve().parents[2]
GEN = ROOT / "lib" / "scripts" / "generate_docx.js"

DRAFT = r"""## 5.技术方案
### 5.1 建模方法 [P1]
#### （1）功率边界反推 [P1-1]
本步骤解决静态参数无法反映动态可调容量的问题。输入为室温与热惯性，采集周期40秒。
功率调节边界由热动态方程反向求解得到：

[FORMULA: P_{flex}^{up}(t) = \min(P_{rated}, \frac{T_{max} - T(t)}{\tau \cdot COP})]

其中热惯性系数取值范围为0.008至0.018。总输送功率的优化目标函数为：

[FORMULA: P_{total} = \sum_{i=1}^{N} \frac{\rho g Q_i H_i}{\eta_i}]

区别于现有技术以额定功率为上限的做法，本方法的边界随室温动态变化。
"""


@pytest.fixture
def project(tmp_path):
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "草稿" / "05_技术方案.md").write_text(DRAFT, encoding="utf-8")
    return tmp_path


def _render(project):
    out = project / "输出" / "out.docx"
    r = subprocess.run(
        ["node", str(GEN), str(project / "草稿" / "05_技术方案.md"), "--out", str(out)],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    assert r.returncode == 0, r.stderr
    return out, r.stdout + r.stderr


def _document_xml(path):
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode("utf-8")


def test_formula_becomes_real_omml_object(project):
    """核心：公式必须是 OMML 公式对象，不是一串普通文本。"""
    out, _ = _render(project)
    xml = _document_xml(out)
    assert "<m:oMath" in xml, "公式没有生成 OMML 对象——渲染成普通文本了"
    assert xml.count("<m:oMath") >= 2, "两条公式应各生成一个公式对象"


def test_fraction_and_sum_structures_are_built(project):
    out, _ = _render(project)
    xml = _document_xml(out)
    assert "<m:f>" in xml, "分式没有生成 m:f 结构"
    assert "<m:nary" in xml or "<m:sSubSup" in xml, "求和没有生成 n 元运算符结构"
    assert "<m:sSup" in xml or "<m:sSubSup" in xml, "上标没有生成"
    assert "<m:sSub" in xml or "<m:sSubSup" in xml, "下标没有生成"


def test_greek_letters_survive(project):
    out, _ = _render(project)
    xml = _document_xml(out)
    for ch in ("τ", "ρ", "η"):
        assert ch in xml, f"希腊字母 {ch} 丢失"


def test_formula_marker_does_not_leak_as_text(project):
    out, _ = _render(project)
    d = Document(str(out))
    text = "\n".join(p.text for p in d.paragraphs)
    assert "[FORMULA" not in text
    assert "\\frac" not in text, "LaTeX 源码不能原样漏进正文"


def test_render_reports_formula_count(project):
    _out, log = _render(project)
    assert "行间公式 2 个" in log


def test_unparsable_formula_degrades_without_crashing(project):
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n公式如下：\n[FORMULA: \\weird{{{ unbalanced ]\n",
        encoding="utf-8",
    )
    out, _ = _render(project)
    xml = _document_xml(out)
    assert "<m:oMath" in xml, "解析失败也要降级成公式对象，不能整篇渲染崩掉"


def test_formula_containing_square_brackets_is_parsed(project):
    """公式体内含方括号（\\sum[...]、\\mathbb{1}[...]）不能被截断——
    非贪婪正则会在第一个 ] 处断开，导致公式漏渲染且 [FORMULA 字样漏进 Word。"""
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n损失函数为：\n"
        r"[FORMULA: \mathcal{L} = \sum_{t} [\rho(G_t) + \rho(L_t)] + \lambda \Omega]"
        "\n\n触发条件为：\n"
        r"[FORMULA: \hat{\pi}_t = A_t - \kappa \hat{e}_t \mathbb{1}[S_t > S_{thr}]]"
        "\n",
        encoding="utf-8",
    )
    out, log = _render(project)
    xml = _document_xml(out)
    assert xml.count("<m:oMath") >= 2, "含方括号的公式被截断了"
    d = Document(str(out))
    text = "\n".join(p.text for p in d.paragraphs)
    assert "[FORMULA" not in text
    assert "行间公式 2 个" in log


# ---------- 空占位框与字面空格（实测被用户在成稿里抓到） ----------

BOXY = r"""## 5.技术方案
### 5.1 分配方法 [P1]
#### （1）层内分配量确定 [P1-1]
本步骤解决层内多个合格资源之间分配量未定的问题。输入为各资源可调幅度与分层结果。
第 i 个资源的分配量由下式确定：

[FORMULA: x_i = \min(\Delta P_i, D_k - \sum_{m \prec i} x_m)]

其中 xi 为第 i 个资源的分配量。区别于现有技术按容量比例分摊的做法，本方法按序占用。
"""


@pytest.fixture
def boxy_project(tmp_path):
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "草稿" / "05_技术方案.md").write_text(BOXY, encoding="utf-8")
    return tmp_path


def _math_xml(xml):
    """只取公式部分，避免正文里的空格干扰断言。"""
    return "".join(re.findall(r"<m:oMath\b.*?</m:oMath>", xml, re.S))


def _math_text(math_xml):
    """公式的可读文本。

    **必须用它做"内容有没有漏"的断言**：OMML 里每个字符是独立的 `<m:t>`
    （`round` 是 r/o/u/n/d 五个 run），直接在 XML 上搜整词永远搜不到，
    写成 `assert "mathrm" not in xml` 会是一条永远通过的空断言。
    """
    return "".join(re.findall(r"<m:t[^>]*>(.*?)</m:t>", math_xml, re.S))


def test_no_empty_math_run_placeholders(boxy_project):
    """空的 <m:r><m:t></m:t></m:r> 在 Word 里显示为虚线空占位框。

    实测：`\\min` 走 MathFunction 且 children 为空 → `min ⬚`；
    `\\sum` 的 children 为空 → `Σ ⬚ x_m`。成稿里两个框都被用户看到了。
    """
    out, _ = _render(boxy_project)
    m = _math_xml(_document_xml(out))
    assert m, "没取到公式 XML"
    empties = re.findall(r"<m:t[^>]*>\s*</m:t>|<m:t[^>]*/>", m)
    assert not empties, f"公式里有 {len(empties)} 个空 run，会渲染成虚线空占位框"


def test_no_literal_spaces_inside_formula(boxy_project):
    """LaTeX 的空白是分隔符不是排版指令，不该变成公式里的真空格。"""
    out, _ = _render(boxy_project)
    m = _math_xml(_document_xml(out))
    spacey = [t for t in re.findall(r"<m:t[^>]*>(.*?)</m:t>", m, re.S) if t.strip() != t or t == " "]
    assert not spacey, f"公式里混进了字面空格 run: {spacey!r}"


def test_sum_carries_its_summand(boxy_project):
    r"""被求和式必须真的出现在渲染结果里。

    两条互相制约的实测教训：
      ① MathSum 的 children 为空时 Word 画一个虚线空占位框（`Σ ⬚ x_m`）；
      ② 但**只有下标时不能用 MathSum**——docx 会输出 `<m:supHide m:val="1"/>`，
         LibreOffice 处理该属性时把整个 `<m:e>` 渲染成方框，转出的 PDF 是坏的。
    所以这里不锁"必须用 nary"，只锁"被求和式看得见"。
    """
    out, _ = _render(boxy_project)
    m = _math_xml(_document_xml(out))
    txt = _math_text(m)
    assert "∑" in txt or "<m:nary" in m, f"求和号没渲染出来：{txt!r}"
    assert "x" in txt.split("∑", 1)[-1] if "∑" in txt else True, \
        f"求和号之后没有被求和式：{txt!r}"
    # 无论走哪条路径，都不许留空占位
    assert not re.findall(r"<m:t[^>]*>\s*</m:t>|<m:t[^>]*/>", m), "公式里有空占位框"


def test_sum_with_only_subscript_avoids_nary(tmp_path):
    r"""`\sum_i y_i` 只有下标 → 必须走回退路径，不能生成 nary。

    生成 nary 的 XML 完全合规、Word 里也正常，但 LibreOffice 转 PDF 时
    被求和式变方框——而 PDF 才是最终交付件。
    """
    import json as _json, subprocess as _sp, zipfile as _zip
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        _json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n### 5.1 某方法 [P1]\n#### （1）某小点 [P1-1]\n"
        "本步骤解决求和渲染问题。输入为分量序列，采集周期1分钟。重构式为：\n\n"
        "[FORMULA: y_{net}(t) = \\sum_i y_i(t)]\n\n"
        "其中 i 遍历分量。区别于现有技术，本方法逐分量重构。\n",
        encoding="utf-8")
    out = tmp_path / "输出" / "out.docx"
    r = _sp.run(["node", str(GEN), str(tmp_path / "草稿" / "05_技术方案.md"), "--out", str(out)],
                capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    with _zip.ZipFile(out) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    m = _math_xml(xml)
    assert "<m:nary" not in m, "只有下标的求和仍生成了 nary，PDF 里会出方框"
    txt = _math_text(m)
    assert "∑" in txt and "y" in txt.split("∑", 1)[-1], f"求和体没渲染：{txt!r}"


def test_prec_symbol_is_not_literal_word(boxy_project):
    """未登记的命令会退化成字面英文单词（实测 \\prec 渲染成了 'prec'）。"""
    out, _ = _render(boxy_project)
    txt = _math_text(_math_xml(_document_xml(out)))
    assert "prec" not in txt, f"\\prec 退化成了字面单词：{txt!r}"
    assert "≺" in txt, f"\\prec 没有渲染成 ≺：{txt!r}"


def test_spacing_and_font_commands(tmp_path):
    r"""`\quad`/`\ ` 是纯间距命令，`\mathrm{}` 只改字形。

    两类都不处理会直接漏进公式：实测 `\quad` 渲染成两个真空格，
    `\mathrm{round}` 渲染成字面的 "mathrmround"。
    """
    import json as _json, subprocess as _sp, zipfile as _zip
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        _json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n### 5.1 某方法 [P1]\n#### （1）某小点 [P1-1]\n"
        "本步骤解决取整问题。输入为分配量，采集周期1分钟。档位数由下式确定：\n\n"
        "[FORMULA: n^{*} = \\mathrm{round} ( x_s / \\delta ) , \\quad "
        "\\sum_{j=1}^{M} n_j = n^{*}]\n\n"
        "其中 j 为设备序号，M 为设备台数。集合按下式给出：\n\n"
        "[FORMULA: S_{k} = \\{ i \\mid T_{d,i} \\ge \\alpha T_{k} , \\ "
        "\\tau_{i} \\le \\beta \\tau_{k} \\}]\n\n"
        "其中 i 为资源序号，k 为分层序号。区别于现有技术的就近取整，本方法在站点层面求解。\n",
        encoding="utf-8")
    out = tmp_path / "输出" / "out.docx"
    r = _sp.run(["node", str(GEN), str(tmp_path / "草稿" / "05_技术方案.md"), "--out", str(out)],
                capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    with _zip.ZipFile(out) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    m = _math_xml(xml)
    txt = _math_text(m)
    for leak in ("mathrm", "mid", "quad"):
        assert leak not in txt, f"`\\{leak}` 漏成了字面单词：{txt!r}"
    assert "round" in txt, f"\\mathrm{{round}} 的内容丢了：{txt!r}"
    assert "∣" in txt, f"\\mid 没渲染成 ∣：{txt!r}"
    spacey = [t for t in re.findall(r"<m:t[^>]*>(.*?)</m:t>", m, re.S) if t.strip() != t or t == " "]
    assert not spacey, f"间距命令变成了字面空格: {spacey!r}"


def test_consecutive_chars_merge_into_one_run(tmp_path):
    """连续字符必须并进同一个 MathRun。

    逐字符各占一个 run 时 Word 会在 run 之间加字距，`SOC` 排成 `S O C`、
    `min(` 排成 `m i n (`。XML 里没有任何空格字符，靠查 <m:t> 空白根本
    发现不了——实测是用户看渲染结果才指出的。
    """
    import json as _json, subprocess as _sp, zipfile as _zip
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        _json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n### 5.1 某方法 [P1]\n#### （1）某小点 [P1-1]\n"
        "本步骤解决荷电估计问题。输入为荷电状态，采集周期5秒。可调幅度由下式确定：\n\n"
        "[FORMULA: \\Delta P = \\min ( P_N - P_0 , \\frac{( SOC - SOC_{min} ) E_N}{\\Delta t} )]\n\n"
        "其中 SOC 为荷电状态。区别于现有技术只按变流器边界上报，本方法同时受电池边界约束。\n",
        encoding="utf-8")
    out = tmp_path / "输出" / "out.docx"
    r = _sp.run(["node", str(GEN), str(tmp_path / "草稿" / "05_技术方案.md"), "--out", str(out)],
                capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    with _zip.ZipFile(out) as z:
        m = _math_xml(z.read("word/document.xml").decode("utf-8"))
    runs = re.findall(r"<m:t[^>]*>(.*?)</m:t>", m, re.S)
    assert "SOC" in runs, f"SOC 被拆成了单字符 run：{runs!r}"
    assert "min" in runs, f"min 被拆成了单字符 run：{runs!r}"
    # 命令产出的单字符也要并进来，否则 `\Delta P` 是 Δ、P 两个相邻 run
    assert any(r.startswith("ΔP") for r in runs), f"Δ 与 P 没并进同一个 run：{runs!r}"
    # 余下的单字符 run 只应出现在上下标结构里（基与下标本就是不同元素，不产生字距）
    for one in [r for r in runs if len(r) == 1 and r.isalpha()]:
        assert re.search(r"<m:(sSub|sSup|sSubSup|nary|f)\b[^>]*>(?:(?!</m:(?:sSub|sSup|sSubSup|nary|f)>).)*?"
                         r"<m:t[^>]*>" + re.escape(one) + r"</m:t>", m, re.S), \
            f"单字符 run「{one}」不在上下标/分式结构里，会被撑出字距：{runs!r}"


def test_missing_delimiters_do_not_leak(tmp_path):
    r"""`\lceil`/`\rceil` 未登记会漏成 "lceil"；`\left`/`\right` 是尺寸修饰应丢弃。"""
    import json as _json, subprocess as _sp, zipfile as _zip
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        _json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n### 5.1 某方法 [P1]\n#### （1）某小点 [P1-1]\n"
        "本步骤解决取整问题。输入为设定值，采集周期1分钟。指令值由下式确定：\n\n"
        "[FORMULA: \\theta_{cmd} = \\lceil \\theta_{set} / \\delta \\rceil \\cdot \\delta]\n\n"
        "其中 δ 为分辨率。目标函数为：\n\n"
        "[FORMULA: \\min_{u} \\left| \\sum_{j=1}^{M} u_j - x \\right|]\n\n"
        "其中 j 为设备序号，M 为台数，u 为档位。区别于现有技术的就近取整，本方法统一求解。\n",
        encoding="utf-8")
    out = tmp_path / "输出" / "out.docx"
    r = _sp.run(["node", str(GEN), str(tmp_path / "草稿" / "05_技术方案.md"), "--out", str(out)],
                capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    with _zip.ZipFile(out) as z:
        txt = _math_text(_math_xml(z.read("word/document.xml").decode("utf-8")))
    for leak in ("lceil", "rceil", "left", "right"):
        assert leak not in txt, f"`\\{leak}` 漏成了字面单词：{txt!r}"
    assert "⌈" in txt and "⌉" in txt, f"取整括号没渲染出来：{txt!r}"


def test_inline_math_in_prose_and_table(tmp_path):
    """正文与表格里的变量要能排成真数学对象，而不是平的纯文本 `P0` `SOCmin`。"""
    import json as _json, subprocess as _sp, zipfile as _zip
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        _json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n### 5.1 某方法 [P1]\n#### （1）某小点 [P1-1]\n"
        "**输入**：当前功率 $P_0$（kW）、额定容量 $E_N$（kWh）。各符号如下表所示。\n\n"
        "[TABLE: 符号表]\n\n"
        "| 符号 | 含义 |\n|---|---|\n| $T_{d,i}$ | 可持续时长 |\n",
        encoding="utf-8")
    out = tmp_path / "输出" / "out.docx"
    r = _sp.run(["node", str(GEN), str(tmp_path / "草稿" / "05_技术方案.md"), "--out", str(out)],
                capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    with _zip.ZipFile(out) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    assert len(re.findall(r"<m:oMath\b", xml)) >= 3, "行内公式没生成 OMML 对象"
    body = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml, re.S))
    assert "$" not in body, f"美元符原样漏进了正文：{body!r}"
    assert "<m:sSub>" in xml, "行内变量的下标没排出来"


def test_accents_and_script_fonts(tmp_path):
    r"""`\hat{G}` `\bar{e}` `\mathcal{L}` 不登记会漏成 "hatG" "bare" "mathcalL"。

    实测：外部评审看成稿时判断"公式为 OMML 转文本状态"，依据正是
    正文里出现的 mathcal、mathbb、hat 这些字面单词。
    """
    import json as _json, subprocess as _sp, zipfile as _zip
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        _json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n### 5.1 某方法 [P1]\n#### （1）某小点 [P1-1]\n"
        "本步骤解决联合建模问题。输入为历史样本，采集周期15分钟。损失函数为：\n\n"
        "[FORMULA: \\mathcal{L} = \\sum_{t} ( G_t - \\hat{G}_t )^{2} + \\bar{e}]\n\n"
        "其中 t 遍历训练样本。区别于现有技术分别建模的做法，本方法共用编码器。\n",
        encoding="utf-8")
    out = tmp_path / "输出" / "out.docx"
    r = _sp.run(["node", str(GEN), str(tmp_path / "草稿" / "05_技术方案.md"), "--out", str(out)],
                capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    with _zip.ZipFile(out) as z:
        txt = _math_text(_math_xml(z.read("word/document.xml").decode("utf-8")))
    for leak in ("mathcal", "hat", "bar"):
        assert leak not in txt, f"`\\{leak}` 漏成了字面单词：{txt!r}"
    assert "\u0302" in txt, f"\\hat 没生成组合符：{txt!r}"
    assert "\u0304" in txt, f"\\bar 没生成组合符：{txt!r}"


def test_logic_symbols_do_not_leak():
    r"""判据式常写「任一成立即触发」，`\vee` 未登记会漏成字面 "vee"。"""
    import sys as _s, pathlib as _p
    _s.path.insert(0, str(_p.Path(__file__).resolve().parents[1] / "scripts"))
    import subprocess as _sp, json as _j
    out = _sp.run(["node", "-e",
        'const {parseFormula}=require("./lib/scripts/formula.js");'
        'console.log(parseFormula("a \\\\vee b \\\\wedge c").text);'],
        capture_output=True, text=True, cwd=str(ROOT))
    txt = out.stdout.strip()
    assert "vee" not in txt and "wedge" not in txt, f"逻辑符漏成字面单词：{txt}"
    assert "∨" in txt and "∧" in txt, f"逻辑符没渲染：{txt}"
