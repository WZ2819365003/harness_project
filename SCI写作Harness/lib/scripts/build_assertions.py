#!/usr/bin/env python3
"""build_assertions.py —— `outline/outline.md` → `outline/assertions.json`（计划 §3.6）。

大纲格式（逐字见计划 §3.6）：

```markdown
# Experiments            <!-- section: experiments -->

<!-- P: exp.p1 -->
段落要点…（正文里的 [C_syn] 是主张锚）  [C_syn]
<!-- A: a1 | claim=C_syn | metric=mape | exp=E_cur | baseline=E_base | keys=k1,k2 | relation=comparison -->
```

字段名映射：`claim`→`claim_id`、`metric`→`metric_id`、`exp`→`experiment_id`、
`baseline`→`baseline_id`、`keys`→`evidence_keys`（逗号分隔）、`relation`、`note`。
没给的字段**不写进 JSON**（schema 的 `dependentRequired` 才管得住「有 baseline 必须有 metric/exp」）。

两个子命令合在一个脚本里，互不干扰：

- 缺省：解析大纲 → 覆写 `outline/assertions.json`（过 `assertions.schema.json`）。
- `--freeze`：把**磁盘上现有的** `assertions.json` 冻结成 `outline/assertions.lock.json`。
  **不重新解析大纲** —— fable 审定时会直接改 `assertions.json`（补授权键、加说明），
  冻结要冻的是审定后的那一份；顺手重新生成会把审定结果冲掉。
  已冻结且摘要一致 → 不重写，记 `warn assertions_already_frozen`
  （重写会换掉 `frozen_at`，文件字节一变 S3 当场 STALE，冻结把自己冻没了）。

摘要口径：**文件字节**的 sha256（与 `build_claim_lock.py` 一致，映射表待裁决点 4）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_assertions.py [--freeze]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from tex_kit import binding  # noqa: E402

SECTION_RE = re.compile(r"<!--\s*section\s*:\s*([^\s|>]+)\s*-->")
PARAGRAPH_RE = re.compile(r"<!--\s*P\s*:\s*([^\s|>]+)\s*-->")
ASSERTION_RE = re.compile(r"<!--\s*A\s*:\s*(.+?)\s*-->")
CLAIM_ANCHOR_RE = re.compile(r"\[([A-Za-z0-9_.\-]+)\]")
HEADING_RE = re.compile(r"^\s*#+\s*(.*?)\s*$")

#: 大纲字段名 → 断言字段名。
FIELD_MAP = {
    "claim": "claim_id",
    "metric": "metric_id",
    "exp": "experiment_id",
    "experiment": "experiment_id",
    "baseline": "baseline_id",
    "keys": "evidence_keys",
    "relation": "relation",
    "note": "note",
}

#: 断言字段的落盘顺序（人要读 diff，顺序稳定才有意义）。
ASSERTION_ORDER = (
    "assertion_id",
    "claim_id",
    "metric_id",
    "experiment_id",
    "baseline_id",
    "evidence_keys",
    "relation",
    "note",
)


class OutlineError(RuntimeError):
    """大纲格式错 → `execution_status=error` → 两目标都 2。"""


@dataclass
class Outline:
    paragraphs: list[dict] = field(default_factory=list)
    section_titles: dict[str, str] = field(default_factory=dict)


def parse_assertion_fields(body: str) -> dict:
    """`a1 | claim=C1 | metric=… | keys=a,b | relation=…` → 断言 dict。"""
    parts = [p.strip() for p in body.split("|")]
    assertion_id = parts[0]
    if not assertion_id or "=" in assertion_id:
        raise OutlineError(f"断言注释的第一段必须是 assertion_id：<!-- A: {body} -->")
    out: dict = {"assertion_id": assertion_id}
    for part in parts[1:]:
        if not part:
            continue
        if "=" not in part:
            raise OutlineError(
                f"断言 {assertion_id} 的字段 {part!r} 不是 `名=值` 形（整条：{body}）"
            )
        name, _, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if name not in FIELD_MAP:
            raise OutlineError(
                f"断言 {assertion_id} 有未知字段 {name!r}；可用：{', '.join(sorted(FIELD_MAP))}"
            )
        target = FIELD_MAP[name]
        if target == "evidence_keys":
            out[target] = [k.strip() for k in value.split(",") if k.strip()]
        elif value:
            out[target] = value
    out.setdefault("evidence_keys", [])
    if "relation" not in out:
        raise OutlineError(
            f"断言 {assertion_id} 没有 relation（value|difference|comparison|trend），"
            f"schema 必填——关系词口径说不清，任务卡就写不出方向词"
        )
    return {k: out[k] for k in ASSERTION_ORDER if k in out}


def parse_outline(text: str) -> Outline:
    """解析大纲。段落正文里的 `[C…]` 是主张锚；正文进 `outline_text`（锚已摘掉）。"""
    outline = Outline()
    section: str | None = None
    current: dict | None = None
    body_lines: list[str] = []
    claims: list[str] = []

    def close() -> None:
        nonlocal current, body_lines, claims
        if current is None:
            return
        current["claims"] = claims
        text_ = "\n".join(line for line in body_lines if line.strip())
        if text_:
            current["outline_text"] = text_
        outline.paragraphs.append(current)
        current, body_lines, claims = None, [], []

    for lineno, raw in enumerate(text.split("\n"), start=1):
        sec = SECTION_RE.search(raw)
        if sec:
            close()
            section = sec.group(1)
            title = HEADING_RE.match(SECTION_RE.sub("", raw))
            outline.section_titles[section] = (title.group(1).strip() if title else "") or section
            continue

        par = PARAGRAPH_RE.search(raw)
        if par:
            close()
            if section is None:
                raise OutlineError(
                    f"第 {lineno} 行的段落 {par.group(1)} 不在任何 section 里："
                    f"先写 `# 标题 <!-- section: <id> -->`"
                )
            current = {
                "paragraph_id": par.group(1),
                "section": section,
                "claims": [],
                "assertions": [],
            }
            continue

        ass = ASSERTION_RE.search(raw)
        if ass:
            if current is None:
                raise OutlineError(
                    f"第 {lineno} 行的断言不在任何段落里：先写 `<!-- P: <paragraph_id> -->`"
                )
            current["assertions"].append(parse_assertion_fields(ass.group(1)))
            continue

        if current is not None and not raw.lstrip().startswith("<!--"):
            for anchor in CLAIM_ANCHOR_RE.findall(raw):
                if anchor not in claims:
                    claims.append(anchor)
            body_lines.append(CLAIM_ANCHOR_RE.sub("", raw).rstrip())

    close()
    if not outline.paragraphs:
        raise OutlineError(
            "大纲里一个段落都没有：至少要有 `# 标题 <!-- section: x -->` + `<!-- P: x.p1 -->`"
        )
    return outline


def build_document(outline: Outline, *, generated_at: str | None = None) -> dict:
    """组装 `assertions.json`。字段顺序与夹具一致。"""
    paragraphs = []
    for p in outline.paragraphs:
        doc = {"paragraph_id": p["paragraph_id"], "section": p["section"], "claims": p["claims"]}
        if "outline_text" in p:
            doc["outline_text"] = p["outline_text"]
        doc["assertions"] = p["assertions"]
        paragraphs.append(doc)
    return {
        "version": 1,
        "generated_at": generated_at or datetime.now().isoformat(timespec="seconds"),
        "paragraphs": paragraphs,
    }


def write_json(path: Path, doc: dict) -> bytes:
    data = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def generate(outline_md: Path, out_path: Path, *, generated_at: str | None = None) -> dict:
    """解析大纲 → 校验 → 写 `assertions.json`，返回文档。"""
    if not outline_md.is_file():
        raise OutlineError(
            f"没有大纲：{outline_md}\n  S3 的输入是人写的 outline.md，脚本不替你编段落"
        )
    doc = build_document(parse_outline(outline_md.read_text(encoding="utf-8")),
                         generated_at=generated_at)
    binding.validate(doc, "assertions.schema.json", what=str(out_path))
    write_json(out_path, doc)
    return doc


def freeze(assertions_path: Path, lock_path: Path, *, by: str = "fable", force: bool = False
           ) -> tuple[bool, str]:
    """冻结磁盘上的 `assertions.json`，返回 `(是否真的写了, sha256)`。"""
    if not assertions_path.is_file():
        raise OutlineError(
            f"没有断言表：{assertions_path}\n  先跑 build_assertions.py（不带 --freeze）生成"
        )
    data = assertions_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    doc = json.loads(data.decode("utf-8"))
    binding.validate(doc, "assertions.schema.json", what=str(assertions_path))

    if lock_path.is_file() and not force:
        try:
            old = json.loads(lock_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            old = {}
        if old.get("sha256") == digest:
            return False, digest

    payload = {
        "sha256": digest,
        "frozen_at": datetime.now().isoformat(timespec="seconds"),
        "frozen_by": by,
        "assertions": doc,
        "note": "S3 审定后冻结。**授权源**：check_numbers 只认这一份，改 assertions.json 必须重新冻结。",
    }
    binding.validate(payload, "assertions.schema.json", pointer="#/$defs/assertions_lock",
                     what=str(lock_path))
    write_json(lock_path, payload)
    return True, digest


def main(args: argparse.Namespace) -> GateResult:
    paths = project_paths()
    outline_dir = paths["outline"]
    assertions_path = outline_dir / "assertions.json"
    lock_path = outline_dir / "assertions.lock.json"
    result = GateResult(target=args.target)

    if args.freeze:
        written, digest = freeze(assertions_path, lock_path, by=args.by, force=args.force)
        if not written:
            result.add(Finding(
                file="outline/assertions.lock.json", line=0,
                rule="assertions_already_frozen", severity="warn",
                message=f"断言表已冻结且摘要一致（{digest[:16]}…），未重写"
                        f"——重写只会换掉 frozen_at，白白让 S3 及下游 STALE",
            ))
        elif not args.json:
            print(f"冻结 {lock_path}（sha256 {digest}）")
        return result

    doc = generate(outline_dir / "outline.md", assertions_path)
    if not args.json:
        n_a = sum(len(p["assertions"]) for p in doc["paragraphs"])
        print(f"写出 {assertions_path}：{len(doc['paragraphs'])} 段 / {n_a} 条断言")
        if lock_path.is_file():
            print("  注意：已存在 assertions.lock.json —— 改了断言表要重跑 --freeze，"
                  "否则 check_outline 报 assertions_changed_after_freeze")
    return result


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--freeze", action="store_true",
                   help="把磁盘上现有的 assertions.json 冻结成 assertions.lock.json（**授权源**），不重新解析大纲")
    p.add_argument("--force", action="store_true",
                   help="与 --freeze 连用：即使已冻结且摘要一致也重写（会换掉 frozen_at）")
    p.add_argument("--by", default="fable", help="冻结人/角色，写进 frozen_by（缺省 fable）")


_add_arguments = add_arguments


if __name__ == "__main__":
    run_gate_main(
        main,
        description="解析 outline/outline.md 生成断言表；--freeze 冻结成授权源 assertions.lock.json",
        prog="build_assertions.py",
        add_arguments=add_arguments,
    )
