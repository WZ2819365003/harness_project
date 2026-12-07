#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""契约完整性闸——文件被静默退回时立刻报出来。

为什么需要它：本轮实测踩过——一次文件恢复动作把已做的修正整批抹掉了：
骨架契约里「层 4 别名不得登记父节标题」的告诫没了（同一个坑因此踩第二次）、
口语词表的补充条目没了、草稿的书面语改写也没了。这些退回**没有任何提示**，
是靠跑总验收才发现的。

契约类文件是机制的载体，它们一旦被退回，闸就退化成摆设而没人知道。
本闸给每份契约记指纹，任何改动——无论有意还是恢复所致——都要被看见并明确接受。

用法:
    python3 lib/scripts/check_contract_integrity.py           # 检查
    python3 lib/scripts/check_contract_integrity.py --accept  # 把当前状态记为某集团线
退出码: 0 一致 / 1 指纹有变动（需人工确认后 --accept）/ 2 契约缺失或哨兵丢失
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT  # noqa: E402

STORE = HARNESS_ROOT / "assets" / "contracts" / ".fingerprints.json"

# 受保护的契约文件。新增契约时在此登记，否则它不受保护。
TRACKED = [
    "assets/contracts/口语词表.json",
    "assets/presets/生图范式.md",
    "assets/contracts/测算章骨架.json",
    "assets/contracts/报告体契约.md",
    "assets/contracts/报告框架与颗粒度.md",
    "docs/superpowers/specs/2026-07-31-harness-v2重构spec.md",
    "lib/scripts/generate_docx.js",
    "lib/scripts/_paths.py",
    "lib/scripts/build_cost_model.py",
    "lib/scripts/costmodel/compute.py",
    "assets/contracts/块级要素契约.md",
    "lib/scripts/check_granularity.py",
    "lib/scripts/hook_granularity.py",
    "skills/逐块撰写/SKILL.md",
    "skills/逐块撰写/prompts/写作子代理.md",
    "skills/逐块撰写/prompts/要素审子代理.md",
    "lib/scripts/check_report_style.py",
    "lib/scripts/docx_to_md.py",
    "lib/scripts/extract_review_notes.py",
    "skills/意见回流/SKILL.md",
    "assets/contracts/闸清单.json",
    "assets/contracts/颗粒度基准.json",
    "lib/scripts/build_threshold_table.py",
    "lib/scripts/build_feedback_ledger.py",
    "skills/方案总纲/SKILL.md",
    "lib/scripts/mdblocks.py",
    "lib/scripts/formula.js",
    "lib/scripts/check_formula_sanity.py",
    "lib/scripts/check_fact_safety.py",
    "lib/scripts/release.py",
    "lib/scripts/hook_report_style.py",
    "lib/scripts/hook_colloquial.py",
    "lib/scripts/check_layout.py",
    "lib/scripts/hook_formula.py",
    "lib/scripts/gen_image.py",
    "skills/AI生图/SKILL.md",
    "lib/scripts/check_wiring.py",
    "lib/scripts/project_schema.py",
    "lib/scripts/new_project.py",
    "lib/scripts/harness_doctor.py",
    "lib/scripts/slice_case.py",
    "lib/scripts/fetch_reference.py",
    "lib/scripts/retrieve_format_reference.py",
    "skills/逐块撰写/prompts/对标审子代理.md",
    "lib/scripts/harness_run.py",
    "lib/scripts/hook_flow_guard.py",
    "lib/scripts/hook_bash_draft_guard.py",
    "lib/scripts/hook_skill_match.py",
    "lib/scripts/hook_stop_dryrun.py",
    "lib/scripts/project_config.py",
    "lib/scripts/check_figure_coverage.py",
    "lib/scripts/figure_plan.py",
    "lib/scripts/build_figure_baseline.py",
    "lib/scripts/check_page_budget.py",
    "lib/scripts/measure_against_anchor.py",
    "lib/scripts/check_case_reference.py",
    "lib/scripts/check_draft_sync.py",
    "lib/tests/fixtures/近形放行.json",
    "lib/scripts/check_formula_syntax.py",
    "lib/scripts/check_numeric_consistency.py",
    "lib/scripts/formula_kit/FORMULA_KIT_VERSION",
    "lib/scripts/kb_vendor/KB_VENDOR_VERSION",
    "assets/presets/测算预设/公开教学.json",
]

# 契约里必须存在的关键约定。文件哈希变了不一定是坏事（可能是正常增补），
# 但这些句子消失了就是机制被退回——它们是踩过坑之后写进去的。
SENTINELS = {
    "lib/scripts/gen_image.py": [
        ('不读 .current_project', '项目根由草稿路径反推'),
        ('章内全部图标记', '序号口径＝generate_docx 的图注计数器，--apply 幂等靠它'),
        ('密钥只从环境读', 'key 不落盘'),
    ],
    "skills/逐块撰写/prompts/写作子代理.md": [
        ('写法内核', 'v2 的分水岭：要素齐全不等于扎实'),
        ('参照≠抄，判据是机械的', '连续 6 字 + 论证路径同构，对标审逐句比对'),
        ('逐段报数再求和', '自报字数曾失信 60%'),
    ],
    "skills/逐块撰写/prompts/对标审子代理.md": [
        ('别手软', '对标审是质量闸，差不多不是结论'),
        ('参照≠抄', '红线第 8 项'),
    ],
    "lib/scripts/check_wiring.py": [
        ('说了没建', '幽灵扫描：注释/契约引用了不存在的开关、脚本、规则名'),
    ],
    "docs/superpowers/specs/2026-07-31-harness-v2重构spec.md": [
        ('六个子命令', 'codex 指出 CLI 计数错误后的更正'),
        ('必选 9 层＋可选 1 层', 'codex 指出层数计数错误后的更正'),
        ('测算模型：两层合并', 'codex 指出 load_config 合并层数写错后的更正'),
        ('图表数量**仅作参考，不写入契约**', '用户明确图表个数不作硬性要求'),
    ],
    "lib/scripts/generate_docx.js": [
        ('规范整数字符串', '≥10 章的项目曾因 JS 对象键顺序静默错序：第十章跑到最前，同步闸与编号闸都发现不了'),
        ('docx-cn 体例', '公式块须渲染成 算式+式号+其中+符号表，不是一行居中文字'),
        ('insideHorizontal/insideVertical', '只给四周边框时 docx-js 仍会画默认内框线'),
        ('优先取"存在且非空"的那个', '空 config/ 顶掉 配置/ 致出件报「缺章节段」'),
        ('只在表注显式声明', '数值着色全局生效会把中性数字也染上'),
        ('覆盖守卫已移交', '守卫必须在原子移入前查 输出/ 目标，长在生成器里会检查错对象'),
    ],
    "lib/scripts/check_colloquial.py": [
        ('中文正式报告不用粗体强调论点', '认可稿 0.0~0.1/千字，本方案曾达 8.5'),
        ('那是导览不是叙述', '自指闸的判据：本节/本维度作主语是导览'),
        ('「本方案/本项目」作行动主体不在此列', '别把正常用法一起禁掉'),
    ],
    "lib/scripts/check_granularity.py": [
        ('层级以编号段数为准', '成品转出的 md 把 3.3 与 3.3.1 压成同级，不派生会把父节当叶子'),
        ('列表符号只剥不跳', '转换稿把整段正文渲染成 `- 段落`，跳过会漏掉大半正文'),
        ('下限必须低到不会把认可稿判成不合格', '阈值标定的根本约束，改阈值时先重跑标定'),
        ('闸在帮倒忙，这比闸缺席更糟', '分量分档的由来，删掉就会重蹈单向加压'),
    ],
    "skills/逐块撰写/SKILL.md": [
        ('全新上下文', '主代理长上下文顺写会越写越薄，这是本 skill 唯一要解决的事'),
        ('不能跳、不能反序', '颗粒度闸→口语闸→要素审的顺序'),
        ('不许自拟精简版 prompt', '投标实测：压缩契约诱导子代理写成堆叠形态，45 处返工'),
    ],
    "lib/scripts/hook_flow_guard.py": [
        ('不另抄一份阶段表', '判据真源在 harness_run 的 DRAFT_DEPENDS，钩子只 import'),
    ],
    "lib/scripts/hook_bash_draft_guard.py": [
        ('挂在文件变化上，不挂在工具名上', '挂工具名就只管用 Write 写的人'),
    ],
    "lib/scripts/check_report_style.py": [
        ('以下按顺序展开」照样能骗过判据', '总述判据不能收「如下/以下」，实测漏过'),
        ('认可稿通篇零图', '配图密度只能是提示级且须由项目配置开关'),
        ('向前指路', '详见第X章是报告惯例，不在拦截之列——去掉这条会误伤'),
        ('它们是一张表的两半', '[TABLE:名] 与表体不合并，每张表都会被自己的表体判成连排'),
        ('三项独立判', '厚度/相关性/有无三者不能串在 else 分支里，否则薄且跑题只报一条'),
        ('数量对上、位置也对，但对象不同', '总述判据的残留假通过，明确交要素审，别以为闸兜得住'),
    ],
    "lib/scripts/mdblocks.py": [
        ('不跨进子节取正文', '父节没写引子却判通过——引子搜索的作用域缺陷'),
        ('30 字的引子会被归成', '按单行字数分类会把薄引子判成完全缺失，升阻断即批量误阻断'),
        ('未闭合', '围栏不闭合会静默吞掉后面的正文，必须报错'),
        ('表头是结构不是内容', '表格文字量只数数据行'),
    ],
    "lib/scripts/check_fact_safety.py": [
        ('不是数值本身', '判据是引用语气，扫所有数字会让闸变噪声源（实测 114 个候选）'),
        ('机器只判"登记了没有"', '未登记项无法先验分类，分类由人在登记时完成'),
        ('没有证据的登记等于把编造合法化', '每类必填对应的证据字段'),
    ],
    "lib/scripts/hook_report_style.py": [
        ('判据只有一份', '钩子调闸+按清单过滤，两处各写一份迟早各说各话'),
        ('很快就会有人把钩子关掉', '提示类不阻断——一节本就可能分几次写完'),
    ],
    "lib/scripts/hook_granularity.py": [
        ('按退出码分流，不解析输出内容', '数 `·` 行会让配置损坏这类执行错误静默放行'),
    ],
    "lib/scripts/check_layout.py": [
        ('命名巧合不是机制保证', '删自动快照前二次确认，未知目录按人工归档保护'),
        ('与用户要求正好相反', '保留个数与最低回滚数是两条判据，混成一条会一个都不删'),
    ],
    "lib/scripts/hook_formula.py": [
        ('本质是**跨公式**判据', '只挂 symbol_undefined，其余三类单文件判不准'),
        ('钩子只消费退出码', '按 stdout 内容判会让执行错误静默放行——实测确认'),
    ],
    "skills/逐块撰写/prompts/要素审子代理.md": [
        ('闸判不了，只能你判', '六项语义判断，第 4、5 两项完全没有闸'),
        ('必须逐项作答', '允许只回「✅ 通过」等于让唯一的语义防线可被一键跳过'),
        ('判据比问题浅一层', '合段/表格用法做成闸只能判段长与行数，那是又一次浅一层'),
    ],
    "lib/scripts/release.py": [
        ('全仓库唯一向 `输出/` 写入的组件', '生成器结构性不能写正式输出'),
        ('没有 `FORCE_OVERWRITE`', '守卫拦住时唯一出路是回流——那条旁路毁过整轮 25 条意见'),
        ('放生成前会阻断首次出件', 'check_draft_sync 必须排在生成之后'),
        ('失去保护对象', '守卫必须在原子移入前查 输出/ 目标'),
    ],
    "lib/scripts/formula.js": [
        ('移植自通用专利 Harness', '机制层照搬，不复用任何专利内容'),
        ('这样写出来是技术说明文', '判词：公式写成一行普通文字就不是公式了'),
        ('formula_kit/formula.js', '渲染器真源在共用模块，本文件只转发'),
    ],
    "lib/scripts/check_formula_sanity.py": [
        ('输入层是重写的', '专利只认单行 [FORMULA:]，售前是多行围栏，不适配会静默假绿'),
        ('索引不是新符号', '不剥 i/j/k/t 会让闸变成噪声源'),
        ('`E/T` 得到的就是功率', '换算系数只在相乘时判，除法会误报'),
        ('大小写不归一', 'T 是总数、t 是序号，是标准约定'),
    ],
    "lib/scripts/docx_to_md.py": [
        ('升级渲染而不同步升级反解', '公式改真数学对象后 _math_text 必须同步扩展，否则回流断链'),
        ('只判标签存在会把整篇都当粗体', 'docx-js 对非粗体也写 <w:b w:val="false"/>'),
        ('表头的加粗由渲染端统一施加', '不剥掉的话每回流一次表头就多包一层 **'),
        ('剥掉渲染端派生的小节编号', '源码只写标题文字，编号自动派生'),
    ],
    "lib/scripts/extract_review_notes.py": [
        ('不能用', '意见里含全角括号会把正则截断，须按嵌套深度配对'),
        ('Word 另存后会把样式名改成', 'Heading1 会变成 1，只认前者会丢掉全部标题结构'),
    ],
    "skills/意见回流/SKILL.md": [
        ('按指纹认，不按文件名认', '输出/ 下同名文件多，认错会以为用户没改'),
        ('意见是**要执行的指令**，正文是**要保留的内容**', '混着回流会把意见灌进草稿'),
        ('报警是证据，不是误报', '曾把守卫报警当误报绕过，毁掉整轮 25 条意见'),
    ],
    "lib/scripts/_paths.py": [
        ('_DIR_ALIASES', '中英目录别名层，须与 generate_docx.js 的同名表保持同步'),
    ],
    "assets/contracts/颗粒度基准.json": [
        ('FLOORS', '三种报告类型均须声明篇幅下限'),
    ],
    "assets/contracts/报告体契约.md": [
        ('图表前后说明其用途与读法', '保留图文衔接要求'),
    ],
    "assets/contracts/测算章骨架.json": [
        ('结论与限制', '须说明结果的适用范围'),
    ],
}


def _selfcheck_tracked() -> list[str]:
    """TRACKED 重复登记。

    2026-08-20 之前这只有测试在拦，闸自己不查——而我在四轮里重复登记了**四次**。
    "测试能发现"和"机制能发现"是两回事：跑 npm test 才知道，等于把发现推迟到下一步。
    重复登记本身不致命（list 不像 dict 会丢东西），但它是**清单已经长到没人通读**的信号，
    而下一个症状就是 SENTINELS 那种会静默丢弃的重复。
    """
    import ast
    import collections
    src = Path(__file__).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "TRACKED":
            v = [e.value for e in node.value.elts]
            dup = [k for k, c in collections.Counter(v).items() if c > 1]
            return [f"TRACKED 重复登记「{k}」——加之前先看清单里有没有" for k in dup]
    return []


def _selfcheck_sentinels() -> list[str]:
    """SENTINELS 里同一文件出现两次 → Python 只留后者，前面那组静默失效。

    2026-08-19 实测踩到：新增「块级要素契约.md」「check_granularity.py」两个条目时
    与既有键撞了，槽4/清单型/事实防火墙/层级编号/列表只剥不跳/认可稿下限 六条哨兵
    一声不吭地不再检查，而完整性闸照样报绿。字面量重复靠读代码发现不了，只能由
    AST 解析源码自查——运行期的 dict 已经把重复吃掉了。
    """
    import ast
    import collections
    src = Path(__file__).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "SENTINELS":
            keys = [k.value for k in node.value.keys]
            dup = [k for k, c in collections.Counter(keys).items() if c > 1]
            return [f"SENTINELS 重复键「{k}」——前一组哨兵已被静默丢弃，须合并进同一个列表"
                    for k in dup]
    return []


def _check_threshold_table() -> list[str]:
    """契约里的阈值表与 颗粒度基准.json 不一致 → 机制已漂移。

    契约是给写作子代理看的，代码是执行值。两份手写数字必然漂移——
    实测：契约写 ≥3段/450字，代码按 2段/250字判，两边都以为自己对。
    """
    import subprocess
    proc = subprocess.run([sys.executable, str(Path(__file__).with_name("build_threshold_table.py")),
                           "--check"], capture_output=True, text=True)
    if proc.returncode == 0:
        return []
    return [ln.strip().lstrip("❌ ").strip()
            for ln in proc.stdout.splitlines() if "❌" in ln] or ["阈值表与真源不一致"]


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def _scan() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for rel in TRACKED:
        p = HARNESS_ROOT / rel
        out[rel] = {"存在": p.exists(), "sha": _sha(p) if p.exists() else None,
                    "字节": p.stat().st_size if p.exists() else 0}
    return out


def _check_sentinels() -> list[str]:
    lost: list[str] = []
    for rel, items in SENTINELS.items():
        p = HARNESS_ROOT / rel
        if not p.exists():
            continue
        # 归一化空白后再匹配：契约正文会按版面折行，
        # 「严禁编写任何\nPython…代码绘图」这类断行会让直接子串匹配误报。
        text = re.sub(r"\s+", "", p.read_text(encoding="utf-8"))
        for phrase, why in items:
            if re.sub(r"\s+", "", phrase) not in text:
                lost.append(f"{rel}　丢失关键约定「{phrase}」——{why}")
    return lost


def main() -> int:
    cur = _scan()
    missing_files = [f"缺公开契约 {p}" for p, item in cur.items() if not item["存在"]]
    if missing_files:
        print("\n".join(missing_files))
        return 2
    lost = (_selfcheck_tracked() + _selfcheck_sentinels()
            + _check_sentinels() + _check_threshold_table())

    if "--accept" in sys.argv:
        if lost:
            print("❌ 存在关键约定丢失，不能直接接受为基线：")
            for x in lost:
                print(f"  · {x}")
            print("\n请先补回这些约定，再 --accept。")
            return 1
        STORE.write_text(json.dumps(
            {"记录日期": str(date.today()), "说明": "契约文件指纹基线，被改动即由本闸报出",
             "文件": cur}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"✅ 已记录 {len(cur)} 份契约的指纹基线 → {STORE.name}")
        return 0

    if not STORE.exists():
        print("⚠️  尚无指纹基线。确认当前契约状态无误后执行：")
        print("      python3 lib/scripts/check_contract_integrity.py --accept")
        return 1

    old = json.loads(STORE.read_text(encoding="utf-8"))["文件"]
    changed, missing, added = [], [], []
    for rel, now in cur.items():
        was = old.get(rel)
        if was is None:
            added.append(rel)
        elif was["存在"] and not now["存在"]:
            missing.append(rel)
        elif now["sha"] != was["sha"]:
            d = now["字节"] - was["字节"]
            changed.append(f"{rel}　{was['sha']}→{now['sha']}　字节 {d:+,}")

    print(f"\n🔒 契约完整性（基线 {json.loads(STORE.read_text(encoding='utf-8'))['记录日期']}）")
    print("─" * 56)
    for x in missing:
        print(f"  ❌ 缺失　{x}")
    for x in changed:
        print(f"  ⚠️  变动　{x}")
    for x in added:
        print(f"  ℹ️  新增未登记　{x}")
    for x in lost:
        print(f"  ❌ 退回　{x}")

    if not (missing or changed or added or lost):
        print(f"  ✅ {len(cur)} 份契约与基线一致")
        return 0

    print()
    if lost or missing:
        print("有契约被退回或丢失——机制已失效但闸不会自己报错，须先补回。")
        # 闸协议：机制载体丢失属执行错误级，返 2。旧实现与"指纹变动"同返 1，
        # 结果是"契约没了"和"契约改了一个字"在总验收里长得一样。
        return 2
    print("契约有变动。若是有意增补，确认无误后执行 --accept 更某集团线；")
    print("若是文件恢复所致，请对照 git 或备份把改动补回。")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:                       # noqa: BLE001
        # 闸协议（assets/contracts/闸协议.md）：未捕获异常必须归一为 2。
        # Python 未捕获异常本身返 1，会被聚合器读成"提示"——配置损坏、文件读不动
        # 这类执行错误于是静默降级成 WARN，闸看着绿其实根本没跑完。
        print(f"❌ {Path(__file__).stem} 执行错误：{type(e).__name__}: {e}")
        sys.exit(2)
