#!/usr/bin/env python3
"""
技术实质软验收（框架③）——只建议、不阻断（"不要卡得太死"）。

两件事：
  1. 领域要素覆盖：读 assets/领域知识/<域>.md（或 config/领域要素.md）里"必写机理/参数/
     标准/名词"锚点，核对草稿正文是否落地；未覆盖的列出来提示。
  2. 空心信号：统计营销词（赋能/底座/全景/闭环/鸿沟/中枢/抓手…）密度 vs 具体技术名词
     （协议/算法/架构/标准号/数值单位）密度，密度失衡的块给提示。

只对 config `素材域`=未注册（新课题）的项目跑；已注册熟域跳过。恒返回 0（软）。

用法：python3 lib/scripts/check_substance.py
"""
from __future__ import annotations
import re
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT

REPO = Path(__file__).resolve().parents[2]
CONFIG = DATA_ROOT / "config"
DRAFTS = DATA_ROOT / "草稿"

MARKETING = ["赋能", "底座", "全景", "闭环", "鸿沟", "中枢", "抓手", "载体", "基石", "护航", "画像"]
# 具体技术锚点信号：协议/算法/架构名、标准号、数值+单位
SUBSTANCE_RE = re.compile(
    r"(协议|算法|架构|数据结构|接口|坐标系|投影|帧同步|缓存|切片|索引|队列|"
    r"[A-Za-z]{2,}(?:/[A-Za-z]{2,})?|"                       # 英文技术词 WebSocket/MQTT/GIS/LOD
    r"GB[/\s]?T?\s?\d|[≤≥<>]=?\s*\d|\d+\s*(?:ms|秒|GB|MB|nm|Hz|fps|核|颗|英寸))"
)


def load_domain_file() -> Path | None:
    """仅新课题（素材域不在注册表已注册域内）且有领域要素档案时返回档案路径；否则 None。"""
    cfg = {}
    cf = CONFIG / "项目配置.json"
    if cf.exists():
        try:
            cfg = json.loads(cf.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    dom = str(cfg.get("素材域") or cfg.get("素材领域") or "").strip()
    if not dom:
        return None
    # 复用领域闸的注册判定：已注册熟域 → 不跑软验收
    try:
        from check_domain_scope import load_registered_domains, is_registered
        if is_registered(dom, load_registered_domains()):
            return None
    except Exception:
        pass
    # 新课题：优先项目内档案，其次全局领域知识库
    proj = CONFIG / "领域要素.md"
    if proj.exists():
        return proj
    f = REPO / "assets" / "领域知识" / f"{dom}.md"
    return f if f.exists() else None


def anchors_from_domain(f: Path) -> list[str]:
    """只抽"内容锚点"：必写机理表首列要素名 + 三/四节参数/标准锚点。
    跳过指导性小节（五雷区/六图要素）——那是写作指导不是待覆盖内容。"""
    out, sect = [], ""
    for line in f.read_text(encoding="utf-8").splitlines():
        raw = line.rstrip()
        s = raw.strip()
        hm = re.match(r"^##\s*([一二三四五六])", s)
        if hm:
            sect = hm.group(1)
            continue
        if sect in ("五", "六"):     # 指导性小节不作覆盖锚点
            continue
        if sect == "二" and s.startswith("|") and "---" not in s:
            cells = [c.strip() for c in s.strip("|").split("|")]
            if cells and cells[0] and cells[0] not in ("要素",) and "<" not in cells[0]:
                out.append(re.sub(r"[<>★]", "", cells[0]))
        elif sect in ("三", "四") and s.startswith("- ") and "<" not in s:
            tok = re.sub(r"^[-\s]+", "", s)
            # 取该锚点行里的关键 token（首个冒号前的词或整行短语）
            head = re.split(r"[：:；;，,。]", tok)[0].strip()
            if head and len(head) <= 24:
                out.append(head)
    seen, res = set(), []
    for a in out:
        if a and a not in seen:
            seen.add(a); res.append(a)
    return res


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def main() -> int:
    print("=" * 56)
    print("技术实质软验收（建议级·不阻断）")
    print("=" * 56)
    dom_file = load_domain_file()
    if dom_file is None:
        print("素材域为已注册熟域或无领域要素档案 → 跳过实质软验收。")
        return 0
    print(f"领域要素档案：{dom_file.relative_to(REPO) if REPO in dom_file.parents else dom_file}")

    corpus = ""
    if DRAFTS.exists():
        corpus = "\n".join(p.read_text(encoding="utf-8") for p in sorted(DRAFTS.glob("*.md")))
    ncorpus = norm(corpus)

    anchors = anchors_from_domain(dom_file)
    missing = [a for a in anchors if norm(a) and norm(a) not in ncorpus]
    if anchors:
        cov = (len(anchors) - len(missing)) / len(anchors) * 100
        print(f"\n① 领域要素覆盖：{len(anchors)-len(missing)}/{len(anchors)} = {cov:.0f}%")
        if missing:
            print("   建议补写（档案列了、正文未见）：")
            for m in missing[:20]:
                print(f"     · {m}")
    else:
        print("\n① 档案未抽到锚点（可能仍是模板占位），建议先据实填档案。")

    # ② 空心信号
    mk = sum(corpus.count(w) for w in MARKETING)
    sub = len(SUBSTANCE_RE.findall(corpus))
    print(f"\n② 空心信号：营销词 {mk} 处 / 技术锚点 {sub} 处", end="")
    if mk and sub and mk / max(sub, 1) > 0.15:
        print("  ⚠️ 营销词偏多，建议把'赋能/底座/全景'式句子改写成机理陈述。")
    else:
        print("  （比例正常）")
    print("\n（软验收结束，无阻断）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
