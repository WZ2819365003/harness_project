"""W10-A · 投稿范例写作画像 + S5 文风闸（计划 `2026-09-27-W10-文献知识库与写作画像.md` §W10-A）。

- 纯文本度量：词数不计引用号、断句不拆 et al. / Fig.、引用号展开、限定语、拼写体系、贡献条目主张 / 免责、路线图句、文献年份；
- TeX 读入：sections（`\\cite` + refs.bib，只算被引的）与 flat（`{[}n{]}` + References 块）；
- PDF 读入：matplotlib 现画一张双栏合成稿（等宽字体，行宽精确），走 `build_exemplar_profile.py` 全程；
  画像只存数、`sources` 只是 sha256，合成稿里的句子与文件名都不许出现在画像 / 人读版里；
- `check_style.py` 七条规则各一正一反；阈值来自画像 vs 缺省（消息里写实测值、阈值、出处）；submission 也只 warn；
  没有正文 → 2；坏画像 → 2；flat.tex 比 sections 新才用 flat；闸不写盘。
"""
from __future__ import annotations

import datetime
import json
import os
import time
from pathlib import Path

import pytest

from d2_helpers import run_script

CHECK = "check_style"
BUILD = "build_exemplar_profile"


# ——————————————————————————— 1. 纯文本度量 ———————————————————————————

def T():
    from style_kit import text

    return text


def test_word_count_ignores_citation_brackets():
    t = T()
    assert t.word_count("Filters were used [1], [2]–[4] and [5-7] here.") == 5
    assert t.word_count("A value of 0.312 points.") == 5          # 小数是一个词


def test_sentences_do_not_split_on_abbreviations():
    t = T()
    s = t.split_sentences("Smith et al. showed it in Fig. 2 of their work. The next one starts here.")
    assert len(s) == 2 and s[0].endswith("work.")


def test_cited_numbers_expand_ranges():
    t = T()
    assert t.cited_numbers("in [1-3] and [4]–[6], also [15], [16] and [19,20]") == {1, 2, 3, 4, 5, 6, 15, 16, 19, 20}
    assert t.cited_numbers("[0, 1] is an interval; see [40]", max_ref=30) == {1}


def test_hedge_matcher_is_word_bounded_and_configurable():
    t = T()
    h = t.HedgeMatcher()
    assert "is not" in h.hits("The gain is not attributed to any single change.")
    assert "not attributed" in h.hits("The gain is not attributed to any single change.")
    assert h.hits("This island notices things.") == []
    custom = t.HedgeMatcher(["only once"])
    assert custom.hits("It was tried only once.") == ["only once"]
    with pytest.raises(ValueError):
        t.HedgeMatcher([" "])


def test_spelling_systems():
    t = T()
    us = t.spelling_count(["We optimize the modeling of behavior near the center and analyze it."])
    assert (us.us, us.uk, us.system) == (5, 0, "US")
    uk = t.spelling_count(["We optimise the modelling of behaviour near the centre and analyse it."])
    assert (uk.us, uk.uk, uk.system) == (0, 5, "UK")
    mixed = t.spelling_count(["We optimize it and summarise it."])
    assert mixed.system == "mixed" and mixed.uk_words["summarise"] == 1
    # 同形词不算：analysis / characteristic / noise / otherwise / laboratory
    none = t.spelling_count(["The analysis of characteristic noise, otherwise done in the laboratory."])
    assert none.system == "none"


@pytest.mark.parametrize("text,disclaimer", [
    ("We propose a method, addressing a gap overlooked by past research.", False),
    ("We optimize parameter setting to identify valid signals not corrupted by noise with high precision.", False),
    ("A reference used by the team; the package itself is not available for inspection.", True),
    ("Two readings; each is restricted to the month, and neither is attributed causally (Section~IV).", True),
    ("The level factors act before a blend that attenuates their differences (Section~III).", False),
])
def test_contribution_claim_vs_disclaimer(text, disclaimer):
    t = T()
    got, hits = t.is_disclaimer(text, t.HedgeMatcher())
    assert got is disclaimer, (text, hits)


def test_roadmap_sentence():
    t = T()
    assert t.has_roadmap("The rest of the paper is organised as follows.")
    assert t.has_roadmap("The remainder of this paper is structured as follows: Section II ...")
    assert not t.has_roadmap("The paper follows the organized approach of [3].")


def test_reference_year_ignores_doi_and_url():
    from style_kit.measure import reference_year

    assert reference_year("A. B., “T,” IEEE Trans. X, vol. 1, 2019, doi: 10.1109/TX.2021.3059999.") == 2019
    assert reference_year("C. D., “T,” Energy, 2016. [Online]. Available: https://x.org/2024/a") == 2016
    assert reference_year("No year here.") is None


# ——————————————————————————— 2. TeX 读入 ———————————————————————————

FLAT = r"""\documentclass{article}
\begin{document}
\title{X}
\maketitle
\label{P_abs_p1}\label{harness-abstract}\textbf{\textit{Abstract}}---We study a small problem and report a gain of +0.3~points on one month.

\par\label{harness-indexterms}\textbf{\textit{Index Terms}}---%
load forecasting
\par
\section{I.~Introduction}
\label{P_intro_p1}Load forecasts matter~{[}1{]}, {[}2{]}; however, older tools miss holidays.

Its contributions are the following.
\begin{itemize}
\item A reference aligned on the festival.
\item An account of two readings; neither is attributed causally.
\end{itemize}
The rest of the paper is organized as follows.
\section{II.~Method}
\begin{equation}
y = x \qquad (1)\end{equation}
\begin{figure}[!t]
\caption{Fig.~1.~A figure.}
\end{figure}
\begin{table}[!t]
\caption{TABLE~I.~A table.}
\end{table}
We model the error, which is not recorded for every city.
\section*{References}\label{harness-references}

{[}1{]}~A.~Author, ``One,'' \emph{IEEE Transactions on Smart Grid}, vol.~1, 2024.

{[}2{]}~B.~Author, ``Two,'' \emph{Energy}, vol.~2, 2010.

\end{document}
"""


def test_flat_reader_structure(tmp_path):
    from style_kit.document import read_flat_tex
    from style_kit.measure import measure_document

    p = tmp_path / "flat.tex"
    p.write_text(FLAT, encoding="utf-8")
    doc = read_flat_tex(p, rel="build/docx/flat.tex", year=2026)
    assert [s.role for s in doc.sections] == ["introduction", "body"]
    assert (doc.figures, doc.tables, doc.equations, len(doc.references)) == (1, 1, 1, 2)
    assert doc.abstract.startswith("We study") and doc.abstract_line == 5
    m = measure_document(doc).numbers
    assert m["abstract_words"] == 15
    assert m["contribution_bullets"] == 2 and m["contribution_disclaimers"] == 1
    assert m["roadmap_sentence"] == 1
    assert m["references_recent_share"] == 0.5 and m["references_ieee_trans_share"] == 0.5
    assert m["hedge_sentences"] == 2          # "neither …" 与 "is not recorded"


# ——————————————————————————— 3. 合成投稿 PDF ———————————————————————————

W_PT, H_PT = 612.0, 792.0
COL_X = (47.0, 313.0)
CHAR_W = 0.6020            # DejaVu Sans Mono 的字宽 / 字号
COL_CHARS = 40


def _justify(words, width):
    lines, cur = [], []
    for w in words:
        if cur and len(" ".join(cur + [w])) > width:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    out = []
    for i, ws in enumerate(lines):
        if i == len(lines) - 1 or len(ws) == 1:
            out.append(" ".join(ws))
            continue
        base, rem = divmod(width - len("".join(ws)), len(ws) - 1)
        out.append("".join(w + " " * (base + (1 if k < rem else 0)) for k, w in enumerate(ws[:-1])) + ws[-1])
    return out


class _Page:
    def __init__(self):
        self.items = []                     # (x, 基线距页顶, 字号, 文字)
        self.y = {0: 100.0, 1: 70.0}

    def put(self, col, text, size=10.0, dx=0.0):
        self.items.append((COL_X[col] + dx, self.y[col], size, text))
        self.y[col] += size * 1.2

    def para(self, col, text, *, size=10.0, indent=True):
        width = int(COL_CHARS * 10.0 / size)
        first = _justify(text.split(), width - (2 if indent else 0))
        rest = " ".join(first[1:]).split()
        self.put(col, first[0], size, dx=2 * CHAR_W * size if indent else 0.0)
        for line in _justify(rest, width) if rest else []:
            self.put(col, line, size)

    def item(self, col, glyph, text, *, size=10.0, hang=2):
        """悬挂缩进的条目：符号在栏左，正文与续行都对齐到 hang 个字宽处（Word 的样子）。"""
        width = int(COL_CHARS * 10.0 / size) - hang
        lines = _justify(text.split(), width)
        self.items.append((COL_X[col], self.y[col], size, glyph))
        for line in lines:
            self.put(col, line, size, dx=hang * CHAR_W * size)

    def heading(self, col, text):
        self.y[col] += 4
        self.put(col, text, 10.0, dx=(COL_CHARS - len(text)) * CHAR_W * 10.0 / 2)
        self.y[col] += 2

    def equation(self, col, text, number):
        edge = COL_CHARS * CHAR_W * 10.0
        self.items.append((COL_X[col] + 60, self.y[col], 10.0, text))
        self.items.append((COL_X[col] + edge - len(number) * CHAR_W * 10.0, self.y[col], 10.0, number))
        self.y[col] += 14


SECRET = "zebra lattice"


def make_pdf(path: Path, *, abstract_words: int, ref_years: list[int], year: int = 2025,
             uk: bool = False, disclaimer: bool = True) -> Path:
    """一页双栏合成稿。摘要恰好 `abstract_words` 词；引言两条贡献（第二条可带免责尾）、路线图；
    方法节一条编号公式、一张图题、一张表题；参考文献按 `ref_years`（奇数号是 IEEE Trans.）。"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    pg = _Page()
    pg.items.append((120.0, 60.0, 20.0, "Synthetic Zebra Lattice Title"))
    filler = ("alpha beta gamma delta epsilon zeta eta theta iota kappa " * 40).split()
    abstract = ["We", "propose", "a", SECRET.split()[0], SECRET.split()[1], "method."] + filler
    pg.para(0, "Abstract—" + " ".join(abstract[:abstract_words]) + ".", size=9, indent=False)
    pg.put(0, "Index Terms—Synthetic, profile.", 9)
    pg.heading(0, "I. INTRODUCTION")
    pg.para(0, "Power systems need accurate tools and this sentence introduces the problem for readers.")
    pg.para(0, "Earlier studies used filters [1], [2] and separation [3]–[5]; however, they fail when noise is strong.")
    pg.para(0, "Other work covers related grids [6], [7], [8] and [9] in several settings.")
    pg.para(0, "The main contributions of this paper are as follows:")
    pg.item(0, "•", "We propose a lattice model that captures the structure of the data.")
    tail = "and it is not an independent test." if disclaimer else "and it improves the accuracy."
    pg.item(0, "•", f"We validate the model on three cases {tail}")
    pg.para(0, "The rest of the paper is organized as follows. Section II gives the method.")
    pg.heading(1, "II. METHOD")
    verb = "optimise the lattice by modelling" if uk else "optimize the lattice by modeling"
    pg.para(1, f"We {verb} the error, and the solver runs in closed form here.")
    pg.equation(1, "y = a x + b", "(1)")
    pg.put(1, "Fig. 1. A synthetic caption.", 8)
    pg.put(1, "TABLE I", 8)
    pg.heading(1, "III. CONCLUSION")
    pg.para(1, "The lattice method works and we plan to extend it to other grids later.")
    pg.heading(1, "REFERENCES")
    for i, yr in enumerate(ref_years, 1):
        venue = "IEEE Trans. Ind. Informat." if i % 2 else "Appl. Energy"
        lines = _justify(f"A. Author, “Title {i},” {venue}, vol. {i}, pp. 1-9, {yr}.".split(), 44)
        pg.items.append((COL_X[1], pg.y[1], 8.0, f"[{i}]"))
        for line in lines:
            pg.put(1, line, 8.0, dx=4 * CHAR_W * 8.0)

    matplotlib.rcParams["pdf.fonttype"] = 42
    meta = {"CreationDate": datetime.datetime(year, 5, 1, tzinfo=datetime.timezone.utc)}
    with PdfPages(path, metadata=meta) as pdf:
        fig = plt.figure(figsize=(W_PT / 72, H_PT / 72))
        for x, y, size, text in pg.items:
            fig.text(x / W_PT, 1 - y / H_PT, text, fontsize=size, family="DejaVu Sans Mono",
                     va="baseline", ha="left")
        pdf.savefig(fig)
        plt.close(fig)
    return path


def test_pdf_reader_on_synthetic_paper(tmp_path):
    from style_kit.measure import measure_document
    from style_kit.pdf_document import read_pdf, sha256_file

    pdf = make_pdf(tmp_path / "a.pdf", abstract_words=40, ref_years=[2024, 2022, 2021, 2019, 2012, 2023, 2010, 2020, 2025])
    doc = read_pdf(pdf)
    assert doc.year == 2025 and doc.source == f"sha256:{sha256_file(pdf)[:12]}"
    m = measure_document(doc).numbers
    assert m["abstract_words"] == 40
    assert m["contribution_bullets"] == 2 and m["contribution_disclaimers"] == 1
    assert m["roadmap_sentence"] == 1
    assert (m["figures"], m["tables"], m["equations"], m["references"]) == (1, 1, 1, 9)
    # 近五年（2025 − y ≤ 5）：2024 2022 2021 2023 2020 2025 → 6/9
    assert m["references_recent_share"] == round(6 / 9, 4)
    assert m["references_ieee_trans_share"] == round(5 / 9, 4)
    assert m["related_work_paragraphs"] == 2
    assert m["related_work_uncompared_cites_max"] == 4          # [6]–[9] 那段没有比较词
    assert m["spelling"]["system"] == "US"


# ——————————————————————————— 4. build_exemplar_profile ———————————————————————————

def _build(tmp_path, pdfs, extra=()):
    prof = tmp_path / "out" / "exemplar_profile.json"
    md = tmp_path / "out" / "画像.md"
    argv = []
    for p in pdfs:
        argv += ["--pdf", str(p)]
    argv += ["--journal", "TII", "--article-type", "regular_paper",
             "--profile-out", str(prof), "--doc-out", str(md), *extra]
    code, res = run_script(BUILD, argv)
    return code, res, prof, md


def test_build_profile_numbers_only(tmp_path):
    from style_kit.pdf_document import sha256_file

    a = make_pdf(tmp_path / "Secret Paper Title One.pdf", abstract_words=40, ref_years=[2024] * 6 + [2005] * 4)
    b = make_pdf(tmp_path / "Secret Paper Title Two.pdf", abstract_words=60, ref_years=[2023] * 3 + [2001] * 9, uk=True)
    code, res, prof_p, md_p = _build(tmp_path, [a, b], ["--label", "A", "--label", "B"])
    assert code == 0, res
    prof = json.loads(prof_p.read_text("utf-8"))
    assert prof["sources"] == [sha256_file(a), sha256_file(b)]
    assert prof["journal"] == "TII" and prof["article_type"] == "regular_paper" and prof["n_papers"] == 2
    assert prof["built_on"] == datetime.date.today().isoformat()
    assert [p["abstract_words"] for p in prof["papers"]] == [40, 60]
    assert [p["label"] for p in prof["papers"]] == ["A", "B"]
    agg = prof["aggregate"]
    assert agg["abstract_words"] == {"median": 50.0, "min": 40, "max": 60, "n": 2}
    assert agg["references"]["min"] == 10 and agg["references"]["max"] == 12
    th = prof["thresholds"]
    assert th["abstract_words_max"] == 66                      # ceil(60 × 1.1)
    assert th["refs_min"] == 10
    assert th["refs_recent_share_min"] == round(0.25 * 0.75, 4)   # 3/12 最小
    assert th["recent_window_years"] == 5
    assert th["related_work_listy_min_cites"] == 5             # 范例无比较词段最多 4 篇 + 1
    assert set(prof["threshold_basis"]) >= {"abstract_words_max", "refs_min", "hedge_per_1000_words_max"}
    assert prof["method"]["hedge_patterns"]
    # 只存数：合成稿里的句子、文件名一个字都不许出现
    for text in (prof_p.read_text("utf-8"), md_p.read_text("utf-8")):
        low = text.lower()
        assert SECRET not in low and "secret paper" not in low and "power systems need" not in low
        assert "title 1" not in low
    md = md_p.read_text("utf-8")
    assert sha256_file(a)[:12] in md and "| 摘要词数 |" in md


def test_build_profile_hedge_patterns_file(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", abstract_words=30, ref_years=[2024, 2020])
    pats = tmp_path / "hedges.json"
    pats.write_text(json.dumps(["closed form"]), encoding="utf-8")
    code, res, prof_p, _ = _build(tmp_path, [a], ["--hedge-patterns", str(pats)])
    assert code == 0, res
    prof = json.loads(prof_p.read_text("utf-8"))
    assert prof["method"]["hedge_patterns"] == ["closed form"]
    assert prof["papers"][0]["hedge_sentences"] == 1


def test_build_profile_missing_pdf_is_execution_error(tmp_path):
    code, res, prof_p, _ = _build(tmp_path, [tmp_path / "nope.pdf"])
    assert code == 2 and res["execution_status"] == "error"
    assert not prof_p.exists()


# ——————————————————————————— 5. check_style ———————————————————————————

SENT = "The proposed method reduces forecast error on the regional benchmark."   # 10 词


def _abstract(n_words: int) -> str:
    reps, rest = divmod(n_words, 10)
    words = (SENT + " ") * reps
    if rest:
        words += " ".join(["Results"] + ["hold"] * (rest - 1)) + "."
    return words.strip()


def write_project(root: Path, *, abstract_words=150, spelling="US", disclaimer=False, n_refs=32,
                  recent=24, hedges=0, listy=False, journal="TII") -> Path:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "paper" / "sections").mkdir(parents=True, exist_ok=True)
    (root / "config" / "paper.json").write_text(json.dumps({
        "journal": journal, "article_type": "regular_paper", "stage": "initial",
        "sections": ["abstract", "introduction", "related_work", "method", "conclusion"],
    }), encoding="utf-8")
    S = root / "paper" / "sections"
    S.joinpath("abstract.tex").write_text("% @P abs.p1\n" + _abstract(abstract_words) + "\n", encoding="utf-8")
    keys = [f"r{i}" for i in range(1, n_refs + 1)]
    last = ("and the package itself is not available for inspection." if disclaimer
            else "and it lowers the error on every city.")
    S.joinpath("introduction.tex").write_text(
        "\\section{Introduction}\n% @P intro.p1\n"
        "City load forecasts feed grid planning~\\cite{r1,r2}; however, holiday shifts break calendar "
        "references.\n\n"
        "% @P intro.p2\nIts contributions are the following.\n"
        "\\begin{itemize}\n\\item A festival-aligned reference that tracks the holiday trough.\n"
        f"\\item A validated shift of the forecasts, {last}\n\\end{{itemize}}\n"
        "The rest of the paper is organized as follows.\n", encoding="utf-8")
    cmp_word = "" if listy else " Unlike these, our target follows the festival."
    S.joinpath("related_work.tex").write_text(
        "\\section{Related Work}\n% @P rw.p1\n"
        f"Holiday effects were modeled in~\\cite{{r3,r4,r5,r6,r7}}.{cmp_word}\n\n"
        "% @P rw.p2\n"
        f"Tree ensembles are compared with deep models in~\\cite{{{','.join(keys[7:])}}}; however, "
        "few target festival calendars.\n", encoding="utf-8")
    body = " ".join(["The model uses gradient boosting with a log target and daily features."] * 60)
    if spelling == "UK":
        body += " We optimise the blend and analyse the behaviour near the centre."
    elif spelling == "mixed":
        body += " We optimize the blend and analyse the behavior near the center."
    else:
        body += " We optimize the blend and analyze the behavior near the center."
    body += " " + " ".join(["This parameter is not recorded in the log."] * hedges)
    S.joinpath("method.tex").write_text(
        "\\section{Method}\n\\label{sec:method}\n% @P m.p1\n" + body + "\n"
        "\\begin{equation}\ny = x\n\\end{equation}\n", encoding="utf-8")
    S.joinpath("conclusion.tex").write_text(
        "\\section{Conclusion}\n% @P c.p1\nThe aligned reference and the shift improve city forecasts.\n",
        encoding="utf-8")
    bib = []
    for i, k in enumerate(keys, 1):
        yr = 2024 if i <= recent else 2005
        bib.append(f"@article{{{k},\n  author = {{A. Author}},\n  title = {{Title {i}}},\n"
                   f"  journal = {{IEEE Transactions on Industrial Informatics}},\n  year = {{{yr}}},\n}}\n")
    (root / "paper" / "refs.bib").write_text("\n".join(bib), encoding="utf-8")
    return root


@pytest.fixture
def proj(tmp_path, monkeypatch):
    """造一个项目并钉 SCI_PROJECT；画像目录指到空的 tmp（不读真 assets）；参照年钉 2026。"""
    from core import paths
    from d2_helpers import load_script

    journals = tmp_path / "journals"
    journals.mkdir()
    monkeypatch.setattr(paths, "journals_dir", lambda: journals)
    monkeypatch.setattr(load_script(CHECK), "_today_year", lambda: 2026)

    def make(**kw):
        root = write_project(tmp_path / "proj", **kw)
        monkeypatch.setenv("SCI_PROJECT", str(root))
        return root

    make.journals = journals
    return make


def check(*extra, target="review"):
    return run_script(CHECK, ["--target", target, *extra])


def by_rule(res, rule):
    return [f for f in res["findings"] if f["rule"] == rule]


def test_clean_draft_passes_with_defaults(proj):
    proj()
    code, res = check()
    assert code == 0, res["findings"]
    assert res["findings"] == []


def test_abstract_too_long(proj):
    proj(abstract_words=300)
    code, res = check()
    [f] = by_rule(res, "abstract_too_long")
    assert code == 1 and f["severity"] == "warn"
    assert f["file"] == "paper/sections/abstract.tex" and f["line"] == 1
    assert "300" in f["message"] and "250" in f["message"] and "harness 缺省" in f["message"]
    assert f["extra"]["measured"] == 300 and f["extra"]["threshold"] == 250
    proj(abstract_words=240)
    assert by_rule(check()[1], "abstract_too_long") == []


def test_hedge_density_high(proj):
    proj(hedges=8)
    code, res = check()
    [f] = by_rule(res, "hedge_density_high")
    assert code == 1 and "not recorded" in f["message"] and "3.0" in f["message"]
    assert f["extra"]["measured"] > 3.0 and f["extra"]["top_patterns"][0][0] in ("is not", "not recorded")
    proj(hedges=1)
    assert by_rule(check()[1], "hedge_density_high") == []


@pytest.mark.parametrize("spelling,fires", [("UK", True), ("mixed", True), ("US", False)])
def test_spelling_mixed(proj, spelling, fires):
    proj(spelling=spelling)
    fs = by_rule(check()[1], "spelling_mixed")
    assert bool(fs) is fires
    if fires:
        assert "analyse" in fs[0]["message"] and "US" in fs[0]["message"]


def test_contribution_not_claim(proj):
    root = proj(disclaimer=True)
    code, res = check()
    [f] = by_rule(res, "contribution_not_claim")
    assert f["file"] == "paper/sections/introduction.tex"
    lines = (root / "paper/sections/introduction.tex").read_text("utf-8").splitlines()
    assert "\\item A validated shift" in lines[f["line"] - 1]
    assert "not available" in f["message"]
    proj(disclaimer=False)
    assert by_rule(check()[1], "contribution_not_claim") == []


def test_refs_too_few(proj):
    proj(n_refs=20, recent=15)
    [f] = by_rule(check()[1], "refs_too_few")
    assert "20" in f["message"] and "30" in f["message"] and f["file"] == "paper/refs.bib"
    proj(n_refs=30, recent=20)
    assert by_rule(check()[1], "refs_too_few") == []


def test_refs_recent_share_low(proj):
    proj(n_refs=32, recent=6)
    [f] = by_rule(check()[1], "refs_recent_share_low")
    assert f["extra"]["measured"] == round(6 / 32, 4) and f["extra"]["threshold"] == 0.3
    assert "2026" in f["message"]
    proj(n_refs=32, recent=10)
    assert by_rule(check()[1], "refs_recent_share_low") == []


def test_related_work_listy(proj):
    root = proj(listy=True)
    [f] = by_rule(check()[1], "related_work_listy")
    assert f["file"] == "paper/sections/related_work.tex" and f["extra"]["cites"] == 5
    assert (root / "paper/sections/related_work.tex").read_text("utf-8").splitlines()[f["line"] - 1].startswith(
        "Holiday effects")
    proj(listy=False)
    assert by_rule(check()[1], "related_work_listy") == []


def _profile(path: Path, **th) -> Path:
    doc = {"kind": "exemplar_profile", "journal": "TII", "article_type": "regular_paper",
           "sources": ["0" * 64], "method": {"hedge_patterns": ["is not", "not recorded"]},
           "thresholds": th, "threshold_basis": {k: f"测试画像 {k}" for k in th}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def test_thresholds_from_profile_vs_defaults(proj, tmp_path):
    proj(abstract_words=150)
    assert by_rule(check()[1], "abstract_too_long") == []          # 缺省 250
    prof = _profile(proj.journals / "TII" / "regular_paper" / "exemplar_profile.json",
                    abstract_words_max=120, refs_min=40)
    code, res = check()
    [f] = by_rule(res, "abstract_too_long")
    assert f["extra"]["threshold"] == 120 and "测试画像 abstract_words_max" in f["message"]
    assert "exemplar_profile.json" in f["extra"]["threshold_source"]
    [r] = by_rule(res, "refs_too_few")
    assert r["extra"]["threshold"] == 40
    # 画像没给的键回落缺省，并如实说
    assert by_rule(res, "hedge_density_high") == []
    # --profile 显式指定优先
    other = _profile(tmp_path / "p2.json", abstract_words_max=500)
    assert by_rule(check("--profile", str(other))[1], "abstract_too_long") == []
    assert prof.exists()


def test_profile_hedge_patterns_are_used(proj, tmp_path):
    proj(hedges=0)
    prof = _profile(tmp_path / "p.json", hedge_per_1000_words_max=0.5)
    doc = json.loads(prof.read_text("utf-8"))
    doc["method"]["hedge_patterns"] = ["gradient boosting"]
    prof.write_text(json.dumps(doc), encoding="utf-8")
    [f] = by_rule(check("--profile", str(prof))[1], "hedge_density_high")
    assert f["extra"]["top_patterns"][0][0] == "gradient boosting"


def test_submission_target_is_still_warn_only(proj):
    proj(abstract_words=300, n_refs=10, recent=1, disclaimer=True, spelling="UK", hedges=8, listy=True)
    code, res = check(target="submission")
    assert code == 1 and res["execution_status"] == "ok"
    assert {f["severity"] for f in res["findings"]} == {"warn"}
    assert {f["rule"] for f in res["findings"]} == {
        "abstract_too_long", "hedge_density_high", "spelling_mixed", "contribution_not_claim",
        "refs_too_few", "refs_recent_share_low", "related_work_listy"}


def test_no_draft_is_execution_error(proj, tmp_path, monkeypatch):
    root = tmp_path / "empty"
    (root / "config").mkdir(parents=True)
    monkeypatch.setenv("SCI_PROJECT", str(root))
    code, res = check()
    assert code == 2 and res["execution_status"] == "error"


def test_bad_profile_is_execution_error(proj, tmp_path):
    proj()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    code, res = check("--profile", str(bad))
    assert code == 2 and res["execution_status"] == "error"


def test_flat_used_only_when_fresher_than_sections(proj):
    root = proj(abstract_words=300)
    flat = root / "build" / "docx" / "flat.tex"
    flat.parent.mkdir(parents=True)
    flat.write_text(FLAT, encoding="utf-8")
    now = time.time()
    for p in (root / "paper").rglob("*"):
        os.utime(p, (now - 100, now - 100))
    os.utime(flat, (now, now))
    code, res = check()
    assert by_rule(res, "abstract_too_long") == []                 # flat 的摘要只有 15 词
    assert all(f["extra"]["source"].startswith("build/docx/flat.tex") for f in res["findings"])
    os.utime(root / "paper" / "sections" / "abstract.tex", (now + 50, now + 50))
    [f] = by_rule(check()[1], "abstract_too_long")
    assert f["extra"]["source"].startswith("paper/sections")
    assert "flat.tex" in f["extra"]["source"]                     # 说明为什么没用 flat


def test_check_style_writes_nothing(proj):
    root = proj(abstract_words=300)

    def snap():
        return {p: p.stat().st_mtime_ns for p in root.rglob("*")}

    before = snap()
    check()
    assert snap() == before
