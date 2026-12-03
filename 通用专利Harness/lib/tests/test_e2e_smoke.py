"""端到端冒烟：小样本走完六阶段全链路，证明管道通、闸门既能放行也能报红。

用真实 CLI（subprocess）跑，不是调函数——要验的就是"用户照 README 敲命令能不能跑通"。
项目必须建在 HARNESS_ROOT 下（`.current_project` 存的是相对路径），跑完删掉。
"""
import json
import re
import shutil
import random
import struct
import subprocess
import sys
import zlib
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "lib" / "scripts"
FIX = pathlib.Path(__file__).resolve().parent / "fixtures"
PROJ_REL = "projects/_e2e_smoke"


def _png(w=640, h=360, color=(200, 200, 200)):
    """造一张最小合法 PNG，供 [IMAGE_ASSET:] 直插。

    像素带伪随机噪声，色阶上万——装配对账的「疑似程序制图」判据按唯一色数
    判位图来源，纯色贴图会被当成 Pillow 画的线框图拦下。
    """
    rnd = random.Random(20260802)
    raw = b"".join(
        b"\x00" + bytes(
            (c + rnd.randrange(-24, 25)) & 0xFF
            for _ in range(w) for c in color
        )
        for _ in range(h)
    )

    def chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


def run(*args, expect=0):
    r = subprocess.run(
        [sys.executable if args[0].endswith(".py") else "node", str(SCRIPTS / args[0]), *args[1:]],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    out = r.stdout + r.stderr
    if expect is not None:
        assert r.returncode == expect, f"{args[0]} 退出码 {r.returncode}，期望 {expect}\n{out}"
    return r.returncode, out


@pytest.fixture
def project():
    proj = ROOT / PROJ_REL
    if proj.exists():
        shutil.rmtree(proj)
    for sub in ("inputs", "config", "草稿", "输出", "素材库"):
        (proj / sub).mkdir(parents=True)

    shutil.copy2(FIX / "小样本_config.json", proj / "config" / "项目配置.json")
    shutil.copy2(FIX / "小样本_大纲.md", proj / "草稿" / "00_大纲.md")
    for f in sorted((FIX / "小样本").glob("*.md")):
        shutil.copy2(f, proj / "草稿" / f.name)

    cur = ROOT / ".current_project"
    backup = cur.read_text(encoding="utf-8") if cur.exists() else None
    cur.write_text(PROJ_REL + "\n", encoding="utf-8")
    try:
        yield proj
    finally:
        if backup is None:
            cur.unlink(missing_ok=True)
        else:
            cur.write_text(backup, encoding="utf-8")
        shutil.rmtree(proj, ignore_errors=True)


def _write_retrieval_hits(proj, pid="P1", n=5):
    """模拟执行者用 WebSearch 逐支柱检索后落盘的结果。

    授权风险闸要求每支柱有可追溯的检索结果（≥5 条、含公开号等可定位标识）——
    此前 config/检索结果/ 空着也能过闸，是 codex 与 GPT 两轮审计都点到的漏洞。
    """
    d = proj / "config" / "检索结果"
    d.mkdir(parents=True, exist_ok=True)
    lines = [f"# {pid} 检索结果", ""]
    for i in range(n):
        lines.append(
            f"- CN11{i}234567A《循环水泵组节能控制方法》——按额定流量比例分配转速；"
            f"与本支柱的区别：未将阻力系数纳入可行域"
        )
    (d / f"{pid}.md").write_text("\n".join(lines), encoding="utf-8")


def _fill_grant_report(proj):
    """模拟执行者读完检索结果后填的授权前景分析表。"""
    _write_retrieval_hits(proj)
    p = proj / "config" / "授权前景分析.md"
    text = p.read_text(encoding="utf-8")
    text = text.replace(
        "- 最接近对比文件：<待填>",
        "- 最接近对比文件：CN1XXXXXXXXA《循环水泵组节能控制方法》——按额定流量比例分配转速",
    ).replace(
        "- 共同特征：<待填>",
        "- 共同特征：均对泵群做整体建模并下发转速指令",
    ).replace(
        "- 区别特征：<待填>",
        "- 区别特征：以运行数据在线拟合扬程—流量特性，并把支路阻力系数作为转速分配硬约束",
    ).replace(
        "- 风险等级：<待填>", "- 风险等级：中",
    ).replace(
        "- 规避建议：<待填>",
        "- 规避建议：在独权中限定阻力系数参与可行域限定的具体步骤，强化两环节的协同关系论述",
    )
    p.write_text(text, encoding="utf-8")


def _backfill_figures(proj):
    """模拟 AI生图阶段：出图 + 把 [IMAGE: 提示词] 回填为 [IMAGE_ASSET: 路径]。

    真实链路是三段式：大纲期 [FIGURE: 名] → 撰写第二阶段 [IMAGE: 类型。提示词 | 名]
    → 生图后 [IMAGE_ASSET: 路径 | 名]。这里模拟的是最后一段。
    """
    assets = proj / "素材库" / "AI生图"
    assets.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted((proj / "草稿").glob("0[1-7]_*.md")):
        text = f.read_text(encoding="utf-8")
        out = []
        for line in text.splitlines():
            m = re.match(r"^\[IMAGE\s*[:：]\s*([^\]]+)\]\s*$", line.strip())
            if m:
                n += 1
                name = f"fig{n:02d}.png"
                (assets / name).write_bytes(_png())
                cap = m.group(1).rsplit("|", 1)[-1].strip()
                out.append(f"[IMAGE_ASSET: 素材库/AI生图/{name} | {cap}]")
            else:
                out.append(line)
        f.write_text("\n".join(out) + "\n", encoding="utf-8")
    return n


def test_full_pipeline_smoke(project):
    proj = project

    # ── 阶段一：交底理解 ────────────────────────────────────────────────
    _, out = run("load_config.py")
    assert "校验通过" in out

    run("preprocess.py")
    run("retrieve_prior_art.py", "--init")
    assert (proj / "config" / "现有技术.md").exists()

    # 底稿是待填骨架 → check 必须报红（闸门会报红才算有用）
    rc, _ = run("retrieve_prior_art.py", "--check", expect=1)
    assert rc == 1

    # ── 阶段二：大纲 ───────────────────────────────────────────────────
    _, out = run("check_outline_coverage.py")
    assert "结构覆盖闸通过" in out
    _, out = run("check_pillar_alignment.py")
    assert "支柱贯通闸通过" in out

    # ── 阶段二·五：前置审查 ────────────────────────────────────────────
    run("build_search_queries.py", "--write")
    assert (proj / "config" / "检索式.md").exists()
    run("analyze_grant_prospect.py", "--init")

    # 未填完 → 授权风险闸阻断
    rc, _ = run("check_grant_risk.py", expect=1)
    assert rc == 1

    _fill_grant_report(proj)
    _, out = run("check_grant_risk.py")
    assert "授权风险闸通过" in out

    # ── 阶段三：逐块撰写 ───────────────────────────────────────────────
    _, out = run("build_writing_tasks.py", "--chapter", "5", "--write")
    tasks = sorted((proj / "config" / "写作任务").glob("*.md"))
    assert len(tasks) == 2, f"1 支柱 × 2 小点应拆出 2 块，实得 {len(tasks)}"
    book = tasks[0].read_text(encoding="utf-8")
    assert "关键区别" in book and "不落盘" in book

    drafts = [str(p) for p in sorted((proj / "草稿").glob("0[1-7]_*.md"))]

    # ── AI生图：dry-run 不花钱，再回填 ─────────────────────────────────
    _, out = run("gen_image.py", "--draft", str(proj / "草稿" / "05_技术方案.md"))
    assert "dry-run" in out
    n_fig = _backfill_figures(proj)
    assert n_fig == 3

    # 图表阶段写后闸
    _, out = run("check_draft_scope.py", *drafts, "--stage", "visual")
    assert "通过" in out

    # ── 阶段四：拼装出件 ───────────────────────────────────────────────
    _, out = run("generate_docx.js")
    docx = sorted((proj / "输出").glob("*.docx"))
    assert len(docx) == 1, out
    assert "图 3 张、表 4 张、行间公式 6 个" in out

    _, out = run("check_assembly.py")
    assert "装配对账通过" in out

    _, out = run("check_table_headers.py", str(docx[0]), "--min", "0.70")
    assert "达标" in out

    # ── 阶段五：终极审查 ───────────────────────────────────────────────
    _, out = run("verify_patent.py", "--final")
    assert "终审门禁通过" in out

    # 成品自检：图表编号全文连续、无标记残留
    from docx import Document

    d = Document(str(docx[0]))
    text = "\n".join(p.text for p in d.paragraphs)
    assert "图3 " in text and "表4 " in text
    assert "图5-1" not in text
    for leak in ("[TABLE", "[FIGURE", "[IMAGE", "[FORMULA", "\\frac", "\\sum"):
        assert leak not in text

    # 公式必须是 OMML 对象（python-docx 读不到它，正是我最初漏算范例体量的原因）
    import zipfile
    with zipfile.ZipFile(docx[0]) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    # 注：docx@8.5.0 生成的是段落内 <m:oMath>（居中独立成段），不带 <m:oMathPara>
    # 包裹。Word 里的显示与可编辑性一致，但 XML 结构与手工插入的块级公式略有差别。
    assert xml.count("<m:oMath") >= 6, "行间公式没进 docx"


def test_broken_sample_is_blocked_by_pillar_gate(project):
    """反例冒烟：删掉 6.1 的支柱锚 → 贯通闸必须报红（闸门不是摆设）。"""
    proj = project
    outline_p = proj / "草稿" / "00_大纲.md"
    outline_p.write_text(
        outline_p.read_text(encoding="utf-8").replace(
            "### 6.1 循环水泵群能效协同调节实施 [P1]",
            "### 6.1 循环水泵群能效协同调节实施",
        ),
        encoding="utf-8",
    )
    rc, out = run("check_pillar_alignment.py", expect=1)
    assert rc == 1
    assert "P1" in out and "第 6 章" in out


def test_high_risk_pillar_blocks_writing(project):
    """反例冒烟：支柱判为高风险且未处理 → 阻断进入撰写。"""
    proj = project
    run("analyze_grant_prospect.py", "--init")
    _fill_grant_report(proj)
    p = proj / "config" / "授权前景分析.md"
    p.write_text(
        p.read_text(encoding="utf-8").replace("- 风险等级：中", "- 风险等级：高"),
        encoding="utf-8",
    )
    rc, out = run("check_grant_risk.py", expect=1)
    assert rc == 1
    assert "高风险" in out

    # 补「已处理」后放行
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            "- 风险等级：高",
            "- 风险等级：高\n- 已处理：已将区别特征下位化为阻力系数参与可行域限定，并追加启停间隔约束",
        ),
        encoding="utf-8",
    )
    _, out = run("check_grant_risk.py")
    assert "授权风险闸通过" in out
