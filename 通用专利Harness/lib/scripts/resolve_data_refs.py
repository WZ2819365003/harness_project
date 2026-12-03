#!/usr/bin/env python3
"""数据引用解析：把源稿里的 `{{键}}` 占位符与 `[TABLE: 表名]` 占位表，换成算例结果里的真值。

**为什么要有源稿/成稿两层**：启用算例模型（`config/算例模型.json`）的项目，正文里的每一个数字
都应当从模型派生。写作子代理只写 `{{键}}`，不写数字；数字改了，重跑引擎 → 事实表 → 本脚本，
成稿自动对齐，正文不回炉。

  草稿/源/NN_*.md   带占位符的源稿（写作产出落这里）
  草稿/NN_*.md      解析后的成稿（全部既有闸门、渲染器读这里）

语法：
  {{键}}            取 config/算例结果.json → 量[键].显示
  {{键|显示}}       同上（显式写法）
  {{键|.3f}}        取 量[键].值，按 Python 格式规格 `.3f` 排版
  文本量（档位名、日期等）一律解析为其字符串，不能再加数值格式
  [TABLE: 表名]     连同紧随其后的表格行（可以只写 `| x |` + `|---|` 占位）整块换成
                    config/实施例数据事实表.md 里的同名表；事实表里没有的表名原样保留（写作者自建表）

命令：
  python3 lib/scripts/resolve_data_refs.py            # 等同 --check
  python3 lib/scripts/resolve_data_refs.py --check    # 只报告：未定义键、格式非法、事实表缺表、算例结果过期
  python3 lib/scripts/resolve_data_refs.py --write    # 草稿/源/NN_*.md → 草稿/NN_*.md（逐文件覆盖）
  python3 lib/scripts/resolve_data_refs.py --write --force   # 成稿在上次解析后被直接改过时也照样覆盖

无 `草稿/源/` → 打印 no-op 并返回 0（旧项目直接在 `草稿/` 写作，本脚本不介入）。
解析记录写 `config/数据引用日志.json`；成稿文件里不留任何解析标记。
退出码：0 = 无问题；1 = 有未解析的引用 / 格式非法 / 缺表 / 结果过期 / 拒绝覆盖。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

TOKEN_RE = re.compile(r"\{\{\s*([^{}|]+?)\s*(?:\|\s*([^{}]+?)\s*)?\}\}")
TABLE_MARK_RE = re.compile(r"^\s*\[TABLE\s*[:：]\s*(.+?)\s*\]\s*$")
SOURCE_GLOB = "[0-9][0-9]_*.md"
DISPLAY_SPECS = ("", "显示")

RESULTS_NAME = "算例结果.json"
MODEL_NAME = "算例模型.json"
FACT_SHEET_NAME = "实施例数据事实表.md"
LOG_NAME = "数据引用日志.json"


# ---------------------------------------------------------------- 读料

def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sha256_file(p: Path) -> str:
    return _sha256_bytes(p.read_bytes())


def _norm_fp(s) -> str:
    s = str(s or "").strip().lower()
    return s.split(":", 1)[1] if s.startswith("sha256:") else s


def load_results(config_dir: Path) -> dict | None:
    p = config_dir / RESULTS_NAME
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def stale_message(config_dir: Path, results: dict) -> str | None:
    """算例结果是否落后于算例模型（模型改了没重跑引擎）。返回报错文字或 None。"""
    model = config_dir / MODEL_NAME
    if not model.exists():
        return (f"有 config/{RESULTS_NAME} 却没有 config/{MODEL_NAME}——结果无从溯源；"
                f"补回算例模型后重跑 `python3 lib/scripts/example_engine.py --run`")
    want = _norm_fp(results.get("模型指纹"))
    have = _sha256_file(model)
    if not want:
        return (f"config/{RESULTS_NAME} 缺「模型指纹」字段，无法判断是否过期——"
                f"重跑 `python3 lib/scripts/example_engine.py --run`")
    if want != have:
        return (f"STALE：config/{MODEL_NAME} 在上次跑引擎之后改过（模型指纹不符）——"
                f"先重跑 `python3 lib/scripts/example_engine.py --run`，再跑 build_fact_sheet.py 与本脚本")
    return None


def parse_fact_tables(text: str) -> dict[str, list[str]]:
    """解析事实表里的 `[TABLE: 名]` 块：标记行 + 可选空行 + 连续的 `|` 行。"""
    lines = text.splitlines()
    out: dict[str, list[str]] = {}
    i = 0
    while i < len(lines):
        m = TABLE_MARK_RE.match(lines[i])
        if not m:
            i += 1
            continue
        name = m.group(1).strip()
        j = i + 1
        if j < len(lines) and not lines[j].strip():
            j += 1
        rows: list[str] = []
        while j < len(lines) and lines[j].strip().startswith("|"):
            rows.append(lines[j].rstrip())
            j += 1
        if rows and name not in out:
            out[name] = rows
        i = j if rows else i + 1
    return out


# ---------------------------------------------------------------- 解析

def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def render_token(key: str, spec: str | None, quantities: dict) -> tuple[str | None, str | None]:
    """返回 (替换文本, 错误类别)。错误类别：'未定义键' / '格式非法'。"""
    q = quantities.get(key)
    if not isinstance(q, dict):
        return None, "未定义键"
    spec = (spec or "").strip()
    val = q.get("值")
    shown = q.get("显示")
    if shown is None:
        shown = "" if val is None else str(val)
    if spec in DISPLAY_SPECS:
        return str(shown), None
    if q.get("类型") == "文本" or not _is_number(val):
        return None, "格式非法"
    try:
        return format(val, spec), None
    except (ValueError, TypeError):
        return None, "格式非法"


def resolve_text(text: str, quantities: dict, fact_tables: dict[str, list[str]],
                 result_tables: set | None = None,
                 fact_sheet_present: bool = True) -> tuple[str, dict]:
    """解析一份源稿。返回 (成稿文本, 报告)。

    报告：{"替换数", "键"[去重保序], "表"[已替换表名], "自建表"[保留的表名],
          "错误"[{"行","类别","内容","说明"}]}
    解析不了的占位符**原样保留**——成稿里残留 `{{` 会被写后闸与终审门禁当场拦住。
    """
    result_tables = set(result_tables or ())
    lines = text.splitlines()
    out: list[str] = []
    rep = {"替换数": 0, "键": [], "表": [], "自建表": [], "错误": []}
    seen_keys: set[str] = set()

    def sub_line(line: str, lineno: int) -> str:
        def repl(m: re.Match) -> str:
            key, spec = m.group(1).strip(), m.group(2)
            txt, err = render_token(key, spec, quantities)
            if err:
                if err == "未定义键":
                    why = ("算例结果里没有这个键——在算例模型/引擎里登记它并重跑 `example_engine.py --run`，"
                           "或改用事实表数据字典里已有的键")
                else:
                    why = (f"格式规格「{spec}」用不上——文本量只能写 `{{{{{key}}}}}`；"
                           f"数值量写合法的 Python 格式规格，如 `.2f` `.1%` `g`")
                rep["错误"].append({"行": lineno, "类别": err, "内容": m.group(0), "说明": why})
                return m.group(0)
            rep["替换数"] += 1
            if key not in seen_keys:
                seen_keys.add(key)
                rep["键"].append(key)
            return txt
        return TOKEN_RE.sub(repl, line)

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        m = TABLE_MARK_RE.match(line)
        if m:
            name = m.group(1).strip()
            # 找出紧随其后的表格块：可选一个空行 + 连续 `|` 行
            j = i + 1
            if j < n and not lines[j].strip() and j + 1 < n and lines[j + 1].strip().startswith("|"):
                j += 1
            k = j
            while k < n and lines[k].strip().startswith("|"):
                k += 1
            if name in fact_tables:
                out.append(line.rstrip())
                out.append("")                      # 标记与表格行之间保留一个空行（渲染器与闸门的标准写法）
                out.extend(fact_tables[name])
                if k < n and lines[k].strip():      # 原文表后若紧接正文，补一个空行隔开
                    out.append("")
                rep["替换数"] += 1
                rep["表"].append(name)
                i = k if k > j else i + 1
                continue
            if name in result_tables:
                why = ("算例结果里有这张表，事实表里却没有——重跑 `build_fact_sheet.py`；"
                       "若该表按「分组」拆成了几张，改引用分组表名")
                if not fact_sheet_present:
                    why = f"缺 config/{FACT_SHEET_NAME}——先跑 `python3 lib/scripts/build_fact_sheet.py`"
                rep["错误"].append({"行": i + 1, "类别": "事实表缺表", "内容": name, "说明": why})
            else:
                rep["自建表"].append(name)
            out.append(sub_line(line, i + 1))
            i += 1
            continue
        out.append(sub_line(line, i + 1))
        i += 1

    body = "\n".join(out)
    if text.endswith("\n"):
        body += "\n"
    return body, rep


# ---------------------------------------------------------------- 项目级

def _load_log(config_dir: Path) -> dict:
    p = config_dir / LOG_NAME
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def run(root: Path, mode: str = "check", force: bool = False) -> int:
    root = Path(root)
    config_dir = root / "config"
    src_dir = root / "草稿" / "源"
    draft_dir = root / "草稿"

    if not src_dir.is_dir():
        print("· 本项目没有 草稿/源/，数据引用解析不适用（no-op）")
        return 0
    sources = sorted(src_dir.glob(SOURCE_GLOB))
    if not sources:
        print("· 草稿/源/ 下没有源稿（NN_*.md），数据引用解析无事可做（no-op）")
        return 0

    results = load_results(config_dir)
    fatal: list[str] = []
    if results is None:
        # 没有算例结果：只要源稿里没有占位符，就是没启用算例模型，不介入
        if not any(TOKEN_RE.search(p.read_text(encoding="utf-8")) for p in sources):
            print(f"· 本项目没有 config/{RESULTS_NAME}，源稿里也没有 {{{{键}}}} 占位符——未启用算例模型（no-op）")
            return 0
        fatal.append(f"源稿里有 {{{{键}}}} 占位符，却没有 config/{RESULTS_NAME}——"
                     f"先跑 `python3 lib/scripts/example_engine.py --run` 生成算例结果")
        quantities, result_tables = {}, set()
    else:
        msg = stale_message(config_dir, results)
        if msg:
            fatal.append(msg)
        quantities = results.get("量") or {}
        result_tables = set((results.get("表") or {}).keys())

    fs_path = config_dir / FACT_SHEET_NAME
    fact_sheet_present = fs_path.exists()
    fact_tables = parse_fact_tables(fs_path.read_text(encoding="utf-8")) if fact_sheet_present else {}
    if results is not None and fact_sheet_present and fs_path.stat().st_mtime < (config_dir / RESULTS_NAME).stat().st_mtime:
        print(f"⚠️ config/{FACT_SHEET_NAME} 比 {RESULTS_NAME} 旧——表格可能是上一版数字，建议重跑 build_fact_sheet.py")

    log_old = _load_log(config_dir)
    old_files = log_old.get("文件") or {}
    total_errs = 0
    refused: list[str] = []
    log_files: dict = {}

    for sp in sources:
        text = sp.read_text(encoding="utf-8")
        body, rep = resolve_text(text, quantities, fact_tables, result_tables, fact_sheet_present)
        rel_src = f"草稿/源/{sp.name}"
        for e in rep["错误"]:
            print(f"❌ {rel_src}:{e['行']}: {e['类别']} {e['内容']}——{e['说明']}")
        total_errs += len(rep["错误"])

        target = draft_dir / sp.name
        if mode == "check":
            if target.exists() and target.read_text(encoding="utf-8") != body:
                print(f"⚠️ 草稿/{sp.name} 与源稿解析结果不一致——源稿改过没重跑 --write，"
                      f"或成稿被直接改过（改动须搬回 草稿/源/）")
            elif not target.exists():
                print(f"⚠️ 草稿/{sp.name} 还不存在——跑 `resolve_data_refs.py --write` 生成成稿")
            continue

        # --write：成稿在上次解析之后被人直接改过 → 覆盖会静默抹掉改动，默认拒绝
        if target.exists() and not force:
            cur = target.read_text(encoding="utf-8")
            if cur != body:
                logged = (old_files.get(sp.name) or {}).get("成稿指纹")
                if logged != _sha256_bytes(cur.encode("utf-8")):
                    refused.append(sp.name)
                    print(f"❌ 拒绝覆盖 草稿/{sp.name}：它不是上次解析的产物（被直接改过，或本项目首次启用源稿层）"
                          f"——把改动搬回 草稿/源/{sp.name} 后重跑；确认可以丢弃成稿里的改动再加 --force")
                    log_files[sp.name] = old_files.get(sp.name) or {}
                    continue
        target.write_text(body, encoding="utf-8")
        log_files[sp.name] = {
            "源": rel_src, "成稿": f"草稿/{sp.name}",
            "替换数": rep["替换数"], "键": rep["键"], "表": rep["表"], "自建表": rep["自建表"],
            "未解析": [f"L{e['行']} {e['类别']} {e['内容']}" for e in rep["错误"]],
            "成稿指纹": _sha256_bytes(body.encode("utf-8")),
        }
        print(f"· 草稿/源/{sp.name} → 草稿/{sp.name}（替换 {rep['替换数']} 处，键 {len(rep['键'])} 个，表 {len(rep['表'])} 张）")

    for f in fatal:
        print(f"❌ {f}")

    if mode == "write":
        log = {
            "生成时间": _dt.datetime.now().isoformat(timespec="seconds"),
            "模型指纹": (results or {}).get("模型指纹", ""),
            "文件": log_files,
        }
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / LOG_NAME).write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n",
                                           encoding="utf-8")

    bad = total_errs + len(fatal) + len(refused)
    if bad:
        print(f"❌ 数据引用解析未通过：{total_errs} 处引用解析不了，{len(fatal)} 项前置问题，{len(refused)} 份拒绝覆盖")
        return 1
    verb = "已解析" if mode == "write" else "可解析"
    print(f"✅ 数据引用{verb}：{len(sources)} 份源稿全部引用都有着落")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="数据引用解析：草稿/源/NN_*.md 的 {{键}} 与 [TABLE: 名] → 草稿/NN_*.md（读 config/算例结果.json 与 实施例数据事实表.md）")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="只报告问题，不写文件（默认）")
    g.add_argument("--write", action="store_true", help="解析并覆盖 草稿/NN_*.md，写 config/数据引用日志.json")
    ap.add_argument("--force", action="store_true", help="成稿在上次解析后被直接改过时也照样覆盖（会丢掉那些改动）")
    a = ap.parse_args(argv)

    from _paths import DATA_ROOT, project_name  # 延迟导入：--help 不依赖项目指针
    print(f"· 活动项目：{project_name()}")
    return run(DATA_ROOT, "write" if a.write else "check", force=a.force)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
