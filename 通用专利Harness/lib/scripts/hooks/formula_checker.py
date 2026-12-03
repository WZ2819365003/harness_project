#!/usr/bin/env python3
"""公式审查钩子：挂在「公式/算法生成」与「图表生成」之间。

## 为什么要在这个位置

十二道闸里已经有一道 `check_formula_sanity.py`，它查的是**内容层**的错——
量纲不可乘、符号未定义、一符两定义。那道闸假定 LaTeX 本身是完整的。

本钩子查的是**语法层**：LaTeX 命令还完不完整、分段函数闭没闭合、分支覆不覆盖。
这一类错在阶段出口查太晚——生图与装配都会拿着坏公式先跑一轮，等终审发现，
九张图与一份 docx 已经白出。所以挂成阶段之间的钩子，不放行就不进下一阶段。

## 语法残骸的根因（这是本钩子存在的直接原因）

用户在交付的十份稿里逐一手改过 `begincases`、`mathopargmin`、`lvertE(\\pi)rvert`、
`varnothing` 这类残骸。它们不是生成模型写错的，是**写入路径**吃掉了反斜杠：

    Python 非 raw 字符串   "\\begin{cases}"  →  '\\x08egin{cases}'   （\\b = 退格）
                          "\\varnothing"    →  '\\x0barnothing'     （\\v = 垂直制表）
                          "\\arg\\min"      →  '\\x07rg\\min'       （\\a = 响铃）

控制字符不可见，一路带到 Word 被吞掉，就成了肉眼可见的 `begincases`。
因为 `\\b \\v \\a \\f \\n \\r \\t` 到控制字符的映射是**双射**，这一类残骸的
修复是可证明唯一的，因而允许自动修复；其余各类一律只报告。

## 四类检查

  latex_syntax        环境配对、\\left/\\right 配对、\\lvert/\\rvert 配对、花括号平衡、
                      控制字符残骸、裸命令残骸、\\operatorname 格式
  piecewise_logic     \\begin{cases} 分支是否覆盖全部情况、条件是否重复、有无兜底分支
  symbol_consistency  委托给 check_formula_sanity（不重复实现）
  dimension           委托给 check_formula_sanity（不重复实现）

## 自动修复的边界

**只修语法残骸，一律不碰技术含义。** 具体地：

  可自动修复：控制字符残骸、裸命令残骸、缺失的 \\end{...}
  只报告不改：\\left/\\right 不配对（补在哪端有歧义）、分段函数缺分支
              （补「否则」会改变数学含义）、符号与量纲的一切问题

用户已经人工改过的内容不会被动到——自动修复按**具体残骸模式**定位替换，
不是整式重写；模式不命中就什么都不做。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hooks import Finding, Hook  # noqa: E402

FORMULA_RE = re.compile(r"^\[FORMULA\s*[:：]\s*(.+)\]\s*$")
INLINE_RE = re.compile(r"\$([^$\n]+)\$")

# ── 控制字符 → 它原本所属的转义字母。Python 的 str 转义表，双射。
CTRL_TO_LETTER = {
    "\x07": "a", "\x08": "b", "\x0c": "f",
    "\n": "n", "\r": "r", "\t": "t", "\x0b": "v",
}

# ── 反斜杠被吃掉之后、控制字符也已被剥掉时剩下的裸残骸。
#    键是残骸正则，值是 (正确写法, 人读的说明)。
#    只收**在 LaTeX 里几乎不可能作为普通标识符出现**的串，避免误伤：
#    `begin{`、`operatorname`、`varnothing` 这些不会是变量名。
BARE_WRECKS: list[tuple[str, str, str]] = [
    (r"(?<![\\A-Za-z])begincases", r"\\begin{cases}", "`\\begin{cases}` 丢了反斜杠且花括号一并塌陷"),
    (r"(?<![\\A-Za-z])endcases", r"\\end{cases}", "`\\end{cases}` 丢了反斜杠且花括号一并塌陷"),
    (r"(?<![\\A-Za-z])begin\{", r"\\begin{", "`\\begin{` 丢了反斜杠"),
    (r"(?<![\\A-Za-z])end\{", r"\\end{", "`\\end{` 丢了反斜杠"),
    (r"(?<![\\A-Za-z])operatorname\{", r"\\operatorname{", "`\\operatorname{` 丢了反斜杠"),
    (r"(?<![\\A-Za-z])varnothing", r"\\varnothing", "`\\varnothing` 丢了反斜杠"),
    (r"(?<![\\A-Za-z])arnothing", r"\\varnothing", "`\\varnothing` 被 `\\v` 吃成 `arnothing`"),
    (r"(?<![\\A-Za-z])lvert", r"\\lvert", "`\\lvert` 丢了反斜杠"),
    (r"(?<![\\A-Za-z])rvert", r"\\rvert", "`\\rvert` 丢了反斜杠"),
    (r"(?<![\\A-Za-z])mathopargmin", r"\\operatorname*{arg\\,min}", "`\\mathop{\\arg\\min}` 整体塌陷"),
    (r"(?<![\\A-Za-z])mathopargmax", r"\\operatorname*{arg\\,max}", "`\\mathop{\\arg\\max}` 整体塌陷"),
    (r"(?<![\\A-Za-z])argmin(?![a-z])", r"\\arg\\min", "`\\arg\\min` 丢了反斜杠并粘连"),
    (r"(?<![\\A-Za-z])argmax(?![a-z])", r"\\arg\\max", "`\\arg\\max` 丢了反斜杠并粘连"),
]

# 成对的定界命令
PAIRED = [(r"\\left(?![a-zA-Z])", r"\\right(?![a-zA-Z])", r"\left", r"\right"),
          (r"\\lvert", r"\\rvert", r"\lvert", r"\rvert"),
          (r"\\lVert", r"\\rVert", r"\lVert", r"\rVert")]

# 兜底分支的写法。词表按**实测误报**扩过一轮：最早只收「其它/其他/否则」，
# 结果把两份已交付稿里写「其余」的正确分段函数判成缺覆盖——误报会让钩子被绕过去，
# 比漏报更伤。凡是中文里表达「剩下的情形」的常用写法都要收。
FALLBACK_RE = re.compile(
    r"其[它他余]|余下|剩余情形|以上均不|均不满足|否则|otherwise|else|default")

# 互补关系的成对算符：两个**单一条件**的分支分别用这两个算符、且操作数相同时，
# 二者恰好穷尽全部情形，不必再要兜底分支。
COMPLEMENT_PAIRS = [(r"\\in(?![a-zA-Z])", r"\\notin(?![a-zA-Z])"),
                    (r"∈", r"∉"),
                    (r"(?<![<>!\\])=(?!=)", r"\\neq(?![a-zA-Z])|≠|\\ne(?![a-zA-Z])")]

# 条件里出现这些即为复合条件——复合条件不能与另一条单一条件构成互补对。
CONJ_RE = re.compile(r"\\wedge|\\land|∧|且|\\cap|,|，|\\;")


# ────────────────────────────────────────────────────────────── 采集
def iter_formulas(path: Path):
    """产出 (行号, 公式体, 是否行间)。行内与行间都要查——残骸两边都出现过。

    🔥 这里**不能用 `str.splitlines()`**：它会在 `\\x0b`（垂直制表）、`\\x0c`（换页）、
    `\\x1c`~`\\x1e` 处也断行，而这几个恰恰是本钩子要找的残骸本身——用它切行等于
    在检查之前先把证据切碎。实测 `\\varnothing` 被 `\\v` 吃掉后整条公式被切成两半，
    `[FORMULA: ...]` 正则匹配不上，残骸静默漏检。只按 `\\n` 切。
    """
    for i, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        m = FORMULA_RE.match(line.strip())
        if m:
            yield i, m.group(1), True
            continue
        for im in INLINE_RE.finditer(line):
            yield i, im.group(1), False


# ────────────────────────────────────────────────── (1) LaTeX 语法完整性
def _ctrl_wrecks(src: str) -> list[tuple[str, str, str]]:
    """控制字符残骸 → [(原样, 修好, 说明)]。这一类修复可证明唯一。"""
    out = []
    for ch, letter in CTRL_TO_LETTER.items():
        if ch in ("\n",):          # 行间公式里换行是正常的，不算残骸
            continue
        for m in re.finditer(re.escape(ch) + r"([A-Za-z]*)", src):
            tail = m.group(1)
            out.append((m.group(0), "\\" + letter + tail,
                        "控制字符 %r 是 `\\%s` 被 Python 非 raw 字符串吃掉留下的" % (ch, letter)))
    return out


def check_latex_syntax(loc: str, src: str) -> list[Finding]:
    out: list[Finding] = []

    # a) 控制字符残骸——可自动修复
    for raw, fixed, why in _ctrl_wrecks(src):
        out.append(Finding(loc, src, "latex_syntax",
                           why,
                           "把 %r 还原为 %r；并把产生它的写入代码改成 raw 字符串（r\"...\"）" % (raw, fixed),
                           True, src.replace(raw, fixed)))

    # b) 裸残骸——可自动修复
    for rx, right, why in BARE_WRECKS:
        if re.search(rx, src):
            fixed = re.sub(rx, right, src)
            out.append(Finding(loc, src, "latex_syntax", why,
                               "改写为 `%s`" % right.replace("\\\\", "\\"), True, fixed))

    # c) \begin / \end 环境配对
    begins = re.findall(r"\\begin\s*\{([a-zA-Z*]+)\}", src)
    ends = re.findall(r"\\end\s*\{([a-zA-Z*]+)\}", src)
    for env in set(begins) | set(ends):
        nb, ne = begins.count(env), ends.count(env)
        if nb > ne:
            out.append(Finding(loc, src, "latex_syntax",
                               "`\\begin{%s}` 出现 %d 次而 `\\end{%s}` 只有 %d 次，环境未闭合" % (env, nb, env, ne),
                               "在公式末尾补 `\\end{%s}`" % env,
                               True, src.rstrip() + " \\end{%s}" % env))
        elif ne > nb:
            out.append(Finding(loc, src, "latex_syntax",
                               "`\\end{%s}` 出现 %d 次而 `\\begin{%s}` 只有 %d 次，缺开始标记" % (env, ne, env, nb),
                               "补 `\\begin{%s}`；补在哪一段有歧义，请人工确认" % env, False))

    # d) 成对定界命令
    for lrx, rrx, lname, rname in PAIRED:
        nl, nr = len(re.findall(lrx, src)), len(re.findall(rrx, src))
        if nl != nr:
            out.append(Finding(loc, src, "latex_syntax",
                               "`%s` %d 个与 `%s` %d 个不配对" % (lname, nl, rname, nr),
                               "补齐缺失的一侧；补在哪个位置有歧义，请人工确认", False))

    # e) 花括号平衡（不计被转义的 \{ \}）
    bare = re.sub(r"\\[{}]", "", src)
    if bare.count("{") != bare.count("}"):
        out.append(Finding(loc, src, "latex_syntax",
                           "花括号不平衡：`{` %d 个、`}` %d 个" % (bare.count("{"), bare.count("}")),
                           "补齐缺失的花括号；补在哪一层有歧义，请人工确认", False))

    # f) \operatorname 后必须跟花括号
    for m in re.finditer(r"\\operatorname\*?(?!\s*\{)", src):
        out.append(Finding(loc, src, "latex_syntax",
                           "`\\operatorname` 后未接 `{`，该命令必须带花括号参数",
                           "写成 `\\operatorname{名称}`（取极值算符用 `\\operatorname*{arg\\,min}`）", False))
    return out


# ─────────────────────────────────────────────── (2) 分段函数逻辑
def _cases_bodies(src: str) -> list[str]:
    return re.findall(r"\\begin\s*\{cases\}(.*?)\\end\s*\{cases\}", src, re.S)


def check_piecewise(loc: str, src: str) -> list[Finding]:
    out: list[Finding] = []
    for body in _cases_bodies(src):
        rows = [r.strip() for r in re.split(r"\\\\", body) if r.strip()]
        if len(rows) < 2:
            out.append(Finding(loc, src, "piecewise_logic",
                               "分段函数只有 %d 个分支，分段没有意义" % len(rows),
                               "补足分支，或改写成非分段的表达式", False))
            continue

        conds = []
        for r in rows:
            parts = r.split("&", 1)
            conds.append(parts[1].strip() if len(parts) == 2 else "")

        # 缺条件的行：分段函数每一行都要有条件，除非它是兜底行
        for k, cd in enumerate(conds):
            if not cd:
                out.append(Finding(loc, src, "piecewise_logic",
                                   "第 %d 个分支没有写条件（`&` 右侧为空）" % (k + 1),
                                   "补上该分支的成立条件；若它是兜底分支请写明「其它」", False))

        # 条件重复 → 不互斥
        seen = {}
        for k, cd in enumerate(conds):
            key = re.sub(r"\s|\\[,;!]|\\quad|\\qquad", "", cd)
            if key and key in seen:
                out.append(Finding(loc, src, "piecewise_logic",
                                   "第 %d 与第 %d 个分支的条件相同，分支不互斥" % (seen[key] + 1, k + 1),
                                   "改写其中一个分支的条件，或合并这两个分支", False))
            elif key:
                seen[key] = k

        # 覆盖性：有兜底分支即认为覆盖；否则看比较符能否拼出全序
        has_fallback = any(FALLBACK_RE.search(cd) for cd in conds)
        if not has_fallback and not _looks_exhaustive(conds):
            out.append(Finding(loc, src, "piecewise_logic",
                               "分支条件未覆盖全部情况，且没有兜底分支——落在缝隙里的取值无定义",
                               "补一个兜底分支，形如 `& \\text{其它}`；"
                               "补什么值属于技术含义，须人工确认后再写", False))
    return out


def _norm(c: str) -> str:
    return re.sub(r"\s|\\[,;!]|\\quad|\\qquad|\\left|\\right|\\,", "", c)


def _complementary_pair(conds: list[str]) -> bool:
    """是否存在一对**单一条件**的分支恰好互补（∈/∉、=/≠）。

    必须两边都是单一条件：`F_1 = F(\pi)` 与 `F_1 \neq F(\pi) \wedge F_2 \neq \varnothing`
    看着像一对，但后者多带一个合取项、把范围收窄了，二者并不穷尽——这正是实测中
    真实存在的缺口（`F_1 \neq F(\pi)` 且 `F_2 = \varnothing` 无定义），不能当成覆盖。
    """
    simple = [(_norm(c), c) for c in conds if c and not CONJ_RE.search(c)]
    for pos_rx, neg_rx in COMPLEMENT_PAIRS:
        for na, ca in simple:
            if not re.search(pos_rx, ca):
                continue
            operands = _norm(re.sub(pos_rx, "\x00", ca))
            for nb, cb in simple:
                if cb is ca or not re.search(neg_rx, cb):
                    continue
                if _norm(re.sub(neg_rx, "\x00", cb)) == operands:
                    return True
    return False


def _looks_exhaustive(conds: list[str]) -> bool:
    """启发式：互补的比较符或互补的集合关系即认为覆盖。

    刻意保守——判不准时返回 False 只多提示一条。但**误报比漏报更伤**：
    钩子一旦经常误报就会被绕过去，因而每发现一类真实误报都要把它收进来。
    已按实测扩过两次：加了「其余」类兜底词、加了 ∈/∉ 与 =/≠ 的互补判定。
    真正的覆盖性证明需要符号计算，不在本钩子的射程内。
    """
    if _complementary_pair(conds):
        return True
    ge = any(re.search(r"\\ge(?![a-z])|\\geq|≥|>=", c) for c in conds)
    le = any(re.search(r"\\le(?![a-z])|\\leq|≤|<=", c) for c in conds)
    gt = any(re.search(r"(?<![<>=\\])>", c) for c in conds)
    lt = any(re.search(r"(?<![<>=\\])<", c) for c in conds)
    eq = any(re.search(r"(?<![<>!\\])=(?!=)", c) for c in conds)
    # ≥ 配 <，或 ≤ 配 >，边界不落空；> 配 < 缺等号那一点，不算覆盖
    return (ge and lt) or (le and gt) or (gt and lt and eq)


# ──────────────────────────── (3)(4) 符号一致性与量纲：委托给既有闸
def delegate_sanity(paths: list[Path]) -> list[Finding]:
    """不重复实现——`check_formula_sanity.py` 已覆盖这两类，直接调它并转成 Finding。"""
    script = Path(__file__).resolve().parents[1] / "check_formula_sanity.py"
    if not script.exists():
        return []
    r = subprocess.run([sys.executable, str(script)] + [str(p) for p in paths],
                       capture_output=True, text=True)
    out = []
    for ln in (r.stdout + r.stderr).splitlines():
        m = re.match(r"\s*\[(\w+)\]\s*(.+?):(\d+):\s*(.+)$", ln) or \
            re.match(r"\s*\[(\w+)\]\s*()()(.+)$", ln)
        if not m:
            continue
        code, f, line, desc = m.groups()
        kind = "dimension" if code.startswith("dim_") else "symbol_consistency"
        out.append(Finding("%s:%s" % (f or "（跨文件）", line or "-"), "（见该行公式）",
                           kind, "[%s] %s" % (code, desc),
                           "按提示修正；符号与量纲涉及技术含义，本钩子不自动修改", False))
    return out


# ────────────────────────────────────────────────────────────── 入口
def run(paths: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    for p in paths:
        for line, src, _disp in iter_formulas(p):
            loc = "%s:%d" % (p.name, line)
            out += check_latex_syntax(loc, src)
            out += check_piecewise(loc, src)
    out += delegate_sanity(paths)
    return out


def fix(path: Path, findings: list[Finding]) -> int:
    """只改 `是否自动修复=True` 的那些，且按具体残骸串定位替换。

    不整式重写——模式不命中就什么都不做，因而不会覆盖人工已改好的内容。
    """
    text = path.read_text(encoding="utf-8")
    n = 0
    for f in findings:
        if not f.是否自动修复 or f._fixed is None:
            continue
        if not f.位置.startswith(path.name + ":"):
            continue
        if f.原公式 in text:
            text = text.replace(f.原公式, f._fixed, 1)
            n += 1
    if n:
        path.write_text(text, encoding="utf-8")
    return n


HOOK = Hook(name="formula_checker", stage="after_formula", run=run, fix=fix,
            desc="公式语法完整性、分段逻辑覆盖、符号一致性、量纲（后两类委托既有闸）")
