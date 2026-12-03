from __future__ import annotations

import os
import sys
import pathlib

HARNESS_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HARNESS_ROOT / "lib" / "scripts"))

# 各脚本在 import 时就解析 DATA_ROOT；收集期不钉住，就会读到 .current_project
# 指向的真实项目（其黑名单、配置会混进夹具用例）。钉到 HARNESS_ROOT 等同"无活动项目"。
# 收集完即撤销：子进程用例靠临时目录里的 .current_project 定位项目，不能被环境变量盖掉。
os.environ["PATENT_PROJECT"] = str(HARNESS_ROOT)


def pytest_collection_finish(session):
    os.environ.pop("PATENT_PROJECT", None)

PILLARS = [
    ("P1", "空调负荷热-电耦合可调能力建模方法", ["D1", "D4"]),
    ("P2", "基于扰动约束的调控目标优化分解方法", ["D2"]),
    ("P3", "基于执行偏差补偿的全链路闭环控制方法", ["D3"]),
]


def make_cfg(n_pillars: int = 3, n_sub: int = 3) -> dict:
    pillars = []
    for pid, name, defects in PILLARS[:n_pillars]:
        pillars.append(
            {
                "id": pid,
                "名称": name,
                "对应缺陷": defects,
                "目标": f"{name}的目标",
                "效果": f"{name}的效果",
                "关键区别": f"{name}区别于现有技术之处",
                "子点": [
                    {"id": f"{pid}-{i}", "名称": f"{pid}小点{i}"}
                    for i in range(1, n_sub + 1)
                ],
            }
        )
    claimed = {d for _, _, ds in PILLARS[:n_pillars] for d in ds}
    defects = [
        {"id": d, "描述": f"现有技术缺陷{d}", "来源": "检索"} for d in sorted(claimed)
    ]
    return {
        "发明名称": "一种全链路协同感知的空调虚拟电厂调节方法",
        "技术领域": "虚拟电厂与电力需求侧响应",
        "支柱": pillars,
        "现有技术缺陷": defects,
    }


# 生成的大纲刻意做到「范例级」密度：3 支柱 → 11 图 16 表，与实例实测比例一致。
# 早期版本只生成 5 图 12 表，结果是覆盖闸的下限被测试反向拉低了。
def make_outline(cfg: dict, *, break_ch: int | None = None,
                 swap_ch6: bool = False, drop_subpoint: bool = False,
                 multi_anchor_ch6: bool = False) -> str:
    """按 config 造一份结构正确的大纲；参数用于造各类反例。"""
    ps = cfg["支柱"]
    ds = cfg["现有技术缺陷"]
    L = [f"# {cfg['发明名称']} 交底书大纲", ""]

    L += ["## 1.发明名称", f"- 名称：{cfg['发明名称']}", ""]
    L += ["## 2.所属技术领域", f"- 领域段：本发明涉及{cfg['技术领域']}技术领域", ""]

    L += ["## 3.背景技术", "- 形势段：双碳战略与新型电力系统建设推进"]
    if break_ch != 3:
        for i, d in enumerate(ds, 1):
            L.append(f"- 缺陷（{i}）：{d['描述']} [{d['id']}]")
    L += ["- 收束段：因此亟需一种新的方法", ""]

    L += ["## 4.发明目的", "- 总述段：本发明的目的是提供一种……"]
    if break_ch != 4:
        for i, p in enumerate(ps, 1):
            L.append(f"- 目标（{i}）：{p['目标']} [{p['id']}]")
    L += ["- 收束段：为新型电力系统提供技术支撑", ""]

    L += ["## 5.技术方案", "- 总述段：与现有技术相比，本发明的关键在于……",
          "- [FIGURE: 技术路线图]", ""]
    if break_ch != 5:
        for i, p in enumerate(ps, 1):
            L += [f"### 5.{i} {p['名称']} [{p['id']}]",
                  f"- 引入段：本方法分三个阶段实现",
                  f"- [FIGURE: {p['名称']}流程图]",
                  f"- [TABLE: {p['名称']}阶段划分表]"]
            subs = p["子点"][:-1] if (drop_subpoint and i == 1) else p["子点"]
            for j, s in enumerate(subs, 1):
                L += [f"#### （{j}）{s['名称']} [{s['id']}]",
                      f"- 正文：{s['名称']}的输入、处理与输出",
                      f"- [TABLE: {s['名称']}参数表]"]
                if j == 1:   # 首个小点配一张机制图（范例 5.2(1)/5.3(3)/5.3(4) 即如此）
                    L.append(f"- [FIGURE: {s['名称']}机制示意图]")
            L.append("")

    L += ["## 6.实施例", "- 总述段：以一次典型日前邀约响应事件为例",
          "- [FIGURE: 日前邀约响应调控全链路示意图]"]
    if break_ch != 6:
        order = list(ps)
        if swap_ch6 and len(order) >= 2:
            order[0], order[1] = order[1], order[0]
        for i, p in enumerate(order, 1):
            anchors = f"[{p['id']}]"
            if multi_anchor_ch6 and i == 1 and len(ps) > 1:
                anchors = f"[{p['id']}][{ps[-1]['id']}]"
            L += [f"### 6.{i} {p['名称']}实施 {anchors}",
                  "- 正文：本次参与响应的资源接入与执行情况",
                  f"- [FIGURE: {p['名称']}实施结果界面图]",
                  f"- [TABLE: {p['名称']}实施数据表]"]
    L += ["- 效果段：本次实施的效果指标汇总如下表所示",
          "- [TABLE: 实施效果指标汇总表]", ""]

    L += ["## 7.发明效果", "- 总述段：本发明取得了良好的技术效果"]
    if break_ch != 7:
        for i, p in enumerate(ps, 1):
            prefix = "一是二是三是四是"[(i - 1) * 2:(i - 1) * 2 + 2]
            L.append(f"- {prefix}{p['效果']} [{p['id']}]")
    L.append("")
    return "\n".join(L)


import pytest as _pytest


@_pytest.fixture(autouse=True)
def _clear_project_pin(monkeypatch):
    """跑测试的 shell 里若 export 了 PATENT_PROJECT，会把每个用例的项目根
    钉到真实项目上，夹具项目失效。测试一律在无钉住的状态下跑。"""
    monkeypatch.delenv("PATENT_PROJECT", raising=False)
