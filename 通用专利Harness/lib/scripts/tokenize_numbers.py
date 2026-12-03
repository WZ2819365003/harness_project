#!/usr/bin/env python3
"""迁移工具：把旧成稿改成源稿——正文数字换成 `{{键}}` 数据引用。

**背景**：共享算例数据层（见 config/算例结果.json）落地前写的旧成稿，数字是手填在
草稿/NN_*.md 正文里的；启用数据层之后，唯一数据源变成 config/算例结果.json，正文
应改写成 `{{键}}` 占位符，由 resolve_data_refs.py 统一回填（见该脚本与
build_fact_sheet.py）。本脚本做的是"改写"这一步的自动化：扫描旧成稿，把与算例结果
里**唯一**一个量的显示值逐字相等的数字，替换成对应的 `{{键}}`。

**匹配规则**：
- 数字词元：要求左右边界都不是 ASCII 字母/数字/小数点，避免"0.97"命中在"0.9700"
  内部（贪婪匹配整段数字，"0.9700"本就会被当成一整个词元，不会被切成"0.97"+"00"）；
  词元本身不含正负号（`-` `+` `−` 前导符号），符号原地留在词元外——这样文中"-0.97"
  会被拆成字面的"-"加词元"0.97"，反过来算例结果里带负号的显示值在建索引时也去掉
  前导符号，两边口径一致（见 §0 最下方"本次落地时对规格的取舍"）。
- 数字词元允许带一个紧跟的百分号（如"22.6%"整体命中），因为声明值常见"22.6%"这类
  已格式化的字符串。
- 只在"常量""派生""声明""文本"四类量里建立"显示值 → 键列表"的索引；"文本"类没有
  数值格式，直接用其字符串"值"入索引（例如某个量把日期、档位名登记成文本，正文里
  写的恰好是这串文本时也能命中）。
- 跳过（原样保留、不参与扫描）：
    * `[TABLE: 名]` 标记行，以及其后**连续**以 `|` 开头的表格行（直到第一行不是
      `|` 开头为止）——这些数字由事实表管，不归本工具管；
    * 以 `[FORMULA:` 开头的整行（行间公式）；
    * 以 `[IMAGE` `[IMAGE_ASSET` `[FIGURE` 开头的整行（图片/配图落位标记）；
    * 标题行（以 `#` 开头）；
    * 行内数学 `$…$` 区间内部（不论该行是否已被上面几条跳过）；
    * 已经是 `{{…}}` 占位符的区间（避免重复处理导致嵌套/双重替换，保证幂等）。
- 同一显示值命中多个量（歧义）：按 `--prefer 前缀`（可重复，按给出的先后顺序试）
  消歧——某个前缀下**恰好**筛出一个候选键就采用它；所有前缀都筛不出唯一候选，仍算
  歧义，计入报告、原文不改动。

**两种模式**：
- `--report`（默认）：只打印每个文件的替换数、歧义清单（连候选键）、未匹配任何量
  的数字清单，不写任何文件。
- `--write`：把替换结果写到 `草稿/源/<同名文件>`（自动建目录），**绝不**改动
  `草稿/NN_*.md` 本身——旧成稿保留原样，新的"源稿"落在 源/ 下，后续改走
  resolve_data_refs.py 的 `草稿/源/ → 草稿/` 单向管线。

用法：
    python3 lib/scripts/tokenize_numbers.py                       # 报告 草稿/01_*.md ~ 07_*.md
    python3 lib/scripts/tokenize_numbers.py --write                # 写到 草稿/源/
    python3 lib/scripts/tokenize_numbers.py 草稿/06_实施例.md --prefer eff. --prefer fus.
    python3 lib/scripts/tokenize_numbers.py --keys-only fus. --write

退出码：正常跑完（哪怕有歧义/未匹配）为 0；缺输入、输入不合法、找不到草稿文件为 1；
没有 `config/算例结果.json`（项目未启用算例模型）视为 no-op，打印说明后返回 0。

本次落地时对规格的取舍（规格未逐字写明、按上下文推断的地方）：
1. 「前导符号留在词元外」——同时应用到"从正文里摘词元"与"从算例结果建索引"两侧：
   建索引时把显示值的前导 `- + −` 去掉再入表，使正负号在两侧口径一致（否则带负号
   的显示值永远命中不上正文里"符号+数字"的写法）。
2. 缺 `config/算例结果.json` 视为 no-op（参照 §4 `check_example_model.py` 对缺
   `算例模型.json` 的处理精神），而不是报错——本工具是迁移工具，旧项目/未启用数据层
   的项目跑它应当什么都不做，而不是被当成"配置缺失"拦下来。
3. 跳过既有 `{{…}}` 占位符区间——规格没有明写，但为了本工具可重复执行（先 --report
   看一遍、改完 --prefer 再跑）而不产生嵌套占位符，这一条是必须的防御。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402

RESULT_NAME = "算例结果.json"
_QUANT_TYPES = ("常量", "派生", "声明", "文本")
_SIGN_CHARS = ("-", "+", "−")  # 半角负号/正号、数学减号 U+2212

_DEFAULT_FILE_RE = re.compile(r"^0[1-7]_.*\.md$")

_TABLE_MARK_RE = re.compile(r"^\[TABLE\b")
_FORMULA_MARK_RE = re.compile(r"^\[FORMULA\s*[:：]")
_IMAGE_MARK_RE = re.compile(r"^\[(?:IMAGE_ASSET|IMAGE|FIGURE)\b")
_HEADING_RE = re.compile(r"^#")
_TABLE_ROW_RE = re.compile(r"^\|")

_MATH_SPAN_RE = re.compile(r"\$[^$\n]*\$")
_PLACEHOLDER_SPAN_RE = re.compile(r"\{\{[^{}\n]*\}\}")

# 数字词元：左右都不能挨着 ASCII 字母/数字/小数点；不含前导符号；允许紧跟一个 %。
_NUM_RE = re.compile(r"(?<![0-9A-Za-z.])\d+(?:\.\d+)?%?(?![0-9A-Za-z.])")
# 时刻 HH:MM 里的数字不是量；≤3 位的纯整数（序号、天数、小时）默认也不碰——
# 它们与登记量的数值撞车概率极高（20 既是收缩系数也是第 20 天），改了就是错
_TIME_BEFORE_RE = re.compile(r"\d:$")
_TIME_AFTER_RE = re.compile(r"^:\d")
ALLOW_SMALL_INTS = False


# ─────────────────────────── 索引：显示值 → 键列表 ───────────────────────────

def _strip_sign(s: str) -> str:
    while s[:1] in _SIGN_CHARS:
        s = s[1:]
    return s


def _display_text(entry: dict) -> str | None:
    """按量的类型取"用于匹配正文的字符串"：文本类用"值"，其余优先用"显示"。"""
    typ = entry.get("类型")
    if typ == "文本":
        raw = entry.get("值")
    else:
        raw = entry.get("显示")
        if raw is None:
            raw = entry.get("值")
    if raw is None:
        return None
    s = str(raw).strip().replace("−", "-")
    if not s:
        return None
    return s or None


def build_value_map(result: dict, keys_only: str | None = None) -> dict[str, list[str]]:
    """算例结果.json 的"量" → {显示值: [键, ...]}；只收 常量/派生/声明/文本 四类。"""
    quantities = result.get("量") or {}
    value_map: dict[str, list[str]] = {}
    for key, entry in quantities.items():
        if not isinstance(entry, dict):
            continue
        if keys_only and not key.startswith(keys_only):
            continue
        if entry.get("类型") not in _QUANT_TYPES:
            continue
        disp = _display_text(entry)
        if disp is None:
            continue
        value_map.setdefault(disp, []).append(key)
    return value_map


def _resolve_ambiguous(keys: list[str], prefer: list[str]) -> str | None:
    for p in prefer:
        matched = [k for k in keys if k.startswith(p)]
        if len(matched) == 1:
            return matched[0]
    return None


# ─────────────────────────── 跳过整行的判定 ───────────────────────────

def _skip_flags(lines: list[str]) -> list[bool]:
    """逐行判定是否整行跳过（原样保留、不进入数字扫描）。"""
    flags = []
    in_table_block = False
    for line in lines:
        s = line.lstrip()
        if in_table_block:
            if _TABLE_ROW_RE.match(s):
                flags.append(True)
                continue
            in_table_block = False  # 表格块在本行之前已经结束
        if _TABLE_MARK_RE.match(s):
            in_table_block = True
            flags.append(True)
            continue
        if _FORMULA_MARK_RE.match(s) or _IMAGE_MARK_RE.match(s) or _HEADING_RE.match(s):
            flags.append(True)
            continue
        flags.append(False)
    return flags


# ─────────────────────────── 逐行替换 ───────────────────────────

class _FileReport:
    def __init__(self) -> None:
        self.replaced = 0
        self.ambiguous: list[tuple[int, str, list[str]]] = []   # (行号, 词元, 候选键)
        self.unmatched: list[tuple[int, str]] = []               # (行号, 词元)
        self.near: list[tuple[int, str, str, str, bool]] = []     # (行号, 词元, 近邻显示值, 键, 是否已替换)


def _protected_spans(line: str) -> list[tuple[int, int]]:
    spans = [(m.start(), m.end()) for m in _MATH_SPAN_RE.finditer(line)]
    spans += [(m.start(), m.end()) for m in _PLACEHOLDER_SPAN_RE.finditer(line)]
    return spans


def _in_span(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= pos < b for a, b in spans)


NEAR_FIX = False


def _near_candidates(token: str, value_map: dict[str, list[str]], prefer: list[str]):
    """同小数位、末位 ±1 的显示值若只指向一个量（或经 --prefer 消歧为一个），返回 (显示值, 键)。"""
    import decimal
    body = token.rstrip("%")
    if "." not in body:
        return None
    pct = "%" if token.endswith("%") else ""
    sign = body[0] if body[:1] in "+-" else ""
    digits = body[len(sign):]
    nd = len(digits.split(".")[1])
    if len(digits.replace(".", "").lstrip("0")) < 3:
        return None            # 有效数字不足 3 位（0.6、3.9）：末位差 1 就是另一个量，不当近邻
    step = decimal.Decimal(1).scaleb(-nd)
    try:
        v = decimal.Decimal(body)
    except decimal.InvalidOperation:
        return None
    hits = []
    for nb in (v - step, v + step):
        disp = f"{nb:.{nd}f}"
        if sign == "+" and not disp.startswith("-"):
            disp = "+" + disp
        disp += pct
        for k in value_map.get(disp, []):
            hits.append((disp, k))
    if not hits:
        return None
    keys = sorted({k for _, k in hits})
    key = keys[0] if len(keys) == 1 else _resolve_ambiguous(keys, prefer)
    if key is None:
        return None
    return next(d for d, k in hits if k == key), key


def process_line(line: str, value_map: dict[str, list[str]], prefer: list[str],
                  rep: _FileReport, lineno: int) -> str:
    spans = _protected_spans(line)
    out: list[str] = []
    last = 0
    for m in _NUM_RE.finditer(line):
        if _in_span(m.start(), spans):
            continue
        token = m.group(0)
        if _TIME_AFTER_RE.match(line[m.end():m.end() + 2]) or _TIME_BEFORE_RE.search(line[max(0, m.start() - 2):m.start()]):
            continue
        if token.isdigit() and len(token) <= 3 and not ALLOW_SMALL_INTS:
            continue
        # 带符号量只能命中「符号+数字」且符号前不是数字/右括号（否则那是二元减号，如 1−0.0038）
        start = m.start(); lookup = token
        if start > 0 and line[start - 1] in _SIGN_CHARS and (start < 2 or not (line[start - 2].isdigit() or line[start - 2] in ")）]")):
            signed = ("-" if line[start - 1] in ("-", "−") else "+") + token
            if value_map.get(signed):
                lookup = signed; start = start - 1
        keys = value_map.get(lookup)
        if not keys:
            # 末位差 1 的近邻命中：多半是模型重算后正文残留的旧值（如 0.8044 vs 0.8045）——
            # 这种数静默留在正文里，表格却已随引擎更新，读者一对就是图文不一。
            near = _near_candidates(lookup, value_map, prefer)
            if near:
                disp, key = near
                if NEAR_FIX:
                    rep.near.append((lineno, token, disp, key, True))
                    out.append(line[last:start]); out.append("{{%s}}" % key); last = m.end()
                    rep.replaced += 1
                    continue
                rep.near.append((lineno, token, disp, key, False))
            rep.unmatched.append((lineno, token))
            continue
        if len(keys) == 1:
            key = keys[0]
        else:
            key = _resolve_ambiguous(keys, prefer)
            if key is None:
                rep.ambiguous.append((lineno, token, keys))
                continue
        out.append(line[last:start])
        out.append("{{%s}}" % key)
        last = m.end()
        rep.replaced += 1
    out.append(line[last:])
    return "".join(out)


def tokenize_text(text: str, value_map: dict[str, list[str]], prefer: list[str]) -> tuple[str, _FileReport]:
    rep = _FileReport()
    lines = text.splitlines(keepends=True)
    skip = _skip_flags(lines)
    out_lines = []
    for i, (line, sk) in enumerate(zip(lines, skip), start=1):
        out_lines.append(line if sk else process_line(line, value_map, prefer, rep, i))
    return "".join(out_lines), rep


# ─────────────────────────── 文件发现 ───────────────────────────

def default_files() -> list[Path]:
    draft_dir = load_config.DATA_ROOT / "草稿"
    if not draft_dir.exists():
        return []
    return sorted(p for p in draft_dir.iterdir() if p.is_file() and _DEFAULT_FILE_RE.match(p.name))


# ─────────────────────────── CLI ───────────────────────────

def _print_report(path: Path, rep: _FileReport) -> None:
    print(f"文件 {path}：替换 {rep.replaced} 处")
    if rep.ambiguous:
        print("  歧义未替换（用 --prefer 前缀 消歧，或 --keys-only 前缀 缩小范围）：")
        for lineno, token, keys in rep.ambiguous:
            print(f"    第{lineno}行 {token} → 候选：{', '.join(keys)}")
    if rep.near:
        done = sum(1 for x in rep.near if x[4])
        print(f"  末位差 1 的近邻命中（疑似重算后残留的旧值）{len(rep.near)} 处，已替换 {done} 处"
              f"{'' if done == len(rep.near) else '——加 --fix-near 一并换成引用'}：")
        for ln, tok, disp, key, ok in rep.near[:30]:
            print(f"    第{ln}行 {tok} ≈ {disp} → {{{{{key}}}}}{'（已替换）' if ok else ''}")
    if rep.unmatched:
        uniq = sorted({t for _, t in rep.unmatched})
        print(f"  未匹配任何量（{len(rep.unmatched)} 处、{len(uniq)} 个不同数值；"
              f"可能是无关数字，或算例模型未覆盖）：")
        shown = rep.unmatched[:30]
        for lineno, token in shown:
            print(f"    第{lineno}行 {token}")
        if len(rep.unmatched) > len(shown):
            print(f"    ……以及另外 {len(rep.unmatched) - len(shown)} 处")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="tokenize_numbers.py",
        description="迁移工具：把旧成稿正文里与算例结果唯一量相等的数字改写为 {{键}}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("files", nargs="*",
                         help="要处理的草稿文件；缺省为 草稿/01_*.md ~ 草稿/07_*.md")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--report", action="store_true",
                       help="只报告，不写文件（默认模式）")
    mode.add_argument("--write", action="store_true",
                       help="把替换结果写到 草稿/源/<同名文件>；从不改动 草稿/NN_*.md 本身")
    parser.add_argument("--prefer", action="append", default=[], metavar="前缀",
                         help="显示值命中多个量时按给定前缀消歧；可重复，按先后顺序试，"
                              "某前缀下恰好筛出一个候选键即采用")
    parser.add_argument("--keys-only", default=None, metavar="前缀",
                         help="只用该前缀开头的量参与匹配，其余量视为不存在")
    parser.add_argument("--fix-near", action="store_true", help="末位差 1 且唯一指向一个量的数，也换成该量的引用（疑似重算后残留的旧值）")
    parser.add_argument("--allow-small-ints", action="store_true", help="也替换 ≤3 位的纯整数（默认跳过：序号/天数/时刻极易与登记量撞车）")
    args = parser.parse_args(argv)
    global ALLOW_SMALL_INTS, NEAR_FIX
    ALLOW_SMALL_INTS = bool(args.allow_small_ints)
    NEAR_FIX = bool(args.fix_near)

    result_path = load_config.CONFIG_DIR / RESULT_NAME
    if not result_path.exists():
        print("本项目未启用算例模型（缺 config/算例结果.json），无事可做。")
        print("  若要启用：先建 config/算例模型.json，再跑 example_engine.py --run 生成算例结果。")
        return 0

    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"❌ 读取/解析 {result_path} 失败：{e}")
        return 1

    value_map = build_value_map(result, args.keys_only)
    if not value_map:
        if args.keys_only:
            print(f"❌ 算例结果.json 里没有以「{args.keys_only}」为前缀、"
                  f"类型属于 {'/'.join(_QUANT_TYPES)} 的量")
            print("  检查 --keys-only 前缀是否写对，或换个前缀再试")
        else:
            print("❌ 算例结果.json 的「量」里没有任何 常量/派生/声明/文本 条目可供匹配")
            print("  先跑 example_engine.py --run 生成/刷新算例结果")
        return 1

    if args.files:
        files = [Path(f) for f in args.files]
        missing = [f for f in files if not f.exists()]
        if missing:
            print("❌ 找不到以下草稿文件：")
            for f in missing:
                print(f"  - {f}")
            return 1
    else:
        files = default_files()
        if not files:
            draft_dir = load_config.DATA_ROOT / "草稿"
            print(f"❌ 找不到草稿文件：{draft_dir}/01_*.md ~ 07_*.md 一个都没有")
            print("  用位置参数显式指定要处理的文件，或先确认 草稿/ 目录与命名（NN_*.md，NN=01~07）")
            return 1

    write_mode = bool(args.write)
    source_dir = load_config.DATA_ROOT / "草稿" / "源"

    total_replaced = total_ambiguous = total_unmatched = 0
    had_error = False

    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            print(f"❌ 读取失败 {path}：{e}")
            had_error = True
            continue

        new_text, rep = tokenize_text(text, value_map, args.prefer)
        _print_report(path, rep)
        total_replaced += rep.replaced
        total_ambiguous += len(rep.ambiguous)
        total_unmatched += len(rep.unmatched)

        if write_mode:
            source_dir.mkdir(parents=True, exist_ok=True)
            out_path = source_dir / path.name
            out_path.write_text(new_text, encoding="utf-8")
            print(f"  已写入 {out_path}")

    tail = "（已写入 草稿/源/）" if write_mode else "（--report 模式，未写文件；确认无误后加 --write 落盘）"
    print(f"合计：{len(files)} 个文件，替换 {total_replaced} 处，"
          f"歧义 {total_ambiguous} 处，未匹配 {total_unmatched} 处 {tail}")

    return 1 if had_error else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
