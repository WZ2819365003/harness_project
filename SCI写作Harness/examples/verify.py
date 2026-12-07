"""在独立的合成项目中验证初始化、S0、S1 和跨目标拦截。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "lib/tests/fixtures/synthetic"


def run(script, *args, project=None, expected=0):
    env = os.environ.copy()
    if project:
        env["SCI_PROJECT"] = str(project)
    command = [sys.executable, str(ROOT / "lib/scripts" / script), *args]
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
    if result.returncode != expected:
        raise RuntimeError(f"{script} 返回 {result.returncode}，预期 {expected}\n{result.stdout}{result.stderr}")
    return result.stdout


def main():
    name = "公开合成演练_" + uuid4().hex[:10]
    run("harness_start.py", "--new", name, "--journal", "TII", "--no-switch")
    project, = (ROOT / "projects").glob(f"*_{name}")
    for folder in ("evidence", "config", "inputs"):
        shutil.copytree(FIXTURE / folder, project / folder, dirs_exist_ok=True)
    (project / "config/method_facts.json").write_text('{"version": 1, "facts": []}\n', encoding="utf-8")
    (project / "config/symbols.json").write_text('{"version": 1, "symbols": []}\n', encoding="utf-8")

    run("harness_run.py", "run", "S0", "--target", "review", project=project, expected=1)
    for script in ("build_ledger.py", "build_evidence_tex.py", "build_method_facts_tex.py"):
        run(script, project=project)
    run("harness_run.py", "run", "S1", "--target", "review", project=project)
    state = json.loads(run("harness_run.py", "status", "--json", project=project))
    for stage in ("S0", "S1"):
        if state[stage]["review"]["status"] != "PASS" or state[stage]["submission"]["status"] != "PENDING":
            raise RuntimeError(f"{stage} 的阶段记录与预期不符")
    entries = json.loads((project / "evidence/ledger.json").read_text(encoding="utf-8"))["entries"]
    values = {entry["key"]: entry["raw_value"] for entry in entries}
    if values["syn.mape.pp"] != "-6.3333" or values["syn.rows"] != "4":
        raise RuntimeError(f"合成数据计算结果与预期不符，实际为 {values}")
    blocked = json.loads(run("harness_run.py", "run", "S1", "--target", "submission", "--json",
                             project=project, expected=2))
    if "upstream_not_passed" not in {finding["rule"] for finding in blocked["findings"]}:
        raise RuntimeError(f"投稿目标应由前置阶段拦截，实际为 {blocked}")
    print("S0 和 S1 审阅目标均为 PASS。四行合成数据的 MAPE 差为 -6.3333 个百分点。")
    print("投稿目标缺少 S0 记录，S1 已按预期拦截。")
    print(f"项目目录 {project}")


if __name__ == "__main__":
    main()
