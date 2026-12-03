#!/usr/bin/env python3
"""【已退役·知识库接管】成品切参考语料的入口（知识库计划 v2 §9.2 / D2、D7）。

**现存参考语料冻结（D7，用户已批）**：`参考语料/` 下 6 个切片目录（天津生态城、综合能源智能管控平台、
源网荷储全景模拟平台、庐江虚拟电厂、标3_…、标5_…，共 834 份）**永不重切**——各项目 `映射表.md`
按 4 位序号锁定它们，而本切片器自己都复现不了部分现存语料（天津整体 +2，审查 B2）。知识库只登记
它们的 sha256 与来源，导出戳 `参考语料/KB_EXPORT_STAMP.json` 的 `frozen` 段供 `harness_doctor.py`
只读核对。真要重切，必须先走"序号重映射 + 映射表一致性闸"。`写法样板库/` 是人工维护的手写样板，照旧手改。

**新成品切成参考语料**改由知识库做（投标方言 = 本文件旧口径：只取段落，图/表用全角占位 ［图：］［表：］，
头注格式不变），写进**自己的新目录、从 0001 编号**，绝不往冻结目录追加：
  cd ../知识库抽取harness
  ./kb 入库 <成品.docx> --genre 投标技术标 --origin 投标          # 记下打印的 doc_id
  ./kb 元数据 设置 投标 <doc_id> '{"picked_as_final": false, "corpus_name": "<新目录名>"}'
  ./kb 导出 --target 投标 --write
（细节见下方 `KB_HINT`，CLI 打印的就是它。）

本文件的 CLI 只打印 `KB_HINT` 并 exit 2，**不切、不写任何文件**。下面的库函数原样保留、只读：
知识库 seed 核对冻结语料来源时按原口径 import `write_bid`（输出改到临时目录）与 `DEFAULT_SOURCES`，
测试按原口径 import `slice_doc`/`heading_level`——它们是旧口径的参照件，不是第二个生成入口；
`write_bid` 遇到知识库管理的语料根（有 KB_EXPORT_STAMP.json）一律拒写。

（以下为原文档说明）

把成品标书按段落（标题层级）切成一个个 md 文件，存到 参考语料/<成品名>/。

用途：新标书写每个单元前，通过【映射表】锁定到成品对应的某个 md 文件，直接引用它
当颗粒度与结构标尺（照其深度/结构写原创内容，不照搬）。文件化、可浏览、可在映射表里
用相对路径锁定，不依赖任何模糊检索。

产出：
  参考语料/<成品名>/0001_<标题>.md … 每个标题段一个 md（含来源/层级/路径注释 + 正文）
  参考语料/<成品名>/_索引.md         浏览/映射用：序号|层级|路径|字数|图|表|文件
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT  # noqa

# 框架自带的示例成品（旧 CLI 的开箱演示默认值）。CLI 退役后只剩一个用处：知识库 seed 核对冻结语料
# 来源时把它当候选之一（只读 import）。不要把真实项目路径写进默认值。
DEFAULT_SOURCES = [
    ("天津生态城", "examples/天津生态城_样例/投标文件（滨旅绿色智慧微网集群型虚拟电厂）V3-0601.docx"),
]
OUT_ROOT = HARNESS_ROOT / "参考语料"
KB_STAMP_NAME = "KB_EXPORT_STAMP.json"   # 知识库导出戳：有它的语料根归知识库管，write_bid 拒写

FIG_RE = re.compile(r"^\s*图\s?[\d\-—.]+")
TAB_RE = re.compile(r"^\s*表\s?[\d\-—.]+")
CJK_RE = re.compile(r"[一-鿿]")
SAFE_RE = re.compile(r'[\\/:*?"<>|\n\r\t　]+')
ARABIC_HEAD_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,5})[、.)．]?\s+\S+")
CHINESE_HEAD_RE = re.compile(r"^\s*(第[一二三四五六七八九十百]+[章节]|[一二三四五六七八九十]+、|（[一二三四五六七八九十]+）)\s*\S+")


def heading_level(style_name: str | None):
    s = style_name or ""
    if s.lower().startswith("heading") or s.startswith("标题"):
        m = re.search(r"(\d)", s)
        return int(m.group(1)) if m else 1
    return None


def inferred_heading_level(text: str) -> int | None:
    """识别没有 Word 标题样式、但正文以章节编号开头的常见标题。

    很多历史标书只做了视觉加粗或编号，没有真正套 Heading/标题样式。
    这里仅接受较短的独立行，降低把长正文列表项误判为标题的概率。
    """
    txt = text.strip()
    if not txt or len(txt) > 80:
        return None
    m = ARABIC_HEAD_RE.match(txt)
    if m:
        return min(m.group(1).count(".") + 1, 6)
    m = CHINESE_HEAD_RE.match(txt)
    if not m:
        return None
    token = m.group(1)
    if token.startswith("第") and token.endswith("章"):
        return 1
    if token.startswith("第") and token.endswith("节"):
        return 2
    if token.startswith("（"):
        return 2
    return 1


def slice_doc(name: str, path: Path) -> list[dict]:
    try:
        import docx  # 延迟导入：退役后的 CLI 只打印提示，不该因缺 python-docx 先崩
    except ImportError as e:
        raise ModuleNotFoundError("需要 python-docx：pip install python-docx") from e
    d = docx.Document(str(path))
    segs: list[dict] = []
    stack: dict[int, str] = {}
    cur: dict | None = None

    def flush():
        nonlocal cur
        if cur:
            cur["chars"] = len(CJK_RE.findall(cur["body"]))
            segs.append(cur)
        cur = None

    for p in d.paragraphs:
        txt = p.text.strip()
        lv = heading_level((p.style.name or "") if p.style else "") or inferred_heading_level(txt)
        if lv:
            flush()
            for k in [k for k in stack if k >= lv]:
                del stack[k]
            stack[lv] = txt
            cur = {"level": lv, "title": txt, "path": [stack[k] for k in sorted(stack)],
                   "body": "", "figs": 0, "tabs": 0}
        elif cur is not None and txt:
            if FIG_RE.match(txt):
                cur["figs"] += 1
                cur["body"] += f"［图：{txt}］\n"
            elif TAB_RE.match(txt):
                cur["tabs"] += 1
                cur["body"] += f"［表：{txt}］\n"
            else:
                cur["body"] += txt + "\n"
    flush()
    return segs


def safe_name(s: str, n: int = 36) -> str:
    return (SAFE_RE.sub("", s).strip() or "段")[:n]


def write_bid(name: str, rel: str, min_chars: int) -> int:
    # D7 护栏：本函数会先删目标目录里的 *.md 再重写。知识库管理的语料根（冻结目录 + KB 新语料目录）一律拒写；
    # 知识库 seed 核对来源时会把 OUT_ROOT 改到临时目录再调，不受影响。
    if (OUT_ROOT / KB_STAMP_NAME).exists():
        raise RuntimeError(f"拒写 {OUT_ROOT / name}：该语料根由知识库导出管理（有 {KB_STAMP_NAME}）。"
                           "现存语料冻结不重切（D7）；新成品走 kb 入库/元数据/导出，见 slice_reference_to_md.KB_HINT")
    path = HARNESS_ROOT / rel
    if not path.exists():
        print(f"⚠ 跳过（不存在）：{rel}", file=sys.stderr)
        return 0
    segs = slice_doc(name, path)
    outdir = OUT_ROOT / name
    if outdir.exists():
        for f in outdir.glob("*.md"):
            f.unlink()
    outdir.mkdir(parents=True, exist_ok=True)
    rows, kept = [], 0
    for i, seg in enumerate(segs, 1):
        if seg["chars"] < min_chars and seg["figs"] == 0 and seg["tabs"] == 0:
            continue
        kept += 1
        fn = f"{i:04d}_{safe_name(seg['title'])}.md"
        crumb = " > ".join(seg["path"])
        md = (f"<!-- 成品:{name} | 层级:H{seg['level']} | 字数:{seg['chars']} "
              f"| 图:{seg['figs']} 表:{seg['tabs']} -->\n"
              f"# 路径：{crumb}\n\n{seg['body'].strip()}\n")
        (outdir / fn).write_text(md, encoding="utf-8")
        rows.append((i, seg["level"], crumb, seg["chars"], seg["figs"], seg["tabs"], fn))
    # 索引（映射表据此锁定 md）
    idx = [f"# {name} · 范例语料索引（共 {kept} 段）", "",
           "> 映射表里用 `参考语料/" + name + "/<文件>` 锁定到某段，写作时引用它当颗粒度标尺。", "",
           "| 序号 | 层级 | 路径 | 字数 | 图 | 表 | 文件 |", "|---|---|---|---|---|---|---|"]
    for i, lv, crumb, ch, fg, tb, fn in rows:
        idx.append(f"| {i} | H{lv} | {crumb} | {ch} | {fg} | {tb} | {fn} |")
    (outdir / "_索引.md").write_text("\n".join(idx) + "\n", encoding="utf-8")
    print(f"   {name}: 切出 {kept} 段 → 参考语料/{name}/（索引 _索引.md）")
    return kept


KB_HINT = """✋ slice_reference_to_md.py 已退役：参考语料由知识库抽取 Harness 管理（计划 v2 §9.2 / D2、D7）。
· 现存语料冻结、永不重切（D7）：参考语料/ 下 6 个切片目录（834 份）被各项目映射表按 4 位序号锁定，
  本切片器自己都复现不了部分现存语料（天津整体 +2）。真要重切，先走"序号重映射 + 映射表一致性闸"。
  写法样板库/ 是人工维护的手写样板，照旧手改（知识库只登记、不写）。
· 新成品切成参考语料（投标方言 = 旧口径；写进自己的新目录、从 0001 编号，绝不追加进冻结目录）：
    cd ../知识库抽取harness
    ./kb 入库 <成品.docx> --genre 投标技术标 --origin 投标 [--link]     # 记下打印的 doc_id
    ./kb 元数据 设置 投标 <doc_id> '{"picked_as_final": false, "corpus_name": "<新目录名>"}'
    ./kb 导出 --target 投标 --write                                  # 先不加 --write 看 dry-run
  注意「元数据 设置」整体覆盖：成品若是 projects/<项目>/输出/ 的终版、已被 ./kb seed --from 投标 选作
  密度输入（seed 打印 "<项目目录名> → <doc_id>"），要连同原键一起写：
    '{"route": "<路由>", "picked_as_final": true, "project": "<项目目录名>", "source_rel": "<相对投标根的 docx 路径>", "corpus_name": "<新目录名>"}'
  可选键 min_chars（碎段阈值，缺省 40）。导出后在 assets/参考语料清单.md 补登记一行（人工维护，知识库不写）。
· 核对：./kb 导出 --target 投标 --check；投标侧只读核对：python3 lib/scripts/harness_doctor.py（kb_frozen_changed）"""


def main() -> int:
    """已退役：只打印知识库的做法并 exit 2（不解析参数、不切、不写文件）。"""
    print(KB_HINT, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
