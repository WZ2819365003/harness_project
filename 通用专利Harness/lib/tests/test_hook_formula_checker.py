"""公式审查钩子测试。

回归基线是**真实翻车数据**：用户在交付的十份稿里逐一手改过 `begincases`、
`mathopargmin`、`lvertE(\\pi)rvert`、`varnothing` 这类残骸。根因是写入路径用了
Python 非 raw 字符串，`\\b \\v \\a` 被当成转义吃掉——本文件的第一组测试就是
把那条链路复现出来。
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import hooks as hooks_pkg  # noqa: E402
from hooks import formula_checker as fc  # noqa: E402


def _draft(tmp_path, *formulas, name="05_技术方案.md"):
    p = tmp_path / name
    p.write_text("## 5.技术方案\n" + "".join("[FORMULA: %s]\n" % f for f in formulas),
                 encoding="utf-8")
    return p


def _kinds(findings):
    return [f.问题类型 for f in findings]


def _descs(findings):
    return " | ".join(f.问题描述 for f in findings)


# ───────────────────────────────── 注册与发现
def test_hook_is_discovered_without_registration():
    """新增钩子不需要改任何既有文件——run_hooks 靠扫包发现。"""
    names = [h.name for h in hooks_pkg.discover()]
    assert "formula_checker" in names


def test_hook_is_bound_to_the_stage_between_formula_and_figure():
    hook = [h for h in hooks_pkg.discover() if h.name == "formula_checker"][0]
    assert hook.stage == "after_formula"


# ───────────────────────────── (1) LaTeX 语法：控制字符残骸
def test_backspace_wreck_from_non_raw_python_string(tmp_path):
    """真实链路：Python 非 raw 串把 `\\begin` 的 `\\b` 吃成退格符。"""
    wrecked = "\begin{cases} 1 & x>0 \\\\ 0 & x\\le 0 \\end{cases}"
    assert "\x08" in wrecked, "本测试的前提是该串确实含退格符"
    fs = fc.run([_draft(tmp_path, wrecked)])
    syn = [f for f in fs if f.问题类型 == "latex_syntax"]
    assert syn and any(f.是否自动修复 for f in syn)
    assert "\\begin" in [f._fixed for f in syn if f.是否自动修复][0]


def test_vertical_tab_wreck_restores_varnothing(tmp_path):
    wrecked = "S = \varnothing"          # 非 raw：\v → 垂直制表符
    assert "\x0b" in wrecked
    fs = [f for f in fc.run([_draft(tmp_path, wrecked)]) if f.是否自动修复]
    assert fs and "\\varnothing" in fs[0]._fixed


def test_bell_wreck_restores_arg(tmp_path):
    wrecked = "c = \\operatorname*{\arg\\min}_{k} d_k"   # \a → 响铃
    assert "\x07" in wrecked
    fs = [f for f in fc.run([_draft(tmp_path, wrecked)]) if f.是否自动修复]
    assert fs and "\\arg" in fs[0]._fixed


# ───────────────────────────── (1) LaTeX 语法：裸残骸
def test_bare_begincases_is_detected_and_fixable(tmp_path):
    fs = fc.run([_draft(tmp_path, "y = begincases 1 & x>0 \\\\ 0 & x\\le 0 endcases")])
    syn = [f for f in fs if f.问题类型 == "latex_syntax" and f.是否自动修复]
    assert syn, "裸的 begincases/endcases 必须能检出"
    assert "\\begin{cases}" in syn[0]._fixed


def test_bare_lvert_rvert_detected(tmp_path):
    fs = fc.run([_draft(tmp_path, "n = lvert E(\\pi) rvert")])
    assert any("lvert" in f.问题描述 for f in fs if f.问题类型 == "latex_syntax")


def test_bare_operatorname_detected(tmp_path):
    fs = fc.run([_draft(tmp_path, "m = operatorname{median}\\{x_k\\}")])
    assert any("operatorname" in f.问题描述 for f in fs)


def test_mathopargmin_collapse_detected(tmp_path):
    fs = fc.run([_draft(tmp_path, "c = mathopargmin_{k} d_k")])
    assert any(f.是否自动修复 for f in fs)


def test_clean_formula_produces_no_syntax_finding(tmp_path):
    """正常公式不得报语法问题——误报会让钩子被绕过去。"""
    ok = (r"\eta_1 = \frac{C_r}{C_s}", r"Q_2 = \min \left\{ \frac{G}{\eta_r} , \; R \right\}",
          r"s = \sqrt{ \frac{1}{n-1} \sum_{k \in K} \left( y_k - \hat{y}_k \right)^2 }")
    fs = fc.run([_draft(tmp_path, *ok)])
    assert [f for f in fs if f.问题类型 == "latex_syntax"] == []


# ───────────────────────────── (1) LaTeX 语法：配对与平衡
def test_unclosed_cases_environment(tmp_path):
    fs = fc.run([_draft(tmp_path, r"y = \begin{cases} 1 & x>0 \\ 0 & x\le 0")])
    hit = [f for f in fs if "未闭合" in f.问题描述]
    assert hit and hit[0].是否自动修复
    assert r"\end{cases}" in hit[0]._fixed


def test_left_right_mismatch_is_reported_not_autofixed(tmp_path):
    """补在哪一端有歧义，只报告。"""
    fs = fc.run([_draft(tmp_path, r"a = \left( b + c")])
    hit = [f for f in fs if "不配对" in f.问题描述]
    assert hit and not hit[0].是否自动修复


def test_unbalanced_braces_reported(tmp_path):
    fs = fc.run([_draft(tmp_path, r"y = \frac{a}{b")])
    assert any("花括号不平衡" in f.问题描述 for f in fs)


def test_escaped_braces_do_not_trigger_imbalance(tmp_path):
    fs = fc.run([_draft(tmp_path, r"S = \{ x : x > 0 \}")])
    assert not any("花括号不平衡" in f.问题描述 for f in fs)


# ───────────────────────────── (2) 分段函数逻辑
def test_piecewise_without_fallback_is_reported(tmp_path):
    """用户给的场景：F1≠F(π) 且 F2=∅，落在缝隙里的取值无定义。"""
    fs = fc.run([_draft(tmp_path,
                        r"z = \begin{cases} 1 & F_1 = F(\pi) \\ 2 & F_2 = \varnothing \end{cases}")])
    hit = [f for f in fs if f.问题类型 == "piecewise_logic"]
    assert hit and "未覆盖全部情况" in hit[0].问题描述
    assert "其它" in hit[0].修正建议


def test_piecewise_with_fallback_passes(tmp_path):
    fs = fc.run([_draft(tmp_path,
                        r"z = \begin{cases} 1 & x > 0 \\ 0 & \text{其它} \end{cases}")])
    assert not any("未覆盖全部情况" in f.问题描述 for f in fs)


def test_complementary_conditions_count_as_exhaustive(tmp_path):
    """≥ 配 <，边界不落空，不该报缺覆盖。"""
    fs = fc.run([_draft(tmp_path,
                        r"z = \begin{cases} 1 & x \ge \tau \\ 0 & x < \tau \end{cases}")])
    assert not any("未覆盖全部情况" in f.问题描述 for f in fs)


def test_strict_inequalities_leave_the_boundary_uncovered(tmp_path):
    """> 配 < 缺了等号那一点，仍应提示。"""
    fs = fc.run([_draft(tmp_path,
                        r"z = \begin{cases} 1 & x > \tau \\ 0 & x < \tau \end{cases}")])
    assert any("未覆盖全部情况" in f.问题描述 for f in fs)


def test_duplicate_conditions_are_not_mutually_exclusive(tmp_path):
    fs = fc.run([_draft(tmp_path,
                        r"z = \begin{cases} 1 & x > 0 \\ 2 & x > 0 \\ 0 & \text{其它} \end{cases}")])
    assert any("不互斥" in f.问题描述 for f in fs)


def test_branch_missing_condition_reported(tmp_path):
    fs = fc.run([_draft(tmp_path,
                        r"z = \begin{cases} 1 & x > 0 \\ 2 \\ 0 & \text{其它} \end{cases}")])
    assert any("没有写条件" in f.问题描述 for f in fs)


def test_piecewise_findings_are_never_autofixed(tmp_path):
    """补分支会改数学含义，一律留人工。"""
    fs = fc.run([_draft(tmp_path,
                        r"z = \begin{cases} 1 & x > 0 \\ 2 & y > 0 \end{cases}")])
    assert all(not f.是否自动修复 for f in fs if f.问题类型 == "piecewise_logic")


# ───────────────────────────── (3)(4) 委托既有闸，不重复实现
def test_symbol_and_dimension_are_delegated_not_reimplemented():
    """符号一致性与量纲已由 check_formula_sanity 覆盖，钩子只做转发。"""
    src = pathlib.Path(fc.__file__).read_text(encoding="utf-8")
    assert "check_formula_sanity.py" in src
    assert "delegate_sanity" in src


# ───────────────────────────── 自动修复的边界
def test_fix_only_touches_autofixable_and_leaves_the_rest(tmp_path):
    p = _draft(tmp_path,
               "y = begincases 1 & x>0 \\\\ 0 & x\\le 0 endcases",   # 可修
               r"a = \left( b + c")                                   # 不可修
    fs = fc.run([p])
    n = fc.fix(p, fs)
    t = p.read_text(encoding="utf-8")
    assert n >= 1
    assert r"\begin{cases}" in t
    assert r"\left( b + c" in t, "不可自动修复的那条必须原样保留"


def test_fix_is_a_targeted_replacement_not_a_rewrite(tmp_path):
    """人工已改好的相邻内容不得被动到。"""
    p = tmp_path / "05_技术方案.md"
    p.write_text("## 5.技术方案\n人工写好的一句话，不该被改动。\n"
                 "[FORMULA: y = begincases 1 & x>0 \\\\ 0 & x\\le 0 endcases]\n"
                 "另一句人工内容。\n", encoding="utf-8")
    fc.fix(p, fc.run([p]))
    t = p.read_text(encoding="utf-8")
    assert "人工写好的一句话，不该被改动。" in t
    assert "另一句人工内容。" in t


def test_fix_is_noop_when_pattern_absent(tmp_path):
    """公式已被人工修好时，fix 必须什么都不做。"""
    p = _draft(tmp_path, r"y = \begin{cases} 1 & x \ge 0 \\ 0 & x < 0 \end{cases}")
    before = p.read_text(encoding="utf-8")
    fc.fix(p, fc.run([p]))
    assert p.read_text(encoding="utf-8") == before


# ───────────────────────────── 报告字段
def test_report_has_the_six_required_fields(tmp_path):
    fs = fc.run([_draft(tmp_path, "y = begincases 1 & x>0 endcases")])
    r = fs[0].as_report()
    assert set(r) == {"位置", "原公式", "问题类型", "问题描述", "修正建议", "是否自动修复"}


def test_inline_formulas_are_checked_too(tmp_path):
    """残骸在行内公式里也出现过，不能只查行间。"""
    p = tmp_path / "05_技术方案.md"
    p.write_text("## 5.技术方案\n式中 $n = lvert E(\\pi) rvert$ 为元素个数。\n", encoding="utf-8")
    assert any("lvert" in f.问题描述 for f in fc.run([p]))


# ───────────────────────── 真实语料校准（误报比漏报更伤）
# 下面五条全部取自已交付的十份稿。前三条是**实测误报**——钩子第一版把它们
# 判成缺覆盖；误报会让钩子被绕过去，因而每发现一类就要收进判据并固化在这里。
# 后两条是**实测真阳**，其中第一条正是用户在需求里举的那个例子。

def test_real_false_positive_qiyu_is_a_fallback(tmp_path):
    """「其余」是兜底写法。最早的词表只收「其它/其他/否则」，把它判红了。"""
    fs = fc.run([_draft(tmp_path,
        r"\chi_{cg} = \begin{cases} 1 , & \min_{f} \mu_{mg,f} \leq \mu_{th} \\ 0 , & \text{其余} \end{cases}")])
    assert not any("未覆盖全部情况" in f.问题描述 for f in fs)


def test_real_false_positive_multibranch_with_qiyu(tmp_path):
    fs = fc.run([_draft(tmp_path,
        r"G_{ot} = \begin{cases} 1 , & N_{ef} \geq N_{1} \ \text{且} \ \phi_{cv} \geq \phi_{1} \\ "
        r"2 , & N_{ef} \geq N_{2} \\ 3 , & N_{ef} \geq N_{3} \\ 4 , & \text{其余} \end{cases}")])
    assert not any("未覆盖全部情况" in f.问题描述 for f in fs)


def test_real_false_positive_set_membership_is_complementary(tmp_path):
    """∈ 与 ∉ 作用于同一集合，二者穷尽全部情形，不必再要兜底分支。"""
    fs = fc.run([_draft(tmp_path,
        r"G(h) = \begin{cases} C_{reg}, & h \in \mathcal{H} \\ 0, & h \notin \mathcal{H} \end{cases}")])
    assert not any("未覆盖全部情况" in f.问题描述 for f in fs)


def test_real_true_positive_the_users_own_example(tmp_path):
    """用户在需求里举的例子：F1≠F(π) 且 F2=∅ 无定义。

    注意第二支带了合取项 `\\wedge F_2 \\neq \\varnothing`，把范围收窄了——
    它与第一支看着像 =/≠ 一对，实际并不互补。互补判定必须要求两边都是单一条件。
    """
    fs = fc.run([_draft(tmp_path,
        r"L ( \pi ) = \begin{cases} 3 , & F_1 = F ( \pi ) \\ "
        r"2 , & F_1 \neq F ( \pi ) \wedge F_2 \neq \varnothing \\ "
        r"1 , & F_1 = \varnothing \wedge F_2 = \varnothing \end{cases}")])
    assert any("未覆盖全部情况" in f.问题描述 for f in fs)


def test_real_true_positive_two_different_sets_do_not_cover(tmp_path):
    """∈ 两个**不同**集合不构成互补：τ 不在任何一个集合里时无定义。"""
    fs = fc.run([_draft(tmp_path,
        r"g_i(\tau) = \begin{cases} \Delta P(\tau), & \tau \in \Omega_i \\ "
        r"\chi_i(\tau) \varphi k_i d_i(\tau), & \tau \in \Gamma \end{cases}")])
    assert any("未覆盖全部情况" in f.问题描述 for f in fs)
