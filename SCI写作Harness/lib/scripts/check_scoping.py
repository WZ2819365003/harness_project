#!/usr/bin/env python3
"""S0 立项闸：期刊画像存在、候选主张结构合法、输入登记每件有来源与用途（计划 §3.9）。

**只读。** 规则四条（计划 §7 定稿）+ W11 一条 + W12 一条：

| rule | severity | 判什么 |
|---|---|---|
| `missing_journal_profile` | block | `config/paper.json` 缺 `journal/article_type/stage`，或 `assets/journals/<j>/<t>/<s>.json` 不存在 |
| `invalid_claims_schema`   | block | `config/claims.json` 过不了 `claims.schema.json` |
| `invalid_inputs_registry` | block | `inputs/登记表.json` 某件缺 `path` / `source` / `purpose` |
| `profile_uncalibrated`    | warn  | 画像存在但 `calibrated: false`（页数、字数等还是占位值） |
| `invalid_figure_mode`     | block | （W11）`config/paper.json` 写了 `figure_mode` 但不是 `script` / `image_model`（缺省 script；契约「图像模型模式」节） |
| `invalid_figure_ship_policy` | block | （W12）`config/paper.json` 写了 `figure_ship_policy` 但不是 `strict` / `ship_with_issues`（缺省 strict；skill「图表生产」带问题出件节） |

**这一步不查证据外键**：候选主张指向的证据键这会儿还没有台账可查（台账是 S1 的产物）。
悬空键由 S2.5 的 `check_research_readiness` 判 `dangling_evidence_key`——用例 2a 要的就是
「立项放行、准入阻断」这一前一后两个结论。

用法：
  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_scoping.py --target review
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from figure_kit.image_model import figure_mode_problem, ship_policy_problem  # noqa: E402

REQUIRED_PAPER_FIELDS = ("journal", "article_type", "stage")
REQUIRED_INPUT_FIELDS = ("path", "source", "purpose")


def read_json(p: Path, what: str):
    """必需输入：不存在或不是合法 JSON 一律抛错 → `execution_status=error` → 2。"""
    if not p.exists():
        raise FileNotFoundError(f"{what} 不存在：{p}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} 不是合法 JSON：{p}（{exc}）") from exc


def claims_validator():
    """`claims.schema.json` 的校验器。跨文件 `$ref` 走本地 registry，不联网。"""
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    schemas = paths.schemas_dir()
    resources = []
    for f in sorted(schemas.glob("*.schema.json")):
        contents = json.loads(f.read_text(encoding="utf-8"))
        resources.append((contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012)))
    registry = Registry().with_resources(resources)
    root = json.loads((schemas / "claims.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator({"$ref": root["$id"]}, registry=registry)


def main(args: argparse.Namespace) -> GateResult:
    P = paths.project_paths()
    result = GateResult(target=args.target)

    # —— 期刊画像 ——
    paper_f = P["config"] / "paper.json"
    paper = read_json(paper_f, "config/paper.json")
    missing = [k for k in REQUIRED_PAPER_FIELDS if not str(paper.get(k, "")).strip()]
    if missing:
        result.add(Finding(
            file="config/paper.json", line=0, rule="missing_journal_profile", severity="block",
            message=f"缺字段 {', '.join(missing)}；没有目标期刊/类型/阶段就没有画像可查（页数、栏宽、匿名要求都无从判起）",
            extra={"missing": missing},
        ))
    else:
        profile_f = paths.journal_profile(paper["journal"], paper["article_type"], paper["stage"])
        if not profile_f.exists():
            result.add(Finding(
                file="config/paper.json", line=0, rule="missing_journal_profile", severity="block",
                message=(
                    f"画像不存在：{profile_f.relative_to(paths.HARNESS_ROOT)}"
                    f"（journal={paper['journal']} article_type={paper['article_type']} stage={paper['stage']}）"
                ),
                extra={"profile": str(profile_f)},
            ))
        else:
            profile = read_json(profile_f, "期刊画像")
            if not profile.get("calibrated", False):
                result.add(Finding(
                    file=str(profile_f.relative_to(paths.HARNESS_ROOT)), line=0,
                    rule="profile_uncalibrated", severity="warn",
                    message="画像 calibrated:false —— 页数/字数/匿名等还是占位值，按它判版面等于没判；投稿前须照官网校准",
                    extra={"journal": paper["journal"], "stage": paper["stage"]},
                ))

    # —— 出图模式（W11）：写了就必须是 script / image_model ——
    why = figure_mode_problem(paper)
    if why:
        result.add(Finding(
            file="config/paper.json", line=0, rule="invalid_figure_mode", severity="block",
            message=why, extra={"figure_mode": paper.get("figure_mode")},
        ))

    # —— 出件策略（W12）：写了就必须是 strict / ship_with_issues ——
    why = ship_policy_problem(paper)
    if why:
        result.add(Finding(
            file="config/paper.json", line=0, rule="invalid_figure_ship_policy", severity="block",
            message=why, extra={"figure_ship_policy": paper.get("figure_ship_policy")},
        ))

    # —— 候选主张（只验结构，不查证据外键）——
    claims_f = P["config"] / "claims.json"
    claims = read_json(claims_f, "config/claims.json")
    for err in sorted(claims_validator().iter_errors(claims), key=lambda e: list(e.path)):
        where = "/".join(str(x) for x in err.path) or "(顶层)"
        result.add(Finding(
            file="config/claims.json", line=0, rule="invalid_claims_schema", severity="block",
            message=f"{where}: {err.message}",
            extra={"path": [str(x) for x in err.path]},
        ))

    # —— 输入登记 ——
    reg_f = P["inputs"] / "登记表.json"
    registry = read_json(reg_f, "inputs/登记表.json")
    items = registry.get("items")
    if not isinstance(items, list):
        result.add(Finding(
            file="inputs/登记表.json", line=0, rule="invalid_inputs_registry", severity="block",
            message="顶层缺 items 数组（空项目写 {\"items\": []}）",
        ))
    else:
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                result.add(Finding(
                    file="inputs/登记表.json", line=0, rule="invalid_inputs_registry", severity="block",
                    message=f"items[{i}] 不是对象", extra={"index": i},
                ))
                continue
            lack = [k for k in REQUIRED_INPUT_FIELDS if not str(item.get(k, "")).strip()]
            if lack:
                result.add(Finding(
                    file="inputs/登记表.json", line=0, rule="invalid_inputs_registry", severity="block",
                    message=(
                        f"items[{i}]（{item.get('path', '?')}）缺 {', '.join(lack)}；"
                        f"来源与用途缺一，这份材料日后就说不清能不能进正文"
                    ),
                    extra={"index": i, "missing": lack},
                ))
    return result


if __name__ == "__main__":
    run_gate_main(main, description="S0 立项闸：期刊画像、候选主张结构、输入登记（只读）", prog="check_scoping.py")
