#!/usr/bin/env python3
"""项目技术方案路由判定。显式配置优先，旧项目只认研究/咨询强信号。"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

SERVICE_ROUTE = "服务研究类"
SOFTWARE_ROUTE = "软件平台类"
HYBRID_ROUTE = "半软半科"   # 半软件半科技服务（平台开发+研究/算法/仿真并存，如源网荷储平台开发）
GENERIC_ROUTE = "通用技术类"  # 既有块型9A/9B/9C：工程、货物与普通服务，不套软件范例

# 大纲深化是一项通用能力，是否启用及读取哪组范例由路由适配表决定。
# route profile：一个路由决定四件事——深化策略/asset资源集/写法样板/深度闸阈值基准。
# ② 索引支柱：`大纲范例` 是该路由的资产索引入口(_索引.md)，`写法样板` 指向该路由的颗粒度标尺样例。
# 路径均为【真实存在】的 asset（project_route.py 自检会校验，见 verify_profile_assets）。
ROUTE_PROFILES = {
    SERVICE_ROUTE: {
        "深化资产": "服务类",
        "深化策略": "worked单元（方法→结合实际应用→数据图表结果→分析判断与路径）",
        "大纲范例": "assets/大纲范例/服务类/_索引.md",
        "写法样板": "assets/大纲范例/逻辑链版深化大纲样例.md",
        "范式A语料": "参考语料/标5_配电网城市更新协同规划研究",
        "通用块写法": "assets/examples/",
        "阈值基准": "服务类认可稿(标5)",
    },
    SOFTWARE_ROUTE: {
        "深化资产": "",
        "深化策略": "块型1施工图（平台功能模块料级：功能项→功能子项→交互/数据/校验/异常/产出）",
        "大纲范例": "assets/大纲范例/软件类/_索引.md",
        "写法样板": "assets/contracts/块级要素契约.md",
        "范式A语料": "参考语料/综合能源智能管控平台",  # 优中选优：3.5段/506字，深于庐江；庐江(340字)降备选
        "通用块写法": "assets/examples/",
        "阈值基准": "软件类认可稿",
    },
    HYBRID_ROUTE: {
        "深化资产": "半软半科",
        "深化策略": "分块混合——软件功能块用块型1、含算法/仿真/研究的块用worked单元；由块类型决定，非全篇统一",
        "大纲范例": "assets/大纲范例/半软半科/_索引.md",
        "写法样板": "assets/大纲范例/软件类算法模块样例.md",
        "范式A语料": "参考语料/源网荷储全景模拟平台",
        "通用块写法": "assets/examples/（进度照技术规范书排期、组织/质量照样例）",
        "阈值基准": "半软半科同类认可稿（缺则软件类为主+研究块参服务类）",
    },
    GENERIC_ROUTE: {
        "深化资产": "",
        "深化策略": "沿用块型9A/9B/9C，按本标工序、设备条目或服务事项形成写作单元",
        "大纲范例": "assets/大纲范例/README.md",
        "写法样板": "assets/contracts/块级要素契约.md",
        "范式A语料": "",
        "通用块写法": "assets/examples/",
        "阈值基准": "本项目同类成品与块型契约，不套软件或研究类专属结构",
    },
}

# 兼容旧调用名，值由同一张 profile 表派生，不再维护第二套路由表。
OUTLINE_REFINEMENT_PROFILES = {route: profile["深化资产"] for route, profile in ROUTE_PROFILES.items()
                               if profile["深化资产"]}

# 信号词（无显式配置时的启发判定）
_SOFT_SIGNALS = ("软件平台", "信息化", "系统建设", "平台开发", "系统开发", "功能模块", "平台建设", "系统功能")
_RESEARCH_SIGNALS = ("研究", "咨询", "规划", "仿真", "模拟")

# 独立逐条应答的请求，不把“响应承诺书”“偏离表”“其他资料”当作点对点。
P2P_REQUEST_PATTERNS = (
    "点对点", "逐条应答", "逐条响应", "逐条满足", "条款应答", "条款响应",
    "技术规范书应答", "规范书应答", "技术规范书响应", "规范书响应",
)


def point_to_point_requested(text: str) -> bool:
    for match in re.finditer("|".join(P2P_REQUEST_PATTERNS), text):
        # 文件名中的“规范书响应承诺书”不是逐条应答；继续检查同段后续真实要求。
        if match.group().endswith(("应答", "响应")) and re.match(
            r"\s*(?:承诺书|承诺函|声明书|声明函)", text[match.end():]
        ):
            continue
        prefix = re.split(r"[。；;\n]", text[max(0, match.start() - 18):match.start()])[-1]
        if not re.search(r"(?:无需|不必|不要求|不需要|不需|免于).{0,8}$", prefix):
            return True
    return False


def point_to_point_required(cfg: dict[str, Any]) -> bool:
    """配置层唯一判断；原文检测由 build_point_to_point 完成，S1要求将决定落回项目配置。"""
    p2p = cfg.get("点对点应答") or {}
    if isinstance(p2p, dict) and isinstance(p2p.get("启用"), bool) and str(p2p.get("依据") or "").strip():
        return p2p["启用"]
    if isinstance(p2p, dict) and p2p.get("启用") is True:
        return True
    titles = list(cfg.get("必备章节") or [])
    for chapter in (cfg.get("章节") or {}).values():
        titles += [str(chapter.get("标题", "")), str(chapter.get("类型", ""))]
        titles += list(chapter.get("评分项标题") or []) + list(chapter.get("评分子项") or [])
    return any(point_to_point_requested(str(title)) for title in titles)


def reference_mode(cfg: dict[str, Any]) -> str:
    match = re.match(r"^([AB])(?:$|[（(\s])", str(cfg.get("范式") or "").strip(), re.I)
    return match[1].upper() if match else ""


def load_project_config(project_root: Path, strict: bool = False) -> dict[str, Any]:
    path = project_root / "config" / "项目配置.json"
    if not path.exists():
        if strict:
            raise ValueError(f"缺少项目配置：{path}")
        return {}
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            raise ValueError("项目配置必须为JSON对象")
        return cfg
    except (OSError, ValueError) as exc:
        if strict:
            raise ValueError(f"项目配置不可读取：{exc}") from exc
        return {}


def route_is_guessed(cfg: dict[str, Any]) -> bool:
    """方案路由未显式声明（靠 内容单元块型/标的类型/文本信号 猜）→ True。
    R5 审计：16/21 老项目路由为 None 全靠猜，判错即用错资产/阈值/语料（图基准里混进云南DLP参数表就是例）。"""
    return not str(cfg.get("方案路由") or cfg.get("技术方案路由") or "").strip()


def solution_route(cfg: dict[str, Any]) -> str:
    routes = []
    for key in ("方案路由", "技术方案路由"):
        explicit = str(cfg.get(key) or "").strip()
        if not explicit:
            continue
        if any(k in explicit for k in ("半软半科", "软硬结合", "软件+研究", "平台+研究")):
            routes.append(HYBRID_ROUTE)
        elif any(k in explicit for k in ("服务研究", "研究咨询", "规划咨询")):
            routes.append(SERVICE_ROUTE)
        elif any(k in explicit for k in ("软件平台", "信息化", "系统建设")):
            routes.append(SOFTWARE_ROUTE)
        elif explicit == GENERIC_ROUTE:
            routes.append(GENERIC_ROUTE)
        else:
            raise ValueError(f"方案路由无法识别：{key}={explicit}；请从{'、'.join(ROUTE_PROFILES)}中选择")
    if len(set(routes)) > 1:
        raise ValueError("方案路由与技术方案路由冲突，请保留一致的项目类型")
    if routes:
        return routes[0]

    block = str(cfg.get("内容单元块型") or "").strip()
    target = str(cfg.get("标的类型") or cfg.get("交付性质") or "").strip()
    if any(k in block for k in ("研究", "咨询")):
        return SERVICE_ROUTE
    if "非软件平台" in target or "研究/咨询类" in target or "咨询研究服务标" in target:
        return SERVICE_ROUTE
    if cfg.get("标书等于预研究") is True:
        return SERVICE_ROUTE

    # 信号判定：既有软件建设强信号、又有研究/算法/仿真强信号 → 半软半科
    text = " ".join(str(cfg.get(k, "")) for k in ("标的类型", "交付性质", "内容单元块型", "项目概述", "标题", "方案路由"))
    has_soft = any(s in text for s in _SOFT_SIGNALS)
    has_research = any(s in text for s in _RESEARCH_SIGNALS)
    if has_soft and has_research:
        return HYBRID_ROUTE
    if has_research:
        return SERVICE_ROUTE
    return SOFTWARE_ROUTE if has_soft else GENERIC_ROUTE


def is_service_research(cfg: dict[str, Any]) -> bool:
    return solution_route(cfg) == SERVICE_ROUTE


def route_profile(cfg: dict[str, Any]) -> dict[str, str]:
    """返回当前路由的 profile（深化策略/asset集/通用块写法/阈值基准）。"""
    return ROUTE_PROFILES[solution_route(cfg)]


def outline_refinement_profile(cfg: dict[str, Any]) -> str:
    """返回当前路由的大纲深化资产类型；空字符串表示尚未接入。"""
    return route_profile(cfg)["深化资产"]


def requires_outline_refinement(cfg: dict[str, Any]) -> bool:
    """当前方案路由是否必须在正文写作前形成深化大纲。"""
    return bool(outline_refinement_profile(cfg))


HARNESS_ROOT = Path(__file__).resolve().parents[2]


def verify_profile_assets(cfg: dict[str, Any], project_root: Path | None = None) -> list[str]:
    """校验当前路由 profile 声明的 asset 路径【真实存在】（大纲范例/写法样板/通用块写法）。
    返回缺失路径列表（空=全在）。防 profile 指向不存在目录（Codex P2-1）。"""
    prof = route_profile(cfg)
    missing = []
    for key in ("大纲范例", "写法样板", "通用块写法"):
        raw = str(prof.get(key, "")).split("（", 1)[0].strip()  # 去中文括注
        if not raw:
            continue
        p = HARNESS_ROOT / raw
        if not p.exists():
            missing.append(f"{key}={raw}")
    # 范式A语料：不仅要目录在、还要【非空】（≥1个切片 md）。治"有索引没语料"空档——
    # 半软半科曾只有 _索引+doctrine、参考语料未回流，自检却因只查 _索引 而放行（本次补）。
    selected = str(cfg.get("参考成品目录") or "").strip()
    if reference_mode(cfg) == "A" and selected and not selected.startswith("〔"):
        from harness_doctor import _resolve_ref_dir
        path = _resolve_ref_dir(project_root or HARNESS_ROOT, HARNESS_ROOT,
                                {"参考成品目录": str(Path(selected).expanduser())})
        if not path.is_dir() or not any(p.is_file() and p.suffix.lower() in (".md", ".docx")
                                       and not p.name.startswith(("_", "~")) for p in path.iterdir()):
            missing.append(f"参考成品目录={selected}（不存在或没有可读成品/切片）")
        return missing
    corpus = str(prof.get("范式A语料", "")).split("（", 1)[0].strip()
    if corpus and reference_mode(cfg) != "B":
        cp = HARNESS_ROOT / corpus
        # 语料在 .gitignore、只在本地（R2）：缺失时指回清单重建，别静默降级范式B
        hint = "（缺·见 assets/参考语料清单.md 按成品源重建：slice_reference_to_md.py --source）"
        if not cp.is_dir():
            missing.append(f"范式A语料={corpus}{hint}")
        elif not list(cp.glob("[0-9]*.md")):
            missing.append(f"范式A语料={corpus}（目录空·成品未回流，见 assets/参考语料清单.md）")
    return missing


def main(argv=None) -> int:
    """同一入口供只读路由预览和S1门禁使用；不改写项目配置或标书。"""
    from _paths import DATA_ROOT  # noqa
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--check", action="store_true", help="S1：要求显式项目路由并校验启用条件与资产")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        cfg = load_project_config(args.project_root, strict=True)
        route, prof = solution_route(cfg), route_profile(cfg)
        from build_point_to_point import detect_need
        detected, reasons = detect_need(project_root=args.project_root)
        errors = []
        if args.check and route_is_guessed(cfg):
            errors.append("方案路由未显式声明：自动判定仅作候选，请写回config/项目配置.json后进入S2")
        if cfg.get("范式") and not reference_mode(cfg):
            errors.append("范式无法识别，请填写A（有同域成品）或B（无对口成品）")
        if args.check and detected and not point_to_point_required(cfg):
            errors.append("检出点对点应答要求：请在项目配置显式启用并按本标格式确定承接位置")
        missing = verify_profile_assets(cfg, project_root=args.project_root)
        errors.extend(f"路由资产缺失：{item}" for item in missing)
        result = {"route": route, "guessed": route_is_guessed(cfg),
                  "outline_refinement": outline_refinement_profile(cfg),
                  "outline_source": "config/深化大纲.md" if requires_outline_refinement(cfg) else "config/大纲.md",
                  "reference_mode": reference_mode(cfg), "material_domain": cfg.get("素材域", ""),
                  "point_to_point": {"enabled": point_to_point_required(cfg), "detected": detected, "reasons": reasons},
                  "common_outline_rules": ["三级标题只有一个要素不深化；直接在本级展开", "需求均有主响应位置"],
                  "profile": prof, "errors": errors}
    except (ValueError, OSError, TypeError) as exc:
        result = {"errors": [str(exc)]}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if "route" in result:
            print(f"方案路由：{result['route']}（{'候选，未确认' if result['guessed'] else '显式配置'}）")
            print(f"深化大纲：{result['outline_refinement'] or '不启用（沿用本路由块型）'}；写作真源：{result['outline_source']}")
            print(f"参考范式：{result['reference_mode'] or '未声明'}；素材域：{result['material_domain'] or '未声明'}")
            print(f"独立点对点：{'启用' if result['point_to_point']['enabled'] else '未启用'}")
            for reason in result['point_to_point']['reasons']:
                print(f"  检测依据：{reason}")
            print("通用标题规则：三级标题只有一个要素不深化；不通过补造第二个要素凑层级。")
            for key, value in result["profile"].items():
                print(f"  {key}：{value}")
        for error in result["errors"]:
            print(f"❌ {error}")
        if not result["errors"]:
            print("✅ 路由与资产检查通过")
    return 2 if result["errors"] else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
