#!/usr/bin/env python3
"""harness run —— 阶段编排入口（把 skill 散文式编排变成机器可读、可强制）。

为什么要它（重构根因①）：15+ 个闸历史上靠 SKILL.md 各阶段"口头调"，没有单一机器编排；
事故项目就是自建旁路脚本、绕过闸出的件。本入口做三件事，让 harness 严谨、每个组件都起作用：

  1. 单一真源映射 STAGE_MAP：每阶段该跑哪些 gate（闸）/ steps（产物）写死在此，不再散落 SKILL.md。
  2. 门禁清单（gate manifest）：每次 `run <stage>` 把结果+输入哈希+checker 版本写 config/门禁清单.json，
     阶段门控——上一必需阶段未 PASS 则拒绝进入下一阶段（--force 越过、留痕）。
  3. 孤儿自检 `--map`：枚举所有 check_*/verify_*/leak_words 闸，凡未挂到任何阶段、
     又未被 verify_bid 聚合的 → 报"孤儿闸"（组件没起作用即暴露）。

用法：
  python3 lib/scripts/harness_run.py --map                 # 打印阶段映射 + 孤儿自检
  python3 lib/scripts/harness_run.py run s2                # 跑 S2 阶段闸，写门禁清单
  python3 lib/scripts/harness_run.py run s5 --final        # 终审级（警告升阻断）
  python3 lib/scripts/harness_run.py status                # 看各阶段门禁清单状态
"""
from __future__ import annotations
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT, HARNESS_ROOT  # noqa: E402

SCRIPT_DIR = Path(__file__).resolve().parent
PY = sys.executable
MANIFEST = DATA_ROOT / "config" / "门禁清单.json"

# ── 阶段映射（单一真源）───────────────────────────────────────────────
# gates：本 runner 直接串的闸；每个 = (脚本名, [额外argv], 是否受 --final 影响)。
# aggregated_by：该阶段的多数闸由此聚合器统一跑（避免重复串），runner 只跑聚合器。
# steps：产物类组件（由 agent/人执行、非闸），登记入图以证"每个组件都归位"。
# products：该阶段【必须产出】的产物（证明其 steps 真跑了；缺=step 未执行 → 阶段 FAIL）。
#   精确路径 → 须存在且非空；含 * 的 glob → 至少一个非空匹配。相对 DATA_ROOT。
# depends：该阶段【依赖的上游输入】（相对 DATA_ROOT）。stale 门控只比 depends+products 的内容指纹，
#   不用全局指纹——改草稿只让 s3+ stale、不误伤 s0/s1/s2（P1-3）。
STAGES: dict[str, dict] = {
    "s0": {
        "name": "输入归档与约束建档",
        "steps": ["preprocess_inputs", "init_from_inputs", "extract_template_format",
                  "extract_docx_text", "parse_template", "extract_requirements",
                  "build_compliance_matrix", "fetch_reference",
                  "retrieve_format_reference", "slice_reference_to_md", "preprocess"],
        "depends": ["inputs/*", "输入/*", "config/项目约束.补录.json"],
        "products": ["config/项目配置.json", "config/需求清单.md", "config/需求清单.json", "config/项目约束.json"],
        "gates": [("extract_constraints", [], False),
                  ("check_template_format", [], False)],
    },
    "s1": {
        "name": "路由与资产选择",
        "steps": ["project_route"],
        "depends": ["config/项目配置.json", "config/点对点应答配置.json", "config/模板解析.json", "inputs/*"],
        "products": ["config/项目配置.json"],   # 路由源；project_route 据此判路由
        "gates": [("project_route", ["--check"], False)],
    },
    "s2": {
        "name": "框架大纲与深化",
        # V3 keeps the existing stage boundary but exposes its bounded substeps so
        # dry-runs and the manifest can show the freeze contract explicitly.
        "substeps": ["S2.1 大纲生成", "S2.2 大纲审①", "S2.3 大纲二次深化",
                     "S2.4 大纲审②", "S2.5 冻结"],
        "steps": ["freeze_bid"],
        "depends": ["config/需求清单.json", "config/需求清单.md", "config/项目约束.json", "config/项目配置.json"],
        "products": ["config/大纲.md", "config/要素大纲对照.json", "config/事实基线.json",
                     "config/事实基线.md", "config/评审索引表.md", "config/流程冻结.json"],
        "gates": [("check_outline_coverage", [], False),
                  ("check_refined_outline", [], False),
                  ("freeze_bid", ["--check"], False)],
    },
    "s3": {
        "name": "撰写与配图（两遍生成）",
        "substeps": ["S3.1 正文、表格、图位及图片提示词完成",
                     "S3.2 干净上下文AI审查打分", "S3.3 原文精修一次整改",
                     "S3.4 按修订提示词生图并机械核验"],
        "steps": ["build_writing_tasks", "build_packs", "build_point_to_point", "insert_point_to_point",
                  "assemble_subsections", "gen_image", "insert_screenshots"],
        "depends": ["config/深化大纲.md", "config/大纲.md", "config/需求清单.json", "config/项目约束.json", "config/项目配置.json", "config/配图图谱.json",
                    "config/要素大纲对照.json", "config/事实基线.json", "config/事实基线.md", "config/评审索引表.md", "config/流程冻结.json"],
        # 复用既有成稿记录作为S3产物；完成标志及待处理状态仍由原检查器核验，
        # 不新增评分字段、分数阈值或另一套审查闸。
        "products": ["草稿/*.md", "config/成稿审查.json"],
        # S3 的草稿级闸由 verify_bid 聚合统一跑（compliance/厚度/公式/配图/跨域/图前说明/
        # 深化正文覆盖/串味…），此处不重复串，只声明聚合器。
        "aggregated_by": "verify_bid",
        "gates": [],
    },
    "s4": {
        "name": "装配与渲染",
        "steps": ["generate_docx.js", "compress_image", "assemble_into_framework", "assemble_tech_sections",
                  "formula.js", "fill_template"],
        "depends": ["草稿/*.md", "config/格式配置.json", "config/项目配置.json",
                    "inputs/**/*.docx", "输入/**/*.docx"],
        "products": ["输出/*.docx"],   # 无 docx → 未装配渲染，不得 PASS（治"S4 空过"）
        # S4 的 docx 级闸（编号自洽/表头一行率/装配完整性）亦由 verify_bid 聚合。
        "aggregated_by": "verify_bid",
        "gates": [],
    },
    "s5": {
        "name": "验收与交付",
        # compare_with_reference 是【对标报告】(需章节号、不返非零)，非硬闸——登记为 step，不作 gate。
        "steps": ["docx_to_md", "docx_replace", "compare_with_reference", "audit_materials"],
        "depends": ["草稿/*.md", "输出/*.docx", "输出/*.format.json", "config/项目约束.json",
                    "config/格式配置.json", "inputs/**/*.docx", "输入/**/*.docx"],
        "products": ["输出/*.docx"],
        # verify_bid owns the single lightweight completed-draft review check;
        # keeping it out of this list avoids running the editorial check twice.
        "gates": [("verify_bid", [], True)],
    },
}

def aggregated_in_verify() -> set[str]:
    """扫 verify_bid.py 实际引用的闸（import + subprocess "x.py"）派生聚合集合——
    【不手工维护、不会与实现漂移】(Codex P1-4)：删了某闸的调用，集合自动缩，
    孤儿自检立刻把它标为孤儿；手工集合里写了却没真调用也不会假绿。"""
    try:
        src = (SCRIPT_DIR / "verify_bid.py").read_text(encoding="utf-8")
    except OSError:
        return set()
    names = set(re.findall(r'["\'](\w+)\.py["\']', src))              # subprocess "check_x.py"
    names |= set(re.findall(r'\bfrom\s+(\w+)\s+import\b', src))       # from check_x import
    names |= set(re.findall(r'\bimport\s+(\w+)\b', src))              # import check_x
    return {n for n in names if (n.startswith(("check_", "verify_")) or n == "leak_words")
            and (SCRIPT_DIR / (n + ".py")).is_file()}
# 钩子/软验收/预检——经钩子或 skill 阶段触发，非 run 直接编排（登记为"非阶段强制"）。
NON_STAGE = {
    "check_draft_scope",     # hook_draft_scope 挂钩
    "check_bid_maturity",    # 软验收，只建议
    "check_substance",       # 软验收，只建议
    "harness_doctor",        # 预检辅助
}


def all_gate_scripts() -> set[str]:
    """所有"闸"脚本：check_* / verify_* / leak_words。"""
    out = set()
    for p in SCRIPT_DIR.glob("check_*.py"):
        out.add(p.stem)
    for p in SCRIPT_DIR.glob("verify_*.py"):
        out.add(p.stem)
    out.add("leak_words")
    return out


def staged_gate_scripts() -> set[str]:
    out = set()
    for st in STAGES.values():
        for (script, _args, _f) in st["gates"]:
            out.add(script)
    return out


def orphan_gates() -> list[str]:
    """既未挂阶段、又未被 verify_bid 聚合、又非钩子/软验收 → 孤儿（组件没起作用）。"""
    covered = staged_gate_scripts() | aggregated_in_verify() | NON_STAGE
    return sorted(g for g in all_gate_scripts() if g not in covered)


# 全组件孤儿自检（P2-3）：不止闸，所有脚本都须"起作用"——挂阶段/被聚合/是钩子/被别的脚本 import/
# 被 skill 调用，才算归位。基础库与本入口显式豁免。
_INFRA_EXEMPT = {"_paths", "load_config", "harness_run", "harness_start", "figure_plan",
                 "project_route", "build_figure_baseline"}   # 基础层/工具，被 import 或离线运行


def all_component_scripts() -> set[str]:
    return {p.stem for p in SCRIPT_DIR.glob("*.py") if p.stem != "__init__"} | \
           {p.name for p in SCRIPT_DIR.glob("*.js")}


def staged_step_scripts() -> set[str]:
    out = set()
    for st in STAGES.values():
        out |= set(st.get("steps", []))
    return out


def _imported_scripts(paths=None) -> set[str]:
    """被【别的脚本】import 的模块名（库/被复用件即算起作用）。"""
    out = set()
    for p in paths if paths is not None else SCRIPT_DIR.glob("*.py"):
        try:
            src = p.read_text(encoding="utf-8")
        except OSError:
            continue
        out |= set(re.findall(r'\bimport\s+(\w+)', src))
        out |= set(re.findall(r'\bfrom\s+(\w+)\s+import', src))
    return out


def _skill_referenced() -> set[str]:
    """被 skills/**/*.md 提名调用的脚本（散文式编排里"起作用"的组件）。"""
    skills = HARNESS_ROOT / "skills"
    if not skills.exists():
        return set()
    blob = ""
    for md in skills.rglob("*.md"):
        try:
            blob += md.read_text(encoding="utf-8")
        except OSError:
            pass
    return {name for name in all_component_scripts()
            if name in blob or name.replace(".js", "") in blob}


def orphan_components() -> list[str]:
    """所有脚本里【没起作用】的（既没挂阶段/聚合/钩子，也没被 import，也没被 skill 调用）。"""
    covered = (staged_gate_scripts() | aggregated_in_verify() | staged_step_scripts()
               | NON_STAGE | _INFRA_EXEMPT | _imported_scripts() | _skill_referenced())
    covered |= {n for n in all_component_scripts() if n.startswith("hook_")}
    return sorted(s for s in all_component_scripts() if s not in covered)


def _fingerprint(specs: list[str]) -> str:
    """给定相对路径/glob 列表 → 其命中文件的【内容哈希】（非 mtime）。排除门禁清单自身。"""
    import hashlib
    h = hashlib.sha256()
    files: list[Path] = []
    for spec in specs:
        for p in sorted(DATA_ROOT.glob(spec)):
            if p.is_file() and p.name != MANIFEST.name:
                files.append(p)
            elif p.is_dir():
                files += [q for q in sorted(p.rglob("*")) if q.is_file() and q.name != MANIFEST.name]
    for f in sorted(set(files)):
        h.update(str(f.relative_to(DATA_ROOT)).encode())
        try:
            h.update(f.read_bytes())
        except OSError:
            h.update(b"<unreadable>")
    return h.hexdigest()[:16]


def _stage_fingerprint(stage: str) -> str:
    """阶段指纹 = 该阶段 depends（上游输入）+ products（自身产物）的内容哈希。
    分阶段作用域——改草稿只动 s3+ 的指纹、不误伤 s0/s1/s2（P1-3）。"""
    st = STAGES[stage]
    return _fingerprint(list(st.get("depends", [])) + list(st.get("products", [])))


def check_products(stage: str) -> list[str]:
    """校验阶段产物存在且非空。返回缺失/空产物列表（空=全部就绪）。"""
    missing = []
    for spec in STAGES[stage].get("products", []):
        if "*" in spec:
            hits = [p for p in DATA_ROOT.glob(spec) if p.is_file() and p.stat().st_size > 0]
            if not hits:
                missing.append(spec + "（无非空匹配）")
        else:
            p = DATA_ROOT / spec
            if not p.exists() or p.stat().st_size == 0:
                missing.append(spec)
    return missing


def _checker_version() -> str:
    """checker 版本：harness 仓库短 sha（无 git 时回 'nogit'）。"""
    try:
        r = subprocess.run(["git", "-C", str(HARNESS_ROOT), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True)
        return r.stdout.strip() or "nogit"
    except Exception:
        return "nogit"


def load_manifest() -> dict:
    if MANIFEST.exists():
        try:
            return json.loads(MANIFEST.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {"stages": {}}


def save_manifest(m: dict) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")


# 阶段依赖：进入某阶段前，其前置阶段须已 PASS（有闸的阶段才纳入门控）。
STAGE_ORDER = ["s0", "s1", "s2", "s3", "s4", "s5"]


def prior_required(stage: str) -> list[str]:
    idx = STAGE_ORDER.index(stage)
    # 只门控"有闸"的前置阶段（无闸阶段无 PASS 概念、不阻断）
    return [s for s in STAGE_ORDER[:idx] if STAGES[s]["gates"] or STAGES[s].get("aggregated_by")]


def _prior_status(m: dict, pre: str, cur_checker: str, _seen=None) -> str:
    """阶段相对当前的有效状态：PASS / STALE / 非 PASS。分阶段指纹（P1-3）+【传递失效】（Codex P1-3）：
    自身 depends+products/代码变 → STALE；或任一【有闸前置阶段】非 PASS（含 STALE）→ 本阶段也 STALE，
    不因'自己产物表面没变'而虚假 fresh。"""
    rec = m["stages"].get(pre)
    if not rec or rec.get("result") != "PASS":
        return rec.get("result", "未运行") if rec else "未运行"
    if (rec.get("fingerprint") != _stage_fingerprint(pre)
            or rec.get("checker") != cur_checker
            or not rec.get("scripts_fp")
            or rec["scripts_fp"] != _scripts_fp(pre)):
        return "STALE"
    _seen = _seen or set()
    if pre in _seen:
        return "PASS"
    _seen.add(pre)
    for up in prior_required(pre):        # 传递：上游不 PASS → 本阶段 STALE
        if _prior_status(m, up, cur_checker, _seen) != "PASS":
            return "STALE"
    return "PASS"


# S0 抽取重试上限：同一阶段连续 FAIL 达上限后停下来向用户报告，防止"换个参数再跑"的盲目重试。
# 定位到抽取脚本真有缺陷时允许修（如叙述体需求抽不出）——但须按"扩既有件"修通用逻辑并补测试，
# 不许为让本项目过闸加项目特判或放宽判据。修完重跑（脚本指纹变化只多给一次重跑，累计 FAIL 不清零，累计 4 次一律拦）；
# 仍要越过须用户确认后 --force --reason 留痕。PASS 即清零。
RETRY_CAPPED = {"s0"}
RETRY_CAP = 2
RETRY_HARD_CAP = 4   # 累计 FAIL 达此数：无论脚本是否改过，一律须 --force --reason


def _scripts_fp(stage: str) -> str:
    """本阶段契约、编排器及本地代码依赖的内容指纹；未提交的修改也会使旧PASS失效。

    复用既有import/脚本引用扫描，只递归本阶段可达的本地Python/JS文件。
    聚合器也必须计入，避免S3/S4只登记verify_bid却不对其代码变化失效。
    """
    st = STAGES[stage]
    import hashlib
    names = set(st.get("steps", [])) | {g for g, _, _ in st.get("gates", [])}
    if st.get("aggregated_by"):
        names.add(st["aggregated_by"])
    files = {}

    def local_script(name):
        candidates = [SCRIPT_DIR / name] if name.endswith((".py", ".js")) else [
            SCRIPT_DIR / (name + ".py"), SCRIPT_DIR / (name + ".js")]
        return next((p for p in candidates if p.is_file()), None)

    pending = {p for name in names if (p := local_script(name)) is not None}
    while pending:
        path = pending.pop()
        if path.name in files:
            continue
        content = path.read_bytes()
        files[path.name] = content
        source = content.decode("utf-8")
        references = _imported_scripts([path])
        references |= set(re.findall(r'''["'](?:\./)?([\w-]+\.(?:py|js))["']''', source))
        references |= set(re.findall(r'''\brequire\s*\(\s*["']\./([\w-]+(?:\.js)?)["']\s*\)''', source))
        pending.update(p for name in references if (p := local_script(name)) is not None
                       and p.name not in files)
    # 编排器影响所有阶段的执行语义；只记录其内容，不扫描其中其他阶段的登记。
    runner = SCRIPT_DIR / "harness_run.py"
    if runner.is_file():
        files[runner.name] = runner.read_bytes()
    h = hashlib.sha256()
    h.update(json.dumps(st, ensure_ascii=False, sort_keys=True).encode() + b"\0")
    for name, content in sorted(files.items()):
        h.update(name.encode() + b"\0" + content + b"\0")
    return h.hexdigest()[:16]


def _same_attempt(stage: str, prev: dict) -> bool:
    # 旧记录无指纹时按"同一轮"处理，保持原有上限行为。
    return prev.get("scripts_fp") in (None, _scripts_fp(stage))


def retry_blocked(stage: str, m: dict) -> bool:
    prev = (m.get("stages") or {}).get(stage) or {}
    # 脚本指纹变化只换来"再跑一次"（跑后记录新指纹，同指纹即再拦）；累计次数不清零，达硬上限一律拦。
    if stage not in RETRY_CAPPED or prev.get("result") != "FAIL":
        return False
    if prev.get("fingerprint") and prev["fingerprint"] != _stage_fingerprint(stage):
        return False  # 已补正材料，可以提交新的检查。
    n = int(prev.get("fail_streak", 0))
    return n >= RETRY_HARD_CAP or (n >= RETRY_CAP and _same_attempt(stage, prev))


def next_fail_streak(stage: str, m: dict, ok: bool) -> int:
    if ok:
        return 0
    prev = (m.get("stages") or {}).get(stage) or {}
    if prev.get("fingerprint") and prev["fingerprint"] != _stage_fingerprint(stage):
        return 1
    # 材料相同时保留累计计数。
    return (int(prev.get("fail_streak", 0)) if prev.get("result") == "FAIL" else 0) + 1


def run_stage(stage: str, final: bool, force: bool, reason: str = "") -> int:
    st = STAGES[stage]
    m = load_manifest()
    cur_checker = _checker_version()

    # S5 终审必须 --final（否则警告不会升阻断，给出虚假 PASS）
    if stage == "s5" and not final and not force:
        print("⛔ s5 终审须带 --final（警告升阻断）。用 `run s5 --final`，或 --force 越过（留痕）。", file=sys.stderr)
        return 3

    if not force and retry_blocked(stage, m):
        prev = m["stages"][stage]
        print(f"⛔ {stage} 已连续 {prev.get('fail_streak')} 次 FAIL（上限 {RETRY_CAP}），停止重试，请向用户报告失败原因："
              f"缺失产物={prev.get('missing_products')}、闸={[g for g in prev.get('gates', []) if g.get('rc')]}。"
              f"\n   先判断是输入问题还是抽取脚本缺陷：输入问题→向用户报告；脚本缺陷→按通用逻辑修脚本并补测试"
              f"（禁止项目特判/放宽判据），修后重跑。仍需越过须用户确认后 --force --reason（留痕）。", file=sys.stderr)
        return 4

    # 门控：前置有闸阶段须 PASS 且未 stale
    if not force:
        for pre in prior_required(stage):
            status = _prior_status(m, pre, cur_checker)
            if status != "PASS":
                hint = "源/产物/代码已变，需重跑" if status == "STALE" else "未通过"
                print(f"⛔ 阶段门控：前置 {pre}（{STAGES[pre]['name']}）状态 {status}（{hint}），不得进入 {stage}。"
                      f"\n   先 `harness_run.py run {pre}`，或 --force 越过（留痕）。", file=sys.stderr)
                return 3

    # 绑定实际执行前的代码；执行期间换代码不能给新代码签发旧检查的PASS。
    scripts_fp = _scripts_fp(stage)
    # 产物契约：本阶段 steps 应产出的文件须存在且非空（缺=step 未执行 → 不得 PASS）
    miss_prod = check_products(stage)

    gates = list(st["gates"])
    agg = st.get("aggregated_by")
    if agg:
        gates.append((agg, [], True))   # 聚合器（如 verify_bid）作为该阶段的实际闸

    results = []
    hard_fail = False
    infra_fail = []
    for (script, extra, final_sensitive) in gates:
        path = SCRIPT_DIR / (script + ".py")
        if not path.exists():
            results.append({"gate": script, "rc": None, "note": "脚本缺失"})
            infra_fail.append(f"{script}(脚本缺失)")
            hard_fail = True                       # 缺闸 = 基础设施 FAIL，不得静默放行
            continue
        argv = [PY, str(path)] + extra
        if final and final_sensitive:
            argv.append("--final")
        print(f"\n▶ {stage} 闸：{script}{' --final' if (final and final_sensitive) else ''}")
        try:
            res = subprocess.run(argv, cwd=str(HARNESS_ROOT), capture_output=True, text=True)
        except Exception as e:                     # 无法加载/执行 = 基础设施 FAIL
            results.append({"gate": script, "rc": None, "note": f"执行异常:{e}"})
            infra_fail.append(f"{script}(执行异常)")
            hard_fail = True
            continue
        print("\n".join(res.stdout.splitlines()[-6:]))
        if res.returncode and res.stderr:
            print("\n".join(res.stderr.splitlines()[-8:]), file=sys.stderr)
        results.append({"gate": script, "rc": res.returncode})
        if res.returncode != 0:
            hard_fail = True

    if _scripts_fp(stage) != scripts_fp:
        infra_fail.append("阶段执行期间代码已变更，须重新运行")
        hard_fail = True

    # 结果：产物缺失 或 任一闸/基础设施 FAIL → FAIL
    ok = (not miss_prod) and (not hard_fail)
    result = "PASS" if ok else "FAIL"
    rec = {"result": result, "ts": int(time.time()), "checker": cur_checker,
           "fingerprint": _stage_fingerprint(stage), "final": bool(final), "gates": results,
           "missing_products": miss_prod, "infra_fail": infra_fail}
    if force:
        rec["forced"] = {"reason": reason or "(未填原因)",
                         "bypassed_prior": {pre: _prior_status(m, pre, cur_checker)
                                            for pre in prior_required(stage)}}
    rec["fail_streak"] = next_fail_streak(stage, m, ok)
    rec["scripts_fp"] = scripts_fp
    m["stages"][stage] = rec
    save_manifest(m)

    if miss_prod:
        print(f"\n❌ 产物缺失（step 未执行？）：{'、'.join(miss_prod)}")
    if infra_fail:
        print(f"❌ 基础设施 FAIL：{'、'.join(infra_fail)}")
    print(f"{'✅' if ok else '❌'} {stage}（{st['name']}）门禁：{result}"
          f"{'（--force 越过前置）' if force else ''} → {MANIFEST.relative_to(DATA_ROOT)}")
    return 0 if ok else 2


# ── 单一真源契约哨兵（R7）───────────────────────────────────────────────
# 共享产物由一个脚本产、多个脚本消费；改产生器格式若没追下游消费者，闸会静默空转
# （记忆教训：升级渲染没同步反解、闸建了没进流水线）。这里登记每个单一真源产物【消费者读的
# 必备形状】，`--map` 时对当前项目实际产物做哨兵校验，断链即报——把"格式漂移"从静默变可见。
CONTRACTS: dict[str, dict] = {
    "config/门禁清单.json": {
        "producer": "harness_run", "consumers": ["harness_run", "hook_flow_guard"],
        "check": lambda d: isinstance(d, dict) and isinstance(d.get("stages"), dict),
        "expect": "顶层 stages{<阶段>:{result,fingerprint,checker}}",
    },
    "config/需求清单.json": {
        "producer": "extract_requirements", "consumers": ["check_outline_coverage", "verify_bid"],
        "check": lambda d: isinstance(d, list) and all(isinstance(m, dict) and "module" in m and "功能子项" in m for m in d),
        "expect": "[{module, 功能子项:[{name,desc}]}]",
    },
    "config/项目约束.json": {
        "producer": "extract_constraints", "consumers": ["check_outline_coverage", "check_compliance"],
        "check": lambda d: isinstance(d, dict) and isinstance(d.get("constraints"), list)
                 and all(isinstance(c, dict) and isinstance(c.get("category"), list) for c in d["constraints"]),
        "expect": "{summary, constraints:[{category:[..], modality, value}]}",
    },
}


def contract_breaks() -> list[str]:
    """对当前项目【已存在】的单一真源产物做契约哨兵校验；返回断链描述（空=契约完好）。
    产物不存在不算断（那是 check_products 的活）；存在但消费者必备形状缺失/变了才报。"""
    out: list[str] = []
    for rel, c in CONTRACTS.items():
        p = DATA_ROOT / rel
        if not p.exists():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            out.append(f"{rel}：无法解析（{e.__class__.__name__}）——消费者 {'/'.join(c['consumers'])} 将空转")
            continue
        try:
            ok = bool(c["check"](data))
        except Exception:
            ok = False
        if not ok:
            out.append(f"{rel}：形状不符消费者契约（期望 {c['expect']}）——产生器 {c['producer']} 改了格式没追 {'/'.join(c['consumers'])}")
    return out


def cmd_map() -> int:
    print("harness 阶段映射（单一真源）\n" + "=" * 56)
    for s in STAGE_ORDER:
        st = STAGES[s]
        gates = [g[0] for g in st["gates"]]
        if st.get("aggregated_by"):
            gates.append(f"{st['aggregated_by']}(聚合)")
        print(f"\n【{s}】{st['name']}")
        print(f"  闸  : {'、'.join(gates) if gates else '—（steps 由 agent 执行）'}")
        if st.get("substeps"):
            print(f"  子步: {' → '.join(st['substeps'])}")
        print(f"  登记组件: {'、'.join(st['steps']) if st['steps'] else '—'}")
    print("\n" + "-" * 56)
    agg = aggregated_in_verify()
    print(f"verify_bid 聚合的闸（{len(agg)}·扫源码派生）：{'、'.join(sorted(agg))}")
    print(f"非阶段强制（钩子/软验收/预检）：{'、'.join(sorted(NON_STAGE))}")
    orphans = orphan_gates()
    comp_orphans = orphan_components()
    print("-" * 56)
    if orphans:
        print(f"❌ 孤儿闸 {len(orphans)}（未挂阶段、未被聚合、非钩子——组件没起作用，须归位）：{'、'.join(orphans)}")
    else:
        print(f"✅ 闸孤儿自检通过：全部 {len(all_gate_scripts())} 个闸均已归位（阶段/聚合/钩子）。")
    if comp_orphans:
        print(f"❌ 孤儿组件 {len(comp_orphans)}（脚本没起作用：未挂阶段/聚合/钩子、未被 import、未被 skill 调用）：{'、'.join(comp_orphans)}")
    else:
        print(f"✅ 全组件孤儿自检通过：{len(all_component_scripts())} 个脚本均有归属（阶段/聚合/钩子/被import/被skill调用）。")
    print("归属检查为静态接线核对，不证明本次已执行；实际检查结果以门禁清单的gates及代码指纹为准。")
    # 单一真源契约哨兵（R7）：共享产物形状是否仍符消费者所读
    contracts = contract_breaks()
    if contracts:
        print(f"❌ 单一真源契约断链 {len(contracts)}（产生器改了格式没追消费者，闸将静默空转）：")
        for c in contracts:
            print(f"   · {c}")
    else:
        print(f"✅ 单一真源契约哨兵通过：{len(CONTRACTS)} 个共享产物形状均符消费者契约（不存在的产物不计）。")
    return 1 if (orphans or comp_orphans or contracts) else 0


def cmd_status() -> int:
    m = load_manifest()
    print(f"门禁清单：{MANIFEST}")
    if not m["stages"]:
        print("（尚无阶段运行记录）")
        return 0
    cur_checker = _checker_version()
    for s in STAGE_ORDER:
        rec = m["stages"].get(s)
        if rec:
            ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(rec.get("ts", 0)))
            eff = _prior_status(m, s, cur_checker)   # 含传递失效
            stale = rec.get("result") == "PASS" and eff == "STALE"
            flag = " ⚠STALE(依赖/上游/代码已变，需重跑)" if stale else ""
            forced = " ⟨forced⟩" if rec.get("forced") else ""
            print(f"  {s} {STAGES[s]['name']:14s} {rec['result']:5s}  @{ts}  checker={rec.get('checker')}{forced}{flag}")
        else:
            print(f"  {s} {STAGES[s]['name']:14s} —未运行")
    return 0


def _final_docx() -> Path | None:
    """解析唯一最终交付件：输出/<整本输出名>（默认 投标文件（技术标已填）.docx）。
    存在且非空才返回。分章式无单一整本时返回 None（release 会提示先装配）。"""
    try:
        from project_route import load_project_config
        cfg = load_project_config(DATA_ROOT)
    except Exception:
        cfg = {}
    name = cfg.get("整本输出名") or "投标文件（技术标已填）.docx"
    p = DATA_ROOT / "输出" / name
    return p if p.exists() and p.stat().st_size > 0 else None


def release_blockers(m: dict, cur_checker: str) -> list[str]:
    """发布拦阻项：上游有闸阶段非 PASS/被 force、或整本未装配。空=可进入终审重跑。"""
    blockers = []
    for s in STAGE_ORDER[:-1]:
        if not (STAGES[s]["gates"] or STAGES[s].get("aggregated_by")):
            continue
        st = _prior_status(m, s, cur_checker)
        if st != "PASS":
            blockers.append(f"{s}({STAGES[s]['name']})={st}")
        elif (m["stages"].get(s) or {}).get("forced"):
            blockers.append(f"{s}({STAGES[s]['name']})=forced·不可发布")
    if _final_docx() is None:
        blockers.append("整本 docx 未装配（先 assemble_into_framework 出 输出/<整本输出名>）")
    return blockers


def cmd_release() -> int:
    """交付边界（Codex P1-2）：只有【上游 s0..s4 全 PASS+fresh+未 force、整本已装配、s5 终审通过】
    才发布——重跑终审、把唯一最终件拷进 release/、写不可被普通阶段 PASS 冒充的发布清单。
    --force 不产生可发布状态（forced 上游一律拒发）。"""
    import shutil
    import hashlib
    m = load_manifest()
    cur_checker = _checker_version()
    blockers = release_blockers(m, cur_checker)
    final = _final_docx()
    if blockers:
        print("⛔ 不可发布：\n  " + "\n  ".join(blockers)
              + "\n  发布要求上游全部 PASS+未 force、整本已装配；--force 越过的阶段不能进入发布。", file=sys.stderr)
        return 2
    # 3. 重跑 s5 终审（fresh，不许 force）
    print("▶ release：重跑 s5 终审（--final）")
    if run_stage("s5", final=True, force=False) != 0:
        print("⛔ s5 终审未通过，不发布。", file=sys.stderr)
        return 2
    # 4. 拷贝最终件 + 写发布清单（记全阶段指纹与最终件哈希，手改可被后续核出）
    reldir = DATA_ROOT / "release"
    reldir.mkdir(exist_ok=True)
    fhash = hashlib.sha256(final.read_bytes()).hexdigest()[:16]
    shutil.copy2(final, reldir / final.name)
    relman = {"released": True, "ts": int(time.time()), "checker": cur_checker,
              "final_docx": final.name, "final_hash": fhash,
              "stage_fingerprints": {s: _stage_fingerprint(s) for s in STAGE_ORDER
                                     if (STAGES[s]["gates"] or STAGES[s].get("aggregated_by"))}}
    (reldir / "发布清单.json").write_text(json.dumps(relman, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n✅ 已发布 → release/{final.name}（hash {fhash}）\n   发布清单：release/发布清单.json（记全阶段指纹，上游任一变动即可核出）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="harness 阶段编排入口")
    ap.add_argument("--map", action="store_true", help="打印阶段映射 + 孤儿自检")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="运行某阶段的闸")
    r.add_argument("stage", choices=STAGE_ORDER)
    r.add_argument("--final", action="store_true", help="终审级：警告升阻断")
    r.add_argument("--force", action="store_true", help="越过阶段门控（留痕）")
    r.add_argument("--reason", default="", help="--force 时的原因（写入门禁清单审计）")
    r.add_argument("--dry-run", action="store_true", help="只显示子步骤、闸和产物，不执行或写门禁清单")
    sub.add_parser("status", help="查看各阶段门禁状态")
    sub.add_parser("map", help="打印阶段映射 + 孤儿自检")
    sub.add_parser("release", help="交付边界：上游全过才发布，拷入 release/ 并写发布清单")
    a = ap.parse_args()

    if a.map or a.cmd == "map":
        return cmd_map()
    if a.cmd == "status":
        return cmd_status()
    if a.cmd == "run":
        if a.dry_run:
            stage = STAGES[a.stage]
            print(f"{a.stage.upper()} {stage['name']}（dry-run，不执行闸、不写文件）")
            for step in stage.get("substeps", []):
                print("  " + step)
            for gate, extra, _ in stage["gates"]:
                print("  闸：" + " ".join([gate, *extra]))
            if stage.get("aggregated_by"):
                print("  聚合闸：" + stage["aggregated_by"])
            for name in stage.get("products", []):
                print("  产物：" + name)
            return 0
        return run_stage(a.stage, a.final, a.force, a.reason)
    if a.cmd == "release":
        return cmd_release()
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
