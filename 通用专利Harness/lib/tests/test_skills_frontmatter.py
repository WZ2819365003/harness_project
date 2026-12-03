import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
SKILLS = ROOT / "skills"

EXPECTED = {
    "专利总纲", "交底理解", "大纲生成", "前置审查",
    "逐块撰写", "拼装出件", "终极审查", "AI生图",
}


def _frontmatter(p):
    text = p.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, f"{p} 缺 frontmatter"
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm, text


def test_all_eight_skills_exist():
    got = {d.name for d in SKILLS.iterdir() if d.is_dir()}
    assert got == EXPECTED, f"skill 目录不符：多 {got - EXPECTED}，少 {EXPECTED - got}"


def test_each_skill_has_valid_frontmatter():
    for d in sorted(SKILLS.iterdir()):
        if not d.is_dir():
            continue
        p = d / "SKILL.md"
        assert p.exists(), f"{d.name} 缺 SKILL.md"
        fm, _ = _frontmatter(p)
        assert fm.get("name") == d.name, f"{d.name} 的 name 与目录名不一致：{fm.get('name')}"
        desc = fm.get("description", "")
        assert len(desc) >= 40, f"{d.name} 的 description 太短（{len(desc)} 字），说不清触发条件"


def test_master_skill_routes_all_six_stages():
    _fm, text = _frontmatter(SKILLS / "专利总纲" / "SKILL.md")
    for stage in ("交底理解", "大纲生成", "前置审查", "逐块撰写", "拼装出件", "终极审查"):
        assert stage in text, f"总纲没路由到 {stage}"
    assert "红线" in text


def test_writing_skill_ships_three_subagent_prompts():
    refs = SKILLS / "逐块撰写" / "references"
    for name in ("写作子代理.md", "要素审子代理.md", "写法审子代理.md"):
        assert (refs / name).exists(), f"逐块撰写缺 references/{name}"


def test_pre_review_skill_documents_risk_levels():
    _fm, text = _frontmatter(SKILLS / "前置审查" / "SKILL.md")
    for level in ("高", "中", "低"):
        assert f"**{level}**" in text or f"风险等级：{level}" in text or f"{level} =" in text
    assert "阻断" in text


def test_readme_exists_and_covers_pipeline():
    p = ROOT / "README.md"
    assert p.exists()
    text = p.read_text(encoding="utf-8")
    for kw in ("支柱", "前置审查", "六阶段", "闸门", "两阶段不可倒"):
        assert kw in text, f"README 没讲到 {kw}"
