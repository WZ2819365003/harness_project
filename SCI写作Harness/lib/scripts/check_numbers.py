#!/usr/bin/env python3
"""check_numbers.py —— 正文数值闸（**只读**；计划 §3.7，规则名见 §7 定稿表）。

对 `paper/sections/*.tex` 逐段核：

| 查什么 | rule |
|---|---|
| 有没有正文（逐段：去注释与不产正文的命令后 ≥ 20 个字母，D7 裁决 6） | `no_sections`(block) `empty_section`(block) |
| 豁免区之外的手敲数字 | `naked_number`(block)；**数学环境里**的数字若在 `assets/contracts/数学常数允许列表.json` 的 `numbers` 里、或是结构常数（上下标整数 / `\\frac{整数}{整数}` / `\\tag{}` 式号）→ 放行（2G） |
| `\\MF{fact_id}` 方法事实宏（2G） | `unknown_fact_key`(block：键不在 `config/method_facts.json`) `fact_value_not_numeric`(block：该事实没有数值 `value`) `method_facts_tex_stale`(block：用了 `\\MF` 而 `paper/method_facts.tex` 缺失或与事实表重渲染结果不符) |
| `% @P` / `% @A` 的绑定 | `unknown_paragraph`(block) `assertion_not_in_paragraph`(block) |
| `\\EV` 的键在不在授权范围/台账里 | `key_not_authorized`(block) `unknown_key`(block) `quarantined_key`(block) |
| 键与断言的口径 | `assertion_mismatch`(block，集合成员规则见 `tex_kit.binding`) |
| 视图 | `view_not_allowed`(block) |
| 方向词 | `direction_word_mismatch`(block) |
| 非预测证据键（W6：键挂在 `record_kind=non_forecast_outcome` 的实验上，判定同 `check_experiment_protocol.non_forecast_keys`）只能在**无主张锚**、授权它的断言**全是** `relation: outcome` 的段里用 `\\EV` 引 | `non_forecast_in_claim_paragraph`(block) |
| `.tex` 里的授权注释 | `ignored_inline_authorization`(warn) |
| `pending` 的键 | `pending_key`(gap) + `Gap(gap_id="pending:<键>")` |

**授权源是 `outline/assertions.lock.json`**，不是 `outline/assertions.json`：
改工作副本扩大不了授权（用例 21-4），`.tex` 里写 `% @keys …` 更扩大不了（用例 21-1）。
lock 缺 → `execution_status=error` → 两目标都 2。`config/experiments.json`（W6，判非预测键）缺 → 按没有
非预测记录算（归 S1 的 `experiments_missing`），不是合法 JSON → 2。

**这个闸一个字节都不写。**

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_numbers.py \\
        --target review|submission [--json]
"""
from __future__ import annotations

import argparse
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from tex_kit import binding  # noqa: E402
from evidence_kit import ledger as L  # noqa: E402
from scripts.build_method_facts_tex import is_numeric_value, load_facts, render_method_facts_tex  # noqa: E402
from scripts.check_experiment_protocol import (  # noqa: E402
    describe_non_forecast,
    load_non_forecast_experiments,
    non_forecast_keys,
)
from tex_kit.parse import (  # noqa: E402
    MIN_PROSE_LETTERS,
    EvRef,
    ParsedTex,
    iter_tex_files,
    mask_comments,
    parse_tex_file,
)

ALLOWLIST_CONTRACT = "数学常数允许列表.json"


class MathAllowlist:
    """数学常数允许列表契约（`assets/contracts/数学常数允许列表.json`）：只在数学环境里生效。"""

    def __init__(self, doc: dict) -> None:
        try:
            self.values = {abs(Decimal(str(v))) for v in doc["numbers"]}
        except (KeyError, InvalidOperation, TypeError) as exc:
            raise ValueError(f"{ALLOWLIST_CONTRACT} 的 numbers 不合法：{exc}") from exc
        self.structural = {r["id"] for r in doc.get("structural_rules", [])}
        self.environments = tuple(doc.get("math_environments") or ())

    @classmethod
    def load(cls) -> "MathAllowlist":
        import json

        from core.paths import contracts_dir

        path = contracts_dir() / ALLOWLIST_CONTRACT
        try:
            return cls(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            raise ValueError(f"读不了数学常数允许列表契约 {path}：{exc}") from exc

    def allows(self, token: str) -> bool:
        """数值（按绝对值）在列表里。`0,1` 这类被 NUMBER_RE 连成一个 token 的逗号列表逐项判。"""
        parts = token.rstrip("%").replace("+", "").replace("-", "").split(",")
        try:
            return all(abs(Decimal(p)) in self.values for p in parts if p)
        except InvalidOperation:
            return False

    def exempts(self, num) -> str | None:
        """数学环境里的这个 token 放不放行：放行 → 理由（结构规则 id 或 `allowlist`）；否则 None。"""
        if not num.in_math:
            return None
        if num.structural and num.structural in self.structural:
            return num.structural
        if self.allows(num.text):
            return "allowlist"
        return None

#: 方向词（计划 §7 登记的 `direction_word_mismatch`）。只认这几个词，多一个都不猜。
DIRECTION_WORDS: dict[str, tuple[str, ...]] = {
    "improvement": ("improve", "improves", "improvement", "better"),
    "degradation": ("worse",),
    "decrease": ("reduce", "reduces", "reduction", "decrease", "decreases"),
    "increase": ("increase", "increases"),
}

_WORD_RES = {
    kind: re.compile(r"\b(" + "|".join(words) + r")\b", re.IGNORECASE)
    for kind, words in DIRECTION_WORDS.items()
}


def _decimal(entry: dict) -> Decimal | None:
    raw = entry.get("exact_value", entry.get("raw_value"))
    if raw is None:
        return None
    try:
        return Decimal(str(raw))
    except InvalidOperation:
        return None


def _direction_findings(
    ref: EvRef, entry: dict, parsed: ParsedTex, file: str
) -> list[Finding]:
    """`\\EVd{键}` 所在句的方向词与台账 `better` × 差值符号是否冲突。

    只查 delta 视图（`\\EVd{键}` / `\\EV[delta]{键}`）：方向词说的是**差值**的方向，
    `\\EV{键}` 引的是水平值（基线 MAPE 本身是正数，与「reduces」不矛盾）。
    """
    if ref.macro != "EVd" and ref.view != "delta":
        return []
    better = entry.get("better")
    value = _decimal(entry)
    if better not in ("higher", "lower") or value is None or value == 0:
        return []
    sentence = parsed.sentence_at(ref.offset)
    hits = {kind: m.group(1) for kind, rx in _WORD_RES.items() if (m := rx.search(sentence))}
    if not hits:
        return []

    direction = Decimal(1) if better == "higher" else Decimal(-1)
    improvement = value * direction
    moved = "上升" if value > 0 else "下降"
    verdict = "改善" if improvement > 0 else "恶化"
    conflicts: list[tuple[str, str]] = []
    if "decrease" in hits and value > 0:
        conflicts.append((hits["decrease"], f"差值 {value} 为正（指标{moved}）"))
    if "increase" in hits and value < 0:
        conflicts.append((hits["increase"], f"差值 {value} 为负（指标{moved}）"))
    if "improvement" in hits and improvement < 0:
        conflicts.append((hits["improvement"], f"better={better} 且差值 {value} → 实际是{verdict}"))
    if "degradation" in hits and improvement > 0:
        conflicts.append((hits["degradation"], f"better={better} 且差值 {value} → 实际是{verdict}"))

    return [
        Finding(
            file=file, line=ref.line, rule="direction_word_mismatch", severity="block",
            message=(
                f"方向词 {word!r} 与台账不符：{why}。"
                f"「改善/恶化」由 better 与差值符号定（improvement = 差值 × direction，"
                f"better=lower 时 direction=-1），宏只输出数值——不要自己推"
            ),
            extra={"key": ref.key, "better": better, "value": str(value),
                   "word": word, "sentence": sentence[:200]},
        )
        for word, why in conflicts
    ]


def _check_key(
    ref: EvRef,
    *,
    paragraph_id: str | None,
    authorized: dict[str, list],
    ledger: dict[str, dict],
    parsed: ParsedTex,
    file: str,
    gaps: dict[str, Gap],
) -> list[Finding]:
    """一次 `\\EV` 引用的全部检查。"""
    out: list[Finding] = []
    key = ref.key
    where = {"file": file, "line": ref.line}
    entry = ledger.get(key)
    if entry is None:
        return [Finding(
            **where, rule="unknown_key", severity="block",
            message=f"证据键 {key} 不在 evidence/ledger.json 里（宏也不会存在，编译期会炸）",
            extra={"key": key, "paragraph_id": paragraph_id},
        )]

    status = entry.get("status", "pending")
    if status == "quarantined":
        out.append(Finding(
            **where, rule="quarantined_key", severity="block",
            message=f"证据键 {key} 已被隔离（{entry.get('quarantine_reason', '未写理由')}）："
                    f"被隔离的证据不得进正文，build_evidence_tex 也不会给它生成宏",
            extra={"key": key, "paragraph_id": paragraph_id},
        ))

    owners = authorized.get(key, [])
    if not owners:
        out.append(Finding(
            **where, rule="key_not_authorized", severity="block",
            message=(
                f"证据键 {key} 不在本段断言授权的键集里"
                f"（{'段 ' + paragraph_id if paragraph_id else '该处不属于任何 % @P 段'}；"
                f"授权键：{', '.join(sorted(authorized)) or '（无）'}）。"
                f"授权只认 outline/assertions.lock.json——改 .tex 注释或 assertions.json 都不算数"
            ),
            extra={"key": key, "paragraph_id": paragraph_id},
        ))
    else:
        if not any(binding.key_matches_assertion(entry, a) for a in owners):
            reason = binding.mismatch_reason(entry, owners[0]) or ""
            out.append(Finding(
                **where, rule="assertion_mismatch", severity="block",
                message=f"{reason}（集合成员规则见计划 §7-4：差值键要 experiment/baseline 双对齐，"
                        f"单值键的 experiment_id 只需 ∈ {{断言 experiment_id, baseline_id}}）",
                extra={"key": key, "paragraph_id": paragraph_id,
                       "assertions": [a.assertion_id for a in owners]},
            ))

    # **有效视图集合由台账单一函数给出**（D6 裁决 13）：`\EVd{k}` 按宏定义就是
    # `\EV[delta]{k}`，生成器给带 baseline_id 的键生成了 delta 宏；检查器若只认
    # `allowed_views`，等价写法就会被误阻断。生成器与检查器读同一份集合。
    view = "delta" if ref.macro == "EVd" else ref.view
    allowed_views = L.allowed_view_names(entry)
    if view not in allowed_views:
        if view == "delta" and not entry.get("baseline_id"):
            written = "\\EVd" if ref.macro == "EVd" else "\\EV[delta]"
            message = (
                f"{written} 要的是 delta 宏，但键 {key} 没有 baseline_id，"
                f"build_evidence_tex 不会给它生成 delta 宏"
            )
        else:
            hint = ""
            if view.startswith("view="):
                hint = "（可选参数**直接是视图名**：写 \\EV[decimal_3]{键}，不要写 view=）"
            message = (
                f"键 {key} 没有声明视图 {view!r}；"
                f"可用：{', '.join(allowed_views) or '（无）'}{hint}"
            )
        out.append(Finding(
            **where, rule="view_not_allowed", severity="block",
            message=message,
            extra={"key": key, "view": view, "allowed_views": allowed_views},
        ))

    if status == "pending":
        blocked = sorted({a.claim_id for a in owners if a.claim_id})
        gap_id = f"pending:{key}"
        gaps.setdefault(gap_id, Gap(
            gap_id=gap_id,
            blocked_claims=blocked,
            closing_condition=f"补齐 {key} 的核验记录（numeric 要 source + computation）后重跑 build_ledger.py",
            owner="研究团队（证据核验）",  # 切片 2 §3A-A2 统一文案
            status="open",
        ))
        out.append(Finding(
            **where, rule="pending_key", severity="gap",
            message=f"证据键 {key} 还是 pending：可进审阅稿，--target submission 下阻断",
            extra={"key": key, "paragraph_id": paragraph_id, "gap_id": gap_id},
        ))

    out.extend(_direction_findings(ref, entry, parsed, file))
    return out


#: W6：非预测证据键只能挂在这个 relation 的断言上（且所在段无主张锚）。
OUTCOME_RELATION = "outcome"


def _non_forecast_findings(
    ref: EvRef,
    *,
    authp: binding.AuthorizedParagraph,
    owners: list,
    info: dict,
    file: str,
) -> list[Finding]:
    """`\\EV` 引了非预测证据键：段必须无主张锚，授权它的断言必须全是 `relation: outcome`。

    键没被本段授权的情形已由 `key_not_authorized` 报，这里不重复。授权源只认 lock——
    改工作副本里的 relation 或段锚都救不了这一条。
    """
    if not owners:
        return []
    bad_relations = sorted({a.relation for a in owners if a.relation != OUTCOME_RELATION})
    if not bad_relations and not authp.claims:
        return []
    why = []
    if bad_relations:
        names = ", ".join(a.assertion_id for a in owners if a.relation != OUTCOME_RELATION)
        why.append(f"授权它的断言 {names} 的 relation 是 {', '.join(bad_relations)}（必须是 {OUTCOME_RELATION}）")
    if authp.claims:
        why.append(f"段 {authp.paragraph_id} 带主张锚 {' '.join('[' + c + ']' for c in authp.claims)}")
    return [Finding(
        file=file, line=ref.line, rule="non_forecast_in_claim_paragraph", severity="block",
        message=(
            f"{describe_non_forecast(ref.key, info)}：竞赛结果这类读数只能在无主张锚、断言 relation="
            f"{OUTCOME_RELATION} 的段里报告，不与任何主张共段；这里{'，且'.join(why)}。"
            f"回 S3 把它移到单独一段并重新冻结"
        ),
        extra={"key": ref.key, "paragraph_id": authp.paragraph_id,
               "assertions": [a.assertion_id for a in owners], "relations": sorted({a.relation for a in owners}),
               "claims": list(authp.claims), "experiment_id": info["experiment_id"]},
    )]


def _empty_section_findings(parsed: ParsedTex, rel: str) -> list[Finding]:
    """三种「文件在、正文没有」（D6 裁决 8 + D7 裁决 6）：

    | reason | 什么形状 |
    |---|---|
    | `no_body` | 去注释后一个字都不剩 |
    | `no_paragraph_marker` | 有正文但一个 `% @P` 都没有 |
    | `thin_prose` | 某个 `% @P` 段的**有效正文**不足 `MIN_PROSE_LETTERS` 个字母 |

    第三种是 D7 补的。D6 只问「去注释后还剩不剩字符」，于是一段里只留一个
    `\\label{empty}`（或几条交叉引用、或光秃秃一个 `\\EV` 宏）就算「有正文」，
    闸退 0、`publication_eligible=true`。不产正文的结构命令不能替正文冒名。
    """
    out: list[Finding] = []
    body = mask_comments(parsed.text)[0].strip()
    if not body:
        return [Finding(
            file=rel, line=0, rule="empty_section", severity="block",
            message="去掉注释之后一个字都不剩：文件在、正文没有——这不是「没问题」，是没写",
            extra={"reason": "no_body"},
        )]
    if not parsed.paragraph_markers:
        out.append(Finding(
            file=rel, line=1, rule="empty_section", severity="block",
            message="有正文却没有一个 `% @P <paragraph_id>` 段首标记："
                    "没有段落绑定就没有授权范围，这一整篇正文等于没被核过",
            extra={"reason": "no_paragraph_marker"},
        ))
    for para in parsed.paragraphs:
        if para.paragraph_id is None:
            continue   # 段前区没有段首标记，它的问题由 no_paragraph_marker / 未授权键去报
        letters = para.prose_letters
        if letters < MIN_PROSE_LETTERS:
            out.append(Finding(
                file=rel, line=para.line, rule="empty_section", severity="block",
                message=(
                    f"段 {para.paragraph_id} 去掉注释、引用与宏之后只剩 {letters} 个字母"
                    f"（至少要 {MIN_PROSE_LETTERS} 个）：`\\label` / `\\ref` / `\\cite` 这些命令"
                    f"不产生正文，`\\EV` 展开的是数字不是字——这一段没有写出来"
                ),
                extra={
                    "reason": "thin_prose",
                    "paragraph_id": para.paragraph_id,
                    "letters": letters,
                    "minimum": MIN_PROSE_LETTERS,
                },
            ))
    return out


def check_file(
    path: Path,
    rel: str,
    source: binding.AuthorizationSource,
    ledger: dict[str, dict],
    gaps: dict[str, Gap],
    allowlist: MathAllowlist | None = None,
    facts: dict[str, dict] | None = None,
    non_forecast: dict[str, dict] | None = None,
) -> list[Finding]:
    from tex_kit.parse import MATH_ENVIRONMENTS, parse_tex

    non_forecast = non_forecast or {}

    allowlist = allowlist or MathAllowlist.load()
    envs = allowlist.environments or MATH_ENVIRONMENTS
    parsed = parse_tex(path.read_text(encoding="utf-8"), file=rel, math_environments=envs)
    findings: list[Finding] = []

    empties = _empty_section_findings(parsed, rel)
    findings.extend(empties)
    if any(f.extra.get("reason") == "no_body" for f in empties):
        return findings

    for ia in parsed.inline_authorizations:
        findings.append(Finding(
            file=rel, line=ia.line, rule="ignored_inline_authorization", severity="warn",
            message=f"忽略 .tex 里的授权注释 `%{ia.text}`：授权只认 outline/assertions.lock.json，"
                    f"注释扩大不了允许键集（用例 21）",
            extra={"keyword": ia.keyword},
        ))

    for para in parsed.paragraphs:
        for num in para.numbers:
            if allowlist.exempts(num):
                continue
            where = "数学环境里" if num.in_math else ""
            findings.append(Finding(
                file=rel, line=num.line, rule="naked_number", severity="block",
                message=f"{where}手敲数字 {num.text!r}：结果类数字只能用 \\EV / \\EVd 宏，参数类数字用 \\MF{{fact_id}}"
                        + ("（不在数学常数允许列表里，也不是上下标/分式/式号结构常数）" if num.in_math else "")
                        + f"（本行：{num.context[:120]}）",
                extra={"paragraph_id": para.paragraph_id, "column": num.col, "token": num.text,
                       "in_math": num.in_math},
            ))

        for mf in para.mf_refs:
            fact = (facts or {}).get(mf.key)
            if fact is None:
                findings.append(Finding(
                    file=rel, line=mf.line, rule="unknown_fact_key", severity="block",
                    message=f"\\MF{{{mf.key}}}：键不在 config/method_facts.json 的 fact_id 里"
                            f"（参数类数字先登记进方法事实表，再 build_method_facts_tex.py）",
                    extra={"key": mf.key, "paragraph_id": para.paragraph_id},
                ))
            elif not is_numeric_value(fact.get("value")):
                findings.append(Finding(
                    file=rel, line=mf.line, rule="fact_value_not_numeric", severity="block",
                    message=f"\\MF{{{mf.key}}}：该事实的 value 不是数值字面量（{fact.get('value')!r}），"
                            f"不生成 \\MF 宏；把要用的数拆成一条原子事实登记",
                    extra={"key": mf.key, "paragraph_id": para.paragraph_id},
                ))

        authorized: dict[str, list] = {}
        authp = None
        if para.paragraph_id is None:
            for m in para.assertion_markers:
                findings.append(Finding(
                    file=rel, line=m.line, rule="assertion_not_in_paragraph", severity="block",
                    message=f"断言标记 % @A {m.id} 不在任何段里：段首要先写 % @P <paragraph_id>",
                    extra={"assertion_id": m.id},
                ))
        else:
            authp = source.paragraph(para.paragraph_id)
            if authp is None:
                findings.append(Finding(
                    file=rel, line=para.line, rule="unknown_paragraph", severity="block",
                    message=f"段落 {para.paragraph_id} 不在授权源里"
                            f"（{source.path} 的段：{', '.join(source.paragraph_ids) or '（无）'}）",
                    extra={"paragraph_id": para.paragraph_id},
                ))
                continue
            for m in para.assertion_markers:
                if m.id not in [a.assertion_id for a in authp.assertions]:
                    elsewhere = source.assertion(m.id)
                    detail = (f"它属于段 {elsewhere.paragraph_id}" if elsewhere
                              else "授权源里没有这个断言")
                    findings.append(Finding(
                        file=rel, line=m.line, rule="assertion_not_in_paragraph", severity="block",
                        message=f"断言 {m.id} 不属于段 {para.paragraph_id}（{detail}）",
                        extra={"assertion_id": m.id, "paragraph_id": para.paragraph_id},
                    ))
            authorized = authp.authorized_keys

        for ref in para.ev_refs:
            findings.extend(_check_key(
                ref, paragraph_id=para.paragraph_id, authorized=authorized,
                ledger=ledger, parsed=parsed, file=rel, gaps=gaps,
            ))
            info = non_forecast.get(ref.key)
            if info is not None and authp is not None:
                findings.extend(_non_forecast_findings(
                    ref, authp=authp, owners=authorized.get(ref.key, []), info=info, file=rel,
                ))

    return findings


def _method_facts_state(P: dict[str, Path]) -> tuple[dict[str, dict], str | None]:
    """`({fact_id: fact}, 期望的 method_facts.tex 全文 | None)`。事实表缺 → `({}, None)`。"""
    loaded = load_facts(P["config"])
    if loaded is None:
        return {}, None
    doc, raw = loaded
    return {f["fact_id"]: f for f in doc.get("facts", [])}, render_method_facts_tex(doc, raw)


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    source = binding.load_authorization_source(P["outline"])
    ledger = binding.load_ledger(P["evidence"])
    try:
        non_forecast = non_forecast_keys(ledger.values(), load_non_forecast_experiments(P["config"]))
    except ValueError as exc:
        raise binding.BindingError(str(exc)) from exc
    allowlist = MathAllowlist.load()
    facts, expected_mf_tex = _method_facts_state(P)

    result = GateResult(target=args.target)
    files = list(iter_tex_files(P["sections"]))
    if not files:
        result.add(Finding(
            file="paper/sections", line=0, rule="no_sections", severity="block",
            message="paper/sections/ 下零个 .tex：没有正文就没有可核的数字——"
                    "这不是「没问题」，是没查（用例 13-1）",
        ))
        return result

    gaps: dict[str, Gap] = {}
    root = P["root"]
    mf_used: list[tuple[str, int]] = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        for f in check_file(path, rel, source, ledger, gaps, allowlist=allowlist, facts=facts,
                            non_forecast=non_forecast):
            result.add(f)
        mf_used.extend((rel, r.line) for r in parse_tex_file(path, file=rel).mf_refs)
    if mf_used and expected_mf_tex is not None:
        mf_tex = P["paper"] / "method_facts.tex"
        actual = mf_tex.read_text(encoding="utf-8") if mf_tex.is_file() else None
        if actual != expected_mf_tex:
            file, line = mf_used[0]
            result.add(Finding(
                file="paper/method_facts.tex", line=0, rule="method_facts_tex_stale", severity="block",
                message=("paper/method_facts.tex " + ("不存在" if actual is None else "与 config/method_facts.json 重渲染的结果不符")
                         + f"，而正文用了 \\MF（首处 {file}:{line}）：重跑 build_method_facts_tex.py"),
                extra={"first_use": f"{file}:{line}", "uses": len(mf_used)},
            ))
    for gap in gaps.values():
        result.add_gap(gap)
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="正文数值闸（只读）：裸数字、段落/断言绑定、证据键授权、视图与方向词、非预测键只进 outcome 段",
        prog="check_numbers.py",
    )
