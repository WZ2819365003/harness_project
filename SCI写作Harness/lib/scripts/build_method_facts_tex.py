#!/usr/bin/env python3
"""build_method_facts_tex.py —— 从 `config/method_facts.json` 生成 `paper/method_facts.tex`（`\\MF` 宏；计划 §15-3）。

设计稿 §3.2「合法数字分型」：实验参数与配置（超参、窗口长度、裁剪界……）不进结果台账，
单一真源是方法事实表。正文要写这类数字，只能写 `\\MF{fact_id}`：

```tex
The learning rate is \\MF{t1.lgb.learning_rate}.        % → 0.025
$|\\delta| \\le \\MF{t1.baseline.sf_window_days}$            % 数学环境里同样可用
```

**键与值的来源**（与任务卡「`facts[].{key,value,unit}`」的对应）：现行 `method_facts.schema.json` 的条目是
`{fact_id, category, name, value?, unit?, …}` 且 `additionalProperties: false`（不能加 `key` 字段），
所以宏键 = `fact_id`，宏值 = `value`（字符串原样）；`unit` 不进宏（单位由正文写出，`\\MF` 只输出数）。

只给 `value` 是**数值字面量**（`-1.20`、`0.025`、`28`、`1e-3`）的事实生成宏；公式、区间、文字说明类
（`log(y / b)`、`z clipped to [-1.20, 1.20]`）不生成，在文件末尾注释里列出——要在正文里用其中的数，
就把它拆成原子事实（一条一个数）登记进事实表。`check_numbers` 对 `\\MF{键}`：键不存在 → `unknown_fact_key`，
值不是数 → `fact_value_not_numeric`，本文件与事实表不符 → `method_facts_tex_stale`（都 block）。

输出**确定性**（无时间戳，按 `fact_id` 排序）：`check_numbers` 用同一个 `render_method_facts_tex()` 重渲染逐字比对。
事实表不过 `method_facts.schema.json` 或 `fact_id` 重复 → 执行错误（退 2，一字不写）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_method_facts_tex.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from core.store import atomic_write_text  # noqa: E402

__all__ = ["NUMERIC_VALUE_RE", "is_numeric_value", "load_facts", "render_method_facts_tex", "main"]

#: 可以进 `\MF` 宏的值：十进制数字面量（可带符号、小数、科学计数）。
NUMERIC_VALUE_RE = re.compile(r"^[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?$")

PREAMBLE = r"""\makeatletter
\newcommand{\MF}[1]{\@ifundefined{MF@#1}{\PackageError{method_facts}{Unknown method fact #1}{}}{\@nameuse{MF@#1}}}
\newcommand{\MFdef}[2]{\expandafter\def\csname MF@#1\endcsname{#2}}
\makeatother"""


class MethodFactsError(ValueError):
    pass


def is_numeric_value(value: Any) -> bool:
    return isinstance(value, str) and bool(NUMERIC_VALUE_RE.match(value.strip()))


def load_facts(config_dir: Path) -> tuple[dict[str, Any], bytes] | None:
    """读 `config/method_facts.json` → `(文档, 文件字节)`；文件不存在 → None。不合法 → `MethodFactsError`。"""
    path = Path(config_dir) / "method_facts.json"
    if not path.is_file():
        return None
    raw = path.read_bytes()
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MethodFactsError(f"config/method_facts.json 不是合法 JSON：{exc}") from exc
    from tex_kit.binding import BindingError, validate

    try:
        validate(doc, "method_facts.schema.json", what="config/method_facts.json")
    except BindingError as exc:
        raise MethodFactsError(str(exc)) from exc
    seen: set[str] = set()
    for f in doc.get("facts", []):
        if f["fact_id"] in seen:
            raise MethodFactsError(f"config/method_facts.json 里 fact_id {f['fact_id']!r} 重复")
        seen.add(f["fact_id"])
    return doc, raw


def _comment(s: str) -> str:
    return " ".join(str(s).split())


def render_method_facts_tex(doc: dict[str, Any], raw: bytes) -> str:
    """事实表 → `paper/method_facts.tex` 全文（确定性）。"""
    facts = sorted(doc.get("facts", []), key=lambda f: f["fact_id"])
    numeric = [f for f in facts if is_numeric_value(f.get("value"))]
    other = [f["fact_id"] for f in facts if not is_numeric_value(f.get("value"))]
    lines = [
        "% 本文件由 lib/scripts/build_method_facts_tex.py 从 config/method_facts.json 生成——**请勿手改**。",
        "% 正文里的参数类数字（超参、窗口、裁剪界……）只能以 \\MF{fact_id} 出现（设计稿 §3.2「合法数字分型」）；",
        "% 结果类数字仍只能走 \\EV。check_numbers 用同一渲染规则逐字比对本文件（method_facts_tex_stale）。",
        f"% 事实表指纹：{hashlib.sha256(raw).hexdigest()[:16]}…（config/method_facts.json 的文件字节 sha256）",
        "%",
        PREAMBLE,
    ]
    for f in numeric:
        unit = f" [{_comment(f['unit'])}]" if f.get("unit") else ""
        lines.append(f"% {f['fact_id']}（{f['category']}）{_comment(f['name'])}{unit}")
        lines.append(f"\\MFdef{{{f['fact_id']}}}{{{f['value'].strip()}}}")
    lines.append("% 非数值事实（不生成 \\MF 宏；要在正文用其中的数，拆成原子事实登记）："
                 + ("、".join(other) if other else "（无）"))
    return "\n".join(lines) + "\n"


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    loaded = load_facts(P["config"])
    if loaded is None:
        raise MethodFactsError("没有 config/method_facts.json（方法事实表是 \\MF 宏的单一真源）")
    doc, raw = loaded
    text = render_method_facts_tex(doc, raw)
    out = P["paper"] / "method_facts.tex"
    atomic_write_text(out, text)
    if not args.json:
        n = sum(1 for f in doc.get("facts", []) if is_numeric_value(f.get("value")))
        print(f"写出 {out.relative_to(P['root']).as_posix()}：{n} 个 \\MF 宏"
              f"（事实共 {len(doc.get('facts', []))} 条，非数值的不生成宏）")
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="从 config/method_facts.json 生成 paper/method_facts.tex（\\MF{fact_id} 方法事实宏）",
        prog="build_method_facts_tex.py",
    )
