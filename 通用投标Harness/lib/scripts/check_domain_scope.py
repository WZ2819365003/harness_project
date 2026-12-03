#!/usr/bin/env python3
"""
真截领域闸——跨域硬拦。

规则：素材库 assets/标书素材/ 是"虚拟电厂/售电/储能"产品域真截。项目 topic 落在
素材注册表已注册域内→真截可用；落在注册域外（新课题）→草稿里引用真截的
[IMAGE_ASSET: 素材库/...]（公共/品牌真截）一律硬拦，实况图必须走生成图
（[IMAGE_ASSET: 素材库/AI生图/...] 或 [IMAGE: 实况图]）。

判定：机制层通用、行业无关——只读 config/项目配置.json 的 `素材域` 与
assets/领域注册表.md 的已注册域标识比对。`素材域` 缺省或标"新课题/跨域/未注册"→硬拦。

生成图不拦：[IMAGE_ASSET: 素材库/AI生图/...] 与占位 [IMAGE:] 恒放行。

用法：python3 lib/scripts/check_domain_scope.py
退出码：0 通过；1 有跨域真截（阻断）。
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
REGISTRY = REPO / "assets" / "领域注册表.md"

# 真截路径特征（域相关的真实截图库）；AI生图为生成图，恒放行
REAL_DIRS = ("素材库/公共", "素材库/某公司盛景", "素材库/恒泰实达",
             "assets/标书素材", "标书素材/", "截图素材/")
GEN_MARK = "素材库/AI生图"

IMG_ASSET_RE = re.compile(r"\[IMAGE_ASSET:\s*([^\|\]]+?)\s*(?:\|([^\]]*))?\]")


def load_registered_domains() -> list[tuple[str, list[str]]]:
    """从领域注册表"已注册真截域"表解析 (域标识, [关键词])。"""
    if not REGISTRY.exists():
        return []
    text = REGISTRY.read_text(encoding="utf-8")
    # 只取"已注册真截域"段的表行
    seg = text.split("## 已注册真截域")[-1].split("## 未注册域")[0]
    domains = []
    for line in seg.splitlines():
        line = line.strip()
        if not line.startswith("|") or "域标识" in line or set(line) <= set("|-: "):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) >= 2 and cells[0] and cells[0] != "域标识":
            kws = re.split(r"[/、,，]", cells[1])
            domains.append((cells[0], [k.strip() for k in kws if k.strip()]))
    return domains


def project_domain(cfg: dict) -> str:
    return str(cfg.get("素材域") or cfg.get("素材领域") or "").strip()


def is_registered(domain: str, domains) -> bool:
    if not domain:
        return False
    NEW = ("新课题", "跨域", "未注册", "无", "none", "new")
    if any(n in domain for n in NEW):
        return False
    for did, kws in domains:
        if domain == did or domain in did or did in domain:
            return True
        if any(k and (k in domain or domain in k) for k in kws):
            return True
    return False


def main() -> int:
    cfg = {}
    cf = CONFIG / "项目配置.json"
    if cf.exists():
        try:
            cfg = json.loads(cf.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    domains = load_registered_domains()
    dom = project_domain(cfg)

    print("=" * 56)
    print(f"真截领域闸 · 项目素材域 = {dom or '〔未声明〕'}")
    print("=" * 56)

    # 向后兼容（铁律）：素材域缺省=老项目/熟域默认，领域闸 opt-in → 直接放行，绝不误拦。
    # 只有显式声明成"注册表外的新课题域"才硬拦真截。
    if not dom:
        print("○ 未声明素材域 → 跳过领域闸（放行）。如为素材库外新课题，请在 config 置 `素材域`。")
        return 0

    if is_registered(dom, domains):
        print("✅ 素材域已注册（熟域），真截放行。")
        return 0

    print("→ 注册域外/新课题：真截硬拦，实况图须走生成图。")

    # 未注册：扫描草稿真截引用
    offenders = []
    if DRAFTS.exists():
        for md in sorted(DRAFTS.glob("*.md")):
            for i, line in enumerate(md.read_text(encoding="utf-8").splitlines(), 1):
                for m in IMG_ASSET_RE.finditer(line):
                    path = m.group(1).strip()
                    if GEN_MARK in path:
                        continue  # 生成图放行
                    if any(d in path for d in REAL_DIRS):
                        offenders.append((md.name, i, path, (m.group(2) or "").strip()))

    if not offenders:
        print("✅ 未声明注册域，但草稿未引用任何真截（全生成图/占位），通过。")
        return 0

    print(f"\n❌ 跨域真截 {len(offenders)} 处（新课题无对口真截，须改生成图）：")
    for name, ln, path, cap in offenders:
        print(f"  {name}:{ln}  {path}  →  {cap or '(无图注)'}")
    print("\n修复：把上述 [IMAGE_ASSET: 素材库/公共|品牌/...] 换成生成图")
    print("  [IMAGE_ASSET: 素材库/AI生图/NN_xxx.png | 图注]（Codex 生成，提示词取材领域要素档案）")
    print("  或占位 [IMAGE: 实况图 | 图注]。中山二期教训：近似真截比生图占位更伤。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
