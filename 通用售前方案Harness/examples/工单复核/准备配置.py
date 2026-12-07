"""把合成材料写入刚创建的教学项目，只接受示例的原始脚手架。"""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[2]
active = (root / ".current_project").read_text(encoding="utf-8").strip()
project = root / "projects" / "工单复核演示"
if (root / active).resolve() != project.resolve():
    raise SystemExit("请先按 README 新建并选中工单复核演示项目。")
config = project / "配置" / "项目配置.json"
data = json.loads(config.read_text(encoding="utf-8"))
if data["报告标题"] != project.name or "待补" not in data["客户名称"]:
    raise SystemExit("仅可初始化未填写的教学项目。")
data.update({
    "客户名称": "虚构试点团队",
    "框架依据": "提交试点负责人决定复核范围与验收条件。",
    "参照案例说明": "本教学案例完全由合成交底编写，无外部参照件。",
    "案例标签": ["流程复核"],
    "测算章": {"启用": False, "理由": "交付范围仅为试点简报，实际工时须另行观察。"},
})
config.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
