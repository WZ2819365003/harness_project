"""2G · 数学常数允许列表 + 方法事实宏 `\\MF`（计划 §15-3；设计稿 §3.2「合法数字分型」）。

- 数学环境（`$…$`、`\\[…\\]`、`\\(…\\)`、`equation/align/gather/multline…`）里的数字：
  在 `assets/contracts/数学常数允许列表.json` 的 `numbers` 里，或是结构常数（上下标里的整数、
  `\\frac{整数}{整数}`、`\\tag{…}` 式号）→ 放行；其余照旧 `naked_number`（block）。
- **正文**（数学环境之外）的数字不受允许列表影响：`2` 写在句子里照样 `naked_number`。
- `\\MF{键}` 是豁免区：键必须是 `config/method_facts.json` 里带数值 `value` 的 `fact_id`；
  不存在 → `unknown_fact_key`（block），存在但值不是数 → `fact_value_not_numeric`（block）；
  用了 `\\MF` 而 `paper/method_facts.tex` 缺失或与事实表不符 → `method_facts_tex_stale`（block）。
- `build_method_facts_tex.py` 从事实表生成 `paper/method_facts.tex`（确定性输出）。
"""
from __future__ import annotations

import json

import pytest

from d2_helpers import run_script
from d3_helpers import append_tex, bytes_of, findings_for, numbers, prepared, rules

FACTS = {
    "version": 1,
    "facts": [
        {"fact_id": "lgb.learning_rate", "category": "hyperparameter", "name": "learning rate", "value": "0.025"},
        {"fact_id": "lgb.num_leaves", "category": "hyperparameter", "name": "leaves", "value": "47"},
        {"fact_id": "window.days", "category": "data_split", "name": "window", "value": "30", "unit": "days"},
        {"fact_id": "target.form", "category": "objective", "name": "target", "value": "log(y / b)"},
        {"fact_id": "impl.path", "category": "implementation", "name": "script",
         "implementation": {"path": "x.py", "sha256": "0" * 64}},
    ],
}


def with_facts(root, facts=FACTS, *, build_tex=True):
    p = root / "config" / "method_facts.json"
    p.write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if build_tex:
        code, res = run_script("build_method_facts_tex", [])
        assert code == 0, res
    return root


def naked(result):
    return [f["extra"]["token"] for f in findings_for(result, "naked_number")]


# ——————————————————— 允许列表：数学环境里放行 ———————————————————

@pytest.mark.parametrize("snippet", [
    r"The risk is $R(c) = 1 - 2A e^{c} + B e^{2c}$ in the working model.",
    r"The optimum is $c^{*} = \mu - \frac{3}{2}\sigma^{2}$ under the model.",
    r"The optimum is $c^{*} = \mu - 1.5\sigma^2$ under the model.",
    r"The squared error is $\mathrm{pe}_{t}^{2}$ for day $t$ and $x_{12}$ for the twelfth.",
    r"A tolerance of $10^{-3}$ is a structural constant here, as is $0.5$.",
    r"The inverse is $b^{-1}$, a half is $\tfrac{1}{2}$ and a tenth is $\dfrac{1}{10}$.",
    "The display\n\\begin{equation}\nR = \\sqrt{\\frac{1}{n}\\sum_{t=1}^{n}\\mathrm{pe}_t^2}\\tag{17}\n\\end{equation}\ndefines the error.",
    "The system\n\\begin{align}\nA &= e^{-\\mu + \\sigma^2/2},\\\\\nB &= e^{-2\\mu + 2\\sigma^2}\n\\end{align}\nfollows.",
    r"Inline paren math \( 1 - e^{-\sigma^2} \) and display \[ c = \log(A/B) + 0 \] also count.",
    r"The interval $[0, 1]$ and the value $100$ are allowed constants.",
])
def test_allowed_constants_in_math_pass(tmp_project, snippet):
    root = prepared(tmp_project)
    append_tex(root, snippet)
    code, result = numbers()
    assert (code, naked(result), result["findings"]) == (0, [], []), result["findings"]


# ——————————————————— 反例：公式里的手敲参数 / 正文数字 ———————————————————

@pytest.mark.parametrize("snippet,token", [
    ("The learning rate is\n\\begin{equation}\n\\eta = 0.025\n\\end{equation}\nin all runs.", "0.025"),
    (r"The learning rate is $\eta = 0.025$ in all runs.", "0.025"),
    (r"The window is $|\delta| \le 30$ days wide.", "30"),
    (r"The clip is \[ z \in [-1.20, 1.20] \] for the target.", "1.20"),
    (r"The exponent is $e^{0.7c}$ here.", "0.7"),
    (r"The fraction $\frac{3}{7.5}$ is not structural.", "7.5"),
])
def test_hand_typed_parameters_in_math_still_block(tmp_project, snippet, token):
    root = prepared(tmp_project)
    append_tex(root, snippet)
    code, result = numbers()
    assert code == 2
    assert token in naked(result) or f"-{token}" in naked(result), naked(result)


@pytest.mark.parametrize("target", ["review", "submission"])
def test_prose_numbers_are_not_covered_by_the_allowlist(tmp_project, target):
    """允许列表只在数学环境里生效：正文里的「2」照旧 naked_number。"""
    root = prepared(tmp_project)
    append_tex(root, "We report 2 findings and $2$ appears in math.")
    code, result = numbers(target)
    assert code == 2 and naked(result) == ["2"]
    assert findings_for(result, "naked_number")[0]["extra"].get("in_math") is False


def test_unclosed_dollar_does_not_swallow_the_rest(tmp_project):
    """没配对的 `$` 不能把后文全变成「数学环境」从而豁免正文数字。"""
    root = prepared(tmp_project)
    append_tex(root, "A stray $ sign, then 2 more words.")
    code, result = numbers()
    assert code == 2 and "2" in naked(result)


# ——————————————————— \MF 方法事实宏 ———————————————————

def test_mf_macro_passes(tmp_project):
    root = with_facts(prepared(tmp_project))
    append_tex(root, r"The learning rate is \MF{lgb.learning_rate} and $\eta = \MF{lgb.learning_rate}$ with"
                     r" \MF{lgb.num_leaves} leaves over a \MF{window.days}-day window.")
    code, result = numbers()
    assert (code, result["findings"]) == (0, [])


@pytest.mark.parametrize("target", ["review", "submission"])
def test_mf_unknown_key_blocks(tmp_project, target):
    root = with_facts(prepared(tmp_project))
    append_tex(root, r"The rate is \MF{lgb.learning_rat} in all runs.")
    code, result = numbers(target)
    assert code == 2
    (hit,) = findings_for(result, "unknown_fact_key")
    assert hit["extra"]["key"] == "lgb.learning_rat" and hit["line"] == 8


def test_mf_without_method_facts_file_is_unknown(tmp_project):
    root = prepared(tmp_project)
    append_tex(root, r"The rate is \MF{lgb.learning_rate} in all runs.")
    code, result = numbers()
    assert code == 2 and "unknown_fact_key" in rules(result)


@pytest.mark.parametrize("key", ["target.form", "impl.path"])
def test_mf_non_numeric_fact_blocks(tmp_project, key):
    root = with_facts(prepared(tmp_project))
    append_tex(root, f"The fact is \\MF{{{key}}} in all runs.")
    code, result = numbers()
    assert code == 2 and rules(result) == ["fact_value_not_numeric"]


def test_mf_key_digits_are_not_naked(tmp_project):
    facts = {"version": 1, "facts": [
        {"fact_id": "t1.clip.v2", "category": "hyperparameter", "name": "clip", "value": "1.20"}]}
    root = with_facts(prepared(tmp_project), facts)
    append_tex(root, r"The clip is $\pm\MF{t1.clip.v2}$ for the target.")
    code, result = numbers()
    assert (code, result["findings"]) == (0, [])


def test_mf_requires_fresh_method_facts_tex(tmp_project):
    """用了 \\MF 但 paper/method_facts.tex 缺 / 与事实表不符 → method_facts_tex_stale（block）。"""
    root = with_facts(prepared(tmp_project), build_tex=False)
    append_tex(root, r"The rate is \MF{lgb.learning_rate} in all runs.")
    code, result = numbers()
    assert code == 2 and rules(result) == ["method_facts_tex_stale"]

    run_script("build_method_facts_tex", [])
    assert numbers()[0] == 0
    changed = json.loads(json.dumps(FACTS))
    changed["facts"][0]["value"] = "0.03"
    with_facts(root, changed, build_tex=False)
    code, result = numbers()
    assert code == 2 and rules(result) == ["method_facts_tex_stale"]


def test_mf_tex_not_required_when_macro_unused(tmp_project):
    root = with_facts(prepared(tmp_project), build_tex=False)
    code, result = numbers()
    assert (code, result["findings"]) == (0, [])


def test_gate_stays_read_only(tmp_project):
    root = with_facts(prepared(tmp_project))
    append_tex(root, r"The rate is \MF{lgb.learning_rate} and $c = \mu - \frac{3}{2}\sigma^2$.")
    before = bytes_of(root)
    numbers()
    assert bytes_of(root) == before


# ——————————————————— build_method_facts_tex ———————————————————

def test_build_method_facts_tex_output(tmp_project):
    root = with_facts(prepared(tmp_project))
    text = (root / "paper" / "method_facts.tex").read_text(encoding="utf-8")
    assert "\\newcommand{\\MF}[1]" in text
    assert "{lgb.learning_rate}{0.025}" in text and "{window.days}{30}" in text
    assert "target.form" not in text.split("% 非数值事实")[0].split("\\newcommand")[1]
    # 确定性：重跑逐字节相同
    first = text
    run_script("build_method_facts_tex", [])
    assert (root / "paper" / "method_facts.tex").read_text(encoding="utf-8") == first


def test_build_method_facts_tex_rejects_invalid_facts(tmp_project):
    root = prepared(tmp_project)
    bad = {"version": 1, "facts": [{"fact_id": "x", "category": "hyperparameter", "name": "x"}]}
    (root / "config" / "method_facts.json").write_text(json.dumps(bad), encoding="utf-8")
    code, result = run_script("build_method_facts_tex", [])
    assert code == 2 and not (root / "paper" / "method_facts.tex").exists()


def test_allowlist_contract_shape():
    from core import paths

    doc = json.loads((paths.contracts_dir() / "数学常数允许列表.json").read_text(encoding="utf-8"))
    assert {"0", "1", "2", "3", "4", "10", "100", "0.5", "1.5", "1e-3"} <= set(doc["numbers"])
    assert {"equation", "align", "gather", "multline"} <= set(doc["math_environments"])
    assert {r["id"] for r in doc["structural_rules"]} >= {"script_integer", "frac_integer", "tag"}
