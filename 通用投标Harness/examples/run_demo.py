"""在临时目录运行合成技术标实例，保留文档和门禁记录供核对。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from docx import Document

ROOT = Path(__file__).resolve().parents[1]

OUTLINE = """# 技术方案

## 借阅管理

### 登记借用

### 办理归还
"""

DRAFT = """## 借阅管理

借阅登记以资产编号连接借用和归还两次操作。办理人员从可用清单选择设备，查看在库状态和既有记录，再按申请提交登记。归还时使用同一登记号查回原记录并记录实物核对结果，以便双方核对本次流转的起点与终点。

### 登记借用

办理人员选择资产编号后查看资产状态，确认在库后登记借用。系统保存资产编号和借用记录并返回登记号。若资产已被借出，页面显示当前记录，办理人员可据此核对使用情况，再决定是否更换设备。

### 办理归还

办理人员按登记号查询对应的借用记录，核对实物编号后办理归还。系统在同一记录内登记归还状态并更新可用清单。再次输入已归还的登记号可查看原归还记录，供使用双方核对归还情况。
"""


def materials(folder):
    folder.mkdir()
    tender = Document()
    tender.add_heading("设备借阅登记演示采购文件", 0)
    tender.add_paragraph("技术评分标准仅含借阅管理，共十分。考查登记借用、办理归还两项操作。")
    tender.save(folder / "招标文件.docx")
    spec = Document()
    spec.add_heading("设备借阅登记技术规范书", 0)
    table = spec.add_table(rows=0, cols=3)
    for row in [
        ("功能模块", "子功能", "功能描述"),
        ("借阅管理", "登记借用", "按资产编号登记借用，返回登记号。"),
        ("借阅管理", "办理归还", "按登记号核对设备，记录归还状态。"),
    ]:
        for cell, value in zip(table.add_row().cells, row):
            cell.text = value
    spec.save(folder / "技术规范书.docx")
    template = Document()
    template.add_heading("第一章 基本信息", 1)
    template.add_paragraph("公开演示框架")
    template.add_heading("第二章 技术方案", 1)
    template.add_paragraph("在此填写技术方案")
    template.save(folder / "技术框架.docx")


def main():
    if not (ROOT / "node_modules/docx/package.json").is_file():
        sys.exit("请先按 README 安装 Node 依赖。")
    work = Path(tempfile.mkdtemp(prefix="bid-demo-"))
    print(f"实例目录：{work}", flush=True)
    engine = work / "harness"
    shutil.copytree(ROOT / "lib/scripts", engine / "lib/scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("assets", "skills", "prompts", "node_modules"):
        (engine / name).symlink_to(ROOT / name, target_is_directory=True)
    source = work / "materials"
    materials(source)
    env = os.environ.copy()
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]

    def run(name, *args, expected=0):
        tool = "node" if name.endswith(".js") else sys.executable
        command = [tool, str(engine / "lib/scripts" / name), *args]
        print(f"\n> {name} {' '.join(args)}", flush=True)
        rc = subprocess.run(command, cwd=engine, env=env).returncode
        if rc != expected:
            sys.exit(f"{name} 返回 {rc}，预期 {expected}")

    run("harness_start.py", "--new", "借阅登记", "--from", str(source), "--grid", "国网")
    project = engine / (engine / ".current_project").read_text().strip()
    config = project / "config"
    path = config / "项目配置.json"
    cfg = json.loads(path.read_text())
    cfg.update({"项目名称": "设备借阅登记演示", "方案路由": "软件平台类", "范式": "B",
                "技术分总分": 10, "框架模板": "inputs/标书模板/技术框架.docx",
                "装配模式": "整本填充", "整本输出名": "借阅登记演示.docx",
                "点对点应答": {"启用": False, "依据": "演示采购文件仅要求编制技术方案"}})
    prefix, chapter = next(iter(cfg["章节"].items()))
    chapter.update({"评分": 10, "评分项标题": ["借阅管理"], "评分子项": ["登记借用", "办理归还"]})
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    run("extract_requirements.py")
    run("extract_constraints.py")
    run("harness_run.py", "run", "s0")
    run("project_route.py", "--check", "--json")
    run("harness_run.py", "run", "s1")
    (config / "大纲.md").write_text(OUTLINE, encoding="utf-8")
    run("freeze_bid.py", "--prepare")
    run("freeze_bid.py", "--freeze")
    run("harness_run.py", "run", "s2")
    (project / "草稿" / chapter["draft"]).write_text(DRAFT, encoding="utf-8")
    run("generate_docx.js", prefix)
    run("assemble_into_framework.py")
    output = project / "输出" / cfg["整本输出名"]
    body = "\n".join(p.text for p in Document(output).paragraphs)
    if not all(s in body for s in ("公开演示框架", "登记借用", "办理归还")) or "在此填写技术方案" in body:
        sys.exit("整本回读未能核对框架、两项响应或占位替换。")
    run("harness_run.py", "run", "s3", expected=2)
    manifest = json.loads((config / "门禁清单.json").read_text())
    if "config/成稿审查.json" not in manifest["stages"]["s3"]["missing_products"]:
        sys.exit("未记录缺少独立审查材料。")
    run("harness_run.py", "release", expected=2)
    print(f"\n验证完成。S0–S2 已通过，整本 Word 已回读，缺少成稿审查时发布受阻。\n预览：{output}")


if __name__ == "__main__":
    main()
