#!/usr/bin/env python3
"""算例模型校验闸：`config/算例模型.json` 写得对不对、`config/算例结果.json` 是不是它的最新产物。

**为什么有这道闸**：实施例、第 5 章参数、第 7 章效果数字、数值台账全部从一份项目数据模型
派生（引擎 `example_engine.py --run` 算出 `算例结果.json`，下游再生成事实表与台账）。
模型本身写错（键名不合法、时序倒挂、表格声明缺列键），下游只会安静地产出错的东西；
模型或引擎改了却没重跑，下游读的就是**旧结果**——正文数字与模型各说各话，却没有任何闸报错。

两层校验：
  1. 模型（总是做）：必填字段、键名合法、`引擎` 文件存在、参数值落在声明范围内、
     `时间轴.时序约束` 生成早于使用、`表格` 声明完整（列键非空、分组与分组表名等长）、
     `自检` 断言非空。
  2. 结果（有 `算例结果.json` 时做）：`模型指纹`/`引擎指纹` 与当前文件一致（否则 STALE，
     提示重跑 `--run`），`自检` 断言在全部量上逐条为真。

表达式里引用量一律写 `{{键}}`（键可含 `.` 与 `:`，如 `{{calc.T1:00.z}}`）；
纯标识符形式的键（如 `w`）也可直接写名字。求值走 `check_numeric_consistency.safe_eval`
的白名单语法（算术、比较、and/or/not、白名单函数）。

没有 `config/算例模型.json` 的项目：打印「本项目未启用算例模型」并返回 0（旧项目行为不变）。

用法：
  python3 lib/scripts/check_example_model.py
  python3 lib/scripts/check_example_model.py --model 路径/算例模型.json --result 路径/算例结果.json

退出码：0 = 通过或未启用；1 = 模型有错、结果过期（STALE）或自检不成立。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402
from check_numeric_consistency import safe_eval  # noqa: E402  白名单求值的单一真源

MODEL_NAME = "算例模型.json"
RESULT_NAME = "算例结果.json"

# 键名：字母数字与 _ : . ~ ° % -，点分路径（如 calc.T1:00.z）；不许空格与中文
KEY_RE = re.compile(r"^[A-Za-z0-9_:.~°%\u4e00-\u9fff-]+$")
# 表达式里的量引用：{{键}}
REF_RE = re.compile(r"\{\{\s*([^{}|\s]+)\s*\}\}")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

LAYOUTS = ("自动", "横排", "转置")
TOP_REQUIRED = ("版本", "引擎")


# ---------- 路径与指纹 ----------

def model_path(config_dir: Path | None = None) -> Path:
    return Path(config_dir or load_config.CONFIG_DIR) / MODEL_NAME


def result_path(config_dir: Path | None = None) -> Path:
    return Path(config_dir or load_config.CONFIG_DIR) / RESULT_NAME


def engine_path(model: dict, config_dir: Path) -> Path | None:
    """模型里 `引擎` 字段 → 引擎脚本路径（相对路径按 config/ 解析）。"""
    rel = (model or {}).get("引擎")
    if not rel or not isinstance(rel, str):
        return None
    p = Path(rel)
    return p if p.is_absolute() else Path(config_dir) / p


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_json(path: Path, what: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{what} 不是合法 JSON（{path}）：第 {e.lineno} 行第 {e.colno} 列——{e.msg}") from e


# ---------- 表达式求值（{{键}} 引用） ----------

def refs_in(expr: str) -> list[str]:
    return REF_RE.findall(expr or "")


def eval_with_refs(expr: str, values: dict, extra: dict | None = None) -> float:
    """把 expr 里的每个 `{{键}}` 换成该量的数值后交给 safe_eval。

    values：键 → 数值（未登记或非数值的键会报错并点名）。纯标识符形式的数值键
    也直接放进求值环境，所以 `w < 1` 与 `{{w}} < 1` 等价。extra 为额外的局部变量。
    """
    env: dict = {k: v for k, v in values.items() if _IDENT_RE.match(k) and _is_num(v)}
    alias: dict[str, str] = {}

    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key not in values:
            raise KeyError(f"引用了未登记的键 {{{{{key}}}}}")
        v = values[key]
        if not _is_num(v):
            raise ValueError(f"键 {{{{{key}}}}} 的值 {v!r} 不是数值，不能参与运算")
        if key not in alias:
            alias[key] = f"__ref{len(alias)}"
            env[alias[key]] = float(v)
        return alias[key]

    mapped = REF_RE.sub(sub, expr)
    if "{{" in mapped or "}}" in mapped:
        raise ValueError(f"表达式里有写不完整的 {{{{键}}}} 引用：{expr}")
    try:
        return safe_eval(mapped, {**env, **(extra or {})})
    except NameError as e:
        raise ValueError(f"{e}（带点/冒号的键要写成 {{{{键}}}}）") from e


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def numeric_values(result: dict) -> dict:
    """算例结果 → {键: 数值}，只收数值量（文本量、文本声明值不参与运算）。"""
    out = {}
    for k, q in (result.get("量") or {}).items():
        v = q.get("值")
        if _is_num(v):
            out[k] = float(v)
    return out


# ---------- 模型校验 ----------

def _parse_time(s):
    if not isinstance(s, str) or not s.strip():
        return None
    try:
        return datetime.fromisoformat(s.strip())
    except ValueError:
        return None


def _check_key(key, where: str, errs: list[str]) -> None:
    if not isinstance(key, str) or not KEY_RE.match(key):
        errs.append(f"{where}：键名「{key}」不合法——只允许字母数字、汉字与 _ : . ~ ° % -，不含空格"
                    f"（去 config/{MODEL_NAME} 改名）")


def _check_params(block: dict, where: str, errs: list[str], seen: dict) -> None:
    if not isinstance(block, dict):
        errs.append(f"{where} 应为对象（键 → {{值, 单位, 符号, 说明…}}）")
        return
    for k, spec in block.items():
        if k.startswith("_"):
            continue
        _check_key(k, f"{where}.{k}", errs)
        if k in seen:
            errs.append(f"参数键「{k}」同时出现在 {seen[k]} 与 {where}——同一个量只能登记一处")
        seen[k] = where
        if not isinstance(spec, dict) or "值" not in spec:
            errs.append(f"{where}.{k} 缺「值」——在 config/{MODEL_NAME} 的「{where}.{k}」里补 \"值\"")
            continue
        rng = spec.get("范围")
        if rng is None:
            continue
        if not (isinstance(rng, list) and len(rng) == 2 and all(_is_num(x) for x in rng)):
            errs.append(f"{where}.{k}.范围 应为两个数 [下限, 上限]，当前 {rng!r}")
            continue
        lo, hi = float(rng[0]), float(rng[1])
        if lo > hi:
            errs.append(f"{where}.{k}.范围 下限 {rng[0]} 大于上限 {rng[1]}")
        elif _is_num(spec["值"]) and not lo <= float(spec["值"]) <= hi:
            errs.append(f"{where}.{k} 的值 {spec['值']} 落在声明范围 {rng[0]}~{rng[1]} 之外"
                        f"——改值或改范围（第 5 章写的范围与实施例取值必须自洽）")


def _check_timeline(tl, errs: list[str]) -> None:
    if tl is None:
        return
    if not isinstance(tl, dict):
        errs.append("时间轴 应为对象")
        return
    for i, seq in enumerate(tl.get("序列") or [], 1):
        a, b = _parse_time(seq.get("起")), _parse_time(seq.get("止"))
        name = seq.get("名") or f"第{i}条"
        if a is None or b is None:
            errs.append(f"时间轴.序列[{name}] 的「起」「止」须为 ISO 日期（如 2026-01-01），当前 "
                        f"{seq.get('起')!r} / {seq.get('止')!r}")
        elif a > b:
            errs.append(f"时间轴.序列[{name}] 起 {seq.get('起')} 晚于止 {seq.get('止')}")
    for i, c in enumerate(tl.get("时序约束") or [], 1):
        name = c.get("量") or f"第{i}条"
        miss = [f for f in ("量", "生成", "使用") if not c.get(f)]
        if miss:
            errs.append(f"时间轴.时序约束[{name}] 缺字段 {'/'.join(miss)}——在 config/{MODEL_NAME} 补齐")
            continue
        g, u = _parse_time(c["生成"]), _parse_time(c["使用"])
        if g is None or u is None:
            errs.append(f"时间轴.时序约束[{name}] 的「生成」「使用」须为 ISO 日期/时间"
                        f"（如 2026-01-01 或 2026-01-01T18:00），当前 {c['生成']!r} / {c['使用']!r}")
        elif not g < u:
            errs.append(f"时间轴.时序约束[{name}] 生成于 {c['生成']}，却在 {c['使用']} 就被使用"
                        f"——生成必须早于使用（未来数据不能用于过去），改时间或改算法口径")


def _check_tables(tables, errs: list[str]) -> None:
    if tables is None:
        return
    if not isinstance(tables, list):
        errs.append("表格 应为数组（每项一张表的声明）")
        return
    names: set[str] = set()
    for i, t in enumerate(tables, 1):
        name = (t or {}).get("名")
        where = f"表格[{name or f'第{i}张'}]"
        if not name:
            errs.append(f"{where} 缺「名」——每张表要有表名（正文里用 [TABLE: 表名] 引用）")
        elif name in names:
            errs.append(f"{where} 表名重复")
        names.add(name)
        cols = t.get("列")
        if not cols or not isinstance(cols, list):
            errs.append(f"{where} 缺「列」——至少声明一列 {{标题, 键, 单位, 格式}}")
            cols = []
        col_keys = []
        for j, c in enumerate(cols, 1):
            k = (c or {}).get("键")
            if not k:
                errs.append(f"{where}.列[{j}]（{(c or {}).get('标题', '无标题')}）的「键」为空——补上该列取值的键")
            else:
                col_keys.append(k)
        if t.get("来源") is not None:
            _check_key(t["来源"], f"{where}.来源", errs)
        lay = t.get("布局", "自动")
        if lay not in LAYOUTS:
            errs.append(f"{where}.布局 只能是 {' / '.join(LAYOUTS)}，当前 {lay!r}")
        rs = t.get("行序")
        if rs is not None and (not isinstance(rs, list) or len(set(map(str, rs))) != len(rs)):
            errs.append(f"{where}.行序 应为不重复的数组")
        grp, gnames = t.get("分组"), t.get("分组表名")
        if grp is not None or gnames is not None:
            if not isinstance(grp, list) or not isinstance(gnames, list):
                errs.append(f"{where} 声明了分组就要同时给「分组」与「分组表名」两个数组")
            elif len(grp) != len(gnames):
                errs.append(f"{where}.分组 有 {len(grp)} 组、分组表名有 {len(gnames)} 个——两者须等长")
            else:
                for g in grp:
                    bad = [k for k in (g or []) if k not in col_keys]
                    if bad:
                        errs.append(f"{where}.分组 里的键 {bad} 不在该表「列」的键里")


def validate_model(model: dict, config_dir: Path) -> list[str]:
    """返回错误信息列表，空列表 = 通过。"""
    errs: list[str] = []
    if not isinstance(model, dict):
        return [f"{MODEL_NAME} 顶层应为对象"]
    for f in TOP_REQUIRED:
        if not model.get(f):
            errs.append(f"缺字段「{f}」——在 config/{MODEL_NAME} 顶层补上"
                        + ("（引擎脚本路径，相对 config/，如 工作底稿/算例引擎.py）" if f == "引擎" else ""))
    ep = engine_path(model, config_dir)
    if model.get("引擎") and (ep is None or not ep.exists()):
        errs.append(f"引擎脚本不存在：{ep or model.get('引擎')}——按 assets/templates/算例引擎.template.py "
                    f"写一份放到该路径，或改「引擎」字段")

    seen: dict[str, str] = {}
    carrier = model.get("载体")
    if carrier is not None:
        if not isinstance(carrier, dict):
            errs.append("载体 应为对象 {名称, 参数}")
        else:
            _check_params(carrier.get("参数") or {}, "载体.参数", errs, seen)
    _check_params(model.get("参数") or {}, "参数", errs, seen)

    decl = model.get("声明值") or {}
    if not isinstance(decl, dict):
        errs.append("声明值 应为对象（键 → {值, 出处, 用于}）")
    else:
        for k, spec in decl.items():
            if k.startswith("_"):
                continue
            _check_key(k, f"声明值.{k}", errs)
            if not isinstance(spec, dict) or "值" not in spec:
                errs.append(f"声明值.{k} 缺「值」")
            elif not spec.get("出处"):
                errs.append(f"声明值.{k} 缺「出处」——声明值不复算，必须写明来源（如 示意统计值/评估期）")

    _check_timeline(model.get("时间轴"), errs)
    _check_tables(model.get("表格"), errs)

    for i, a in enumerate(model.get("自检") or [], 1):
        if not isinstance(a, dict) or not str(a.get("断言") or "").strip():
            errs.append(f"自检[第{i}条] 缺「断言」——写成可求值的表达式，量用 {{{{键}}}} 引用")
    return errs


# ---------- 结果校验 ----------

def check_selftests(model: dict, values: dict) -> list[str]:
    """模型「自检」断言在给定数值环境下逐条求值，返回失败说明。"""
    errs = []
    for i, a in enumerate(model.get("自检") or [], 1):
        expr = str((a or {}).get("断言") or "").strip()
        if not expr:
            continue
        name = a.get("名") or f"第{i}条"
        try:
            ok = eval_with_refs(expr, values)
        except Exception as e:
            errs.append(f"自检[{name}] 无法求值：{e}（断言：{expr}）")
            continue
        if not ok:
            detail = "；".join(f"{k}={values[k]:g}" for k in dict.fromkeys(refs_in(expr)) if k in values)
            errs.append(f"自检[{name}] 不成立：{expr}" + (f"（{detail}）" if detail else "")
                        + (f"——{a['说明']}" if a.get("说明") else ""))
    return errs


def validate_result(model: dict, result: dict, model_file: Path, engine_file: Path | None) -> list[str]:
    errs: list[str] = []
    stale = []
    if result.get("模型指纹") != sha256_file(model_file):
        stale.append(f"模型 {Path(model_file).name}")
    if engine_file is not None and engine_file.exists() and result.get("引擎指纹") != sha256_file(engine_file):
        stale.append(f"引擎 {engine_file.name}")
    if stale:
        errs.append(f"STALE：{'、'.join(stale)} 在生成 {RESULT_NAME} 之后被改过——"
                    f"重跑 python3 lib/scripts/example_engine.py --run（再依次重跑事实表与解析）")
    errs += check_selftests(model, numeric_values(result))
    return errs


def run_checks(config_dir: Path, model_file: Path | None = None,
               result_file: Path | None = None) -> tuple[str, list[str], list[str]]:
    """返回 (状态, 错误, 提示)。状态：off（未启用）/ ok / fail。"""
    mp = Path(model_file) if model_file else model_path(config_dir)
    if not mp.exists():
        return "off", [], []
    cdir = mp.parent if model_file else Path(config_dir)
    try:
        model = load_json(mp, MODEL_NAME)
    except ValueError as e:
        return "fail", [str(e)], []
    errs = validate_model(model, cdir)
    notes: list[str] = []
    rp = Path(result_file) if result_file else result_path(cdir)
    if not errs:
        if rp.exists():
            try:
                result = load_json(rp, RESULT_NAME)
            except ValueError as e:
                return "fail", [str(e)], notes
            errs += validate_result(model, result, mp, engine_path(model, cdir))
        else:
            notes.append(f"尚无 {RESULT_NAME}——跑 python3 lib/scripts/example_engine.py --run 生成")
    return ("fail" if errs else "ok"), errs, notes


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="算例模型校验闸：校验 config/算例模型.json，并核对 config/算例结果.json 是否过期、自检是否成立")
    ap.add_argument("--model", default=None, help=f"模型文件（默认 config/{MODEL_NAME}）")
    ap.add_argument("--result", default=None, help=f"结果文件（默认与模型同目录的 {RESULT_NAME}）")
    a = ap.parse_args(argv)

    state, errs, notes = run_checks(load_config.CONFIG_DIR, a.model, a.result)
    if state == "off":
        print("本项目未启用算例模型（无 config/算例模型.json）——跳过。")
        return 0
    if errs:
        print(f"❌ 算例模型校验未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        return 1
    print("✅ 算例模型校验通过")
    for n in notes:
        print(f"   ⚠️  {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
