"""runner：建项目、看状态、跑阶段（用例 1 / 2b-3 / 9-8 / 9-9 / 9-10 / 18-2）。

`harness_start.py` 会写 `projects/` 与 `.current_project`——**全框架共享的可变指针**。
测试一律把 `paths.HARNESS_ROOT` 指到 tmp 下的一棵影子树（`assets/ lib/ requirements.txt`
软链回真树），真树的 `.current_project` 一个字节都不许动：另一个会话正用着它。

跑闸是真起子进程（`uv run …`），所以这组测试比别的慢；慢的那几条都在验
「runner 与闸之间的接线」，不是判定逻辑本身——判定逻辑在各自的 `test_*.py` 里。
"""
from __future__ import annotations

import json

import pytest

from core import paths
from core import state as st
from core.state import Stage, StageTable

import scripts.harness_run as harness_run
import scripts.harness_start as harness_start


@pytest.fixture
def harness_tree(tmp_path, monkeypatch):
    """tmp 下的影子 harness 树：建项目落在这里，真树的 projects/ 与 .current_project 不受影响。"""
    root = tmp_path / "harness"
    root.mkdir()
    for name in ("assets", "lib", "requirements.txt"):
        (root / name).symlink_to(paths.HARNESS_ROOT / name)
    (root / "projects").mkdir()
    monkeypatch.setattr(paths, "HARNESS_ROOT", root)
    return root


def state_of(root) -> dict:
    return json.loads((root / "台账" / "stages.json").read_text(encoding="utf-8"))


def slot_of(root, stage: str, slot: str = "review") -> dict:
    """v2 分槽（切片 2 §3A-A1）：`stages.json[阶段][槽]`。"""
    return state_of(root)[stage][slot]


# ——————————————————————————— 用例 1：建项目与指针 ———————————————————————————

def test_start_creates_project_with_all_pending(harness_tree, monkeypatch, capsys):
    rc = harness_start.main(["--new", "城市负荷预测", "--journal", "TII"])
    assert rc == 0
    proj = next((harness_tree / "projects").glob("*_城市负荷预测"))

    for sub in ("inputs", "config", "evidence/data", "outline", "paper/sections", "build", "台账", "输出"):
        assert (proj / sub).is_dir(), sub
    assert json.loads((proj / "config" / "paper.json").read_text(encoding="utf-8"))["journal"] == "TII"
    assert json.loads((proj / "config" / "claims.json").read_text(encoding="utf-8")) == {"version": 1, "claims": []}
    assert json.loads((proj / "inputs" / "登记表.json").read_text(encoding="utf-8")) == {"version": 1, "items": []}

    state = state_of(proj)
    assert state.pop("version") == 2                      # 切片 2：v2 分槽
    assert list(state) == list(st.load_stage_table().ids)
    slots = [e[slot] for e in state.values() for slot in ("review", "submission")]
    assert {s["status"] for s in slots} == {"PENDING"}
    assert all(s["fingerprint"] is None and s["forced"] is None for s in slots)

    # 缺省会切 .current_project——切的是影子树里的那一份
    assert (harness_tree / ".current_project").read_text(encoding="utf-8").strip() == f"projects/{proj.name}"

    monkeypatch.setenv(paths.ENV_VAR, str(proj))
    capsys.readouterr()                      # 丢掉 harness_start 的输出，只看 status 的表
    assert harness_run.main(["status"]) == 0
    out = capsys.readouterr().out
    assert out.count("PENDING") == 22 and "STALE" not in out   # 两列 × 11 阶段（W10-B 起含 S1_5）
    assert "review" in out and "submission" in out
    assert "S2_5" in out and "（未实施）" in out           # enabled:false 在表里要看得见


def test_start_no_switch_leaves_pointer_alone(harness_tree):
    assert harness_start.main(["--new", "甲", "--journal", "TII", "--no-switch"]) == 0
    assert not (harness_tree / ".current_project").exists()


def test_start_refuses_to_clobber_existing_project(harness_tree, capsys):
    assert harness_start.main(["--new", "甲", "--journal", "TII", "--no-switch"]) == 0
    assert harness_start.main(["--new", "甲", "--journal", "TII", "--no-switch"]) == 2


def test_sci_project_env_wins_over_current_project(harness_tree, monkeypatch):
    """1：`SCI_PROJECT` 优先于 `.current_project`（长流程靠它把项目钉死）。"""
    harness_start.main(["--new", "甲", "--journal", "TII"])           # 指针指向 甲
    harness_start.main(["--new", "乙", "--journal", "TII", "--no-switch"])
    b = next((harness_tree / "projects").glob("*_乙"))
    assert paths.data_root().name.endswith("_甲")
    monkeypatch.setenv(paths.ENV_VAR, str(b))
    assert paths.data_root() == b


def test_bad_pointer_is_a_hard_error(harness_tree, monkeypatch, capsys):
    """1：坏指针硬报错，不回落。runner 把它归一为 2，不是 1。"""
    monkeypatch.setenv(paths.ENV_VAR, str(harness_tree / "projects" / "不存在"))
    assert harness_run.main(["status"]) == 2
    assert "ProjectPointerError" in capsys.readouterr().err


# ——————————————————————————— 用例 9-8/9-9：未实施与 --force ———————————————————————————

def test_run_disabled_stage_exits_2(harness_tree, monkeypatch, capsys):
    """9-8：`enabled:false` 的阶段 → 打印「未实施」退 2，且**不写状态文件**。

    切片 2 起 S2/S4/S6 已启用，用仍未实施的 S7。
    """
    harness_start.main(["--new", "甲", "--journal", "TII"])
    proj = paths.data_root()
    before = (proj / "台账" / "stages.json").read_bytes()

    assert harness_run.main(["run", "S7", "--target", "review"]) == 2
    out = capsys.readouterr().out
    assert "stage_not_enabled" in out and "未实施" in out
    assert (proj / "台账" / "stages.json").read_bytes() == before


def test_unpassed_hard_upstream_blocks(harness_tree, capsys):
    """9-9 上半：S2_5 没 PASS 就跑 S3 → block `upstream_not_passed` → 2。"""
    harness_start.main(["--new", "甲", "--journal", "TII"])
    proj = paths.data_root()
    assert harness_run.main(["run", "S3", "--target", "review"]) == 2
    assert "upstream_not_passed" in capsys.readouterr().out
    entry = slot_of(proj, "S3")
    assert entry["status"] == "FAIL" and entry["forced"] is None
    assert slot_of(proj, "S3", "submission")["status"] == "PENDING"   # 只写 review 槽


def test_force_records_reason_in_state(harness_tree, capsys):
    """9-9 下半：`--force --reason` 放行并**留痕**。

    S3 的闸是 D3 的 `check_outline.py`，本切片可能还没有——所以这里只断言「越过了上游
    且理由落了盘」，不断言最终退出码（那是 D3 的事）。
    """
    harness_start.main(["--new", "甲", "--journal", "TII"])
    proj = paths.data_root()
    harness_run.main(["run", "S3", "--target", "review", "--force", "--reason", "D5 冒烟：先跑通接线"])
    entry = slot_of(proj, "S3")
    assert entry["forced"]["reason"] == "D5 冒烟：先跑通接线" and entry["forced"]["at"]
    out = capsys.readouterr().out
    assert "upstream_forced" in out and "warn" in out and "upstream_not_passed" not in out   # 一名一级：forced 是另一个 rule


def test_force_without_reason_is_rejected(harness_tree, capsys):
    harness_start.main(["--new", "甲", "--journal", "TII"])
    assert harness_run.main(["run", "S3", "--force"]) == 2
    assert "--reason" in capsys.readouterr().err
    with pytest.raises(st.StageStateError):
        st.run("S3", "review", force=True, reason="  ")


def test_unknown_stage_exits_2(harness_tree, capsys):
    harness_start.main(["--new", "甲", "--journal", "TII"])
    assert harness_run.main(["run", "S99"]) == 2


# ——————————————————————————— 闸文件缺失不许当通过 ———————————————————————————

def test_missing_gate_file_is_an_error(harness_tree):
    """阶段表列了闸、盘上没这个文件 → `gate_missing` → 2。

    用自造的阶段表，不依赖 D2/D3 的交付进度：真阶段表里的闸迟早都会存在，
    而「闸文件不存在被当成通过」这个坑得一直有人看着。
    """
    harness_start.main(["--new", "甲", "--journal", "TII"])
    proj = paths.data_root()
    table = StageTable(
        version=1, rebuildable_indexes=(),
        stages=(Stage(id="S0", name="立项", enabled=True, depends=(), soft_depends=(),
                      products=("config/paper.json",), gates=("check_不存在的闸.py",)),),
    )
    outcome = st.run("S0", "review", root=proj, table=table)
    assert outcome.exit_code == 2 and outcome.status == "FAIL"
    assert [f.rule for f in outcome.result.findings] == ["gate_missing"]
    assert outcome.result.execution_status == "error"


# ——————————————————————————— 真闸：S0 与 S2.5（用例 2b-3 / 18-2）———————————————————————————

@pytest.fixture
def t1_project(tmp_project, d4_ledger, d4_claims, b2_review_inputs):
    """`real_t1` 副本 + 手写台账 + 只留 C1 的主张集（`SCI_PROJECT` 已指过去）。"""
    root = tmp_project("real_t1")
    d4_ledger(root)
    b2_review_inputs(root)
    d4_claims(root, keep=("C1",))
    return root


def test_run_s0_passes_and_writes_fingerprint(t1_project, capsys):
    """S0 真跑一遍闸：画像未校准 → warn → 1 → PASS，并写下指纹。"""
    rc = harness_run.main(["run", "S0", "--target", "review"])
    out = capsys.readouterr().out
    assert rc == 1, out
    assert "profile_uncalibrated" in out
    entry = slot_of(t1_project, "S0")
    assert entry["status"] == "PASS"
    assert entry["fingerprint"] == st.fingerprint("S0", "review", root=t1_project)
    assert entry["summary"]["target"] == "review" and entry["updated_at"]
    assert slot_of(t1_project, "S0", "submission")["status"] == "PENDING"


def test_run_s2_5_writes_gaps_and_freezes_claims(t1_project, capsys):
    """2b-3：S2.5 以 review 跑 → 1；runner 落盘 `台账/gaps.review.json`（切片 2：按槽分文件）并冻结主张表。

    S1 的闸是 D2 的 `check_ledger.py`，本切片里它未必已经交付，所以这里用
    `--force --reason` 越过 S1（台账是手写的，不是 build_ledger 产出的）。
    """
    from test_schemas import check

    assert harness_run.main(["run", "S0", "--target", "review"]) == 1
    rc = harness_run.main([
        "run", "S2_5", "--target", "review",
        "--force", "--reason", "D4 测试：台账为手写夹具，S1 的 check_ledger 属 D2 交付",
    ])
    out = capsys.readouterr().out
    assert rc == 1, out

    entry = slot_of(t1_project, "S2_5")
    assert entry["status"] == "PASS" and entry["forced"]["reason"].startswith("D4 测试")

    # 切片 2：S2 已启用且是 S2.5 的硬上游 → 未 PASS 的 S1/S2 都被 --force 越过（warn），
    # 本阶段结论不可发表 → gap forced_upstream:S2_5（§6A-1）
    assert "upstream_forced" in out and "forced_upstream:S2_5" in out

    gaps = json.loads((t1_project / "台账" / "gaps.review.json").read_text(encoding="utf-8"))
    check("gaps.schema.json", gaps)
    ids = {g["gap_id"] for g in gaps["gaps"]}
    assert "pending:t1.city_monthly.delta" in ids
    assert {"not_implemented:journal_scope", "not_implemented:baseline_fairness",
            "preflight_missing:J1", "preflight_missing:J3", "preflight_missing:J8"} <= ids
    assert gaps["target"] == "review" and gaps["generated_by"] == "harness_run.py run S2_5 --target review"
    assert (t1_project / "输出" / "证据缺口清单.review.md").is_file()     # S2.5 起每次 run 后写

    lock = json.loads((t1_project / "config" / "claims.lock.json").read_text(encoding="utf-8"))
    assert lock["sha256"] and lock["claims"]["claims"][0]["claim_id"] == "C1"
    check("claims.schema.json", lock, "#/$defs/claims_lock")

    # 冻结件是 S2.5 的产物，写完之后指纹要能对上——否则刚 PASS 就 STALE
    assert st.status(root=t1_project)["S2_5"]["review"]["status"] == "PASS"

    # 18-2：改一个字的主张表 → S0 与 S2.5 及下游全部 STALE
    f = t1_project / "config" / "claims.json"
    f.write_text(f.read_text(encoding="utf-8").replace("raises the", "raise the"), encoding="utf-8")
    after = {sid: e["review"]["status"] for sid, e in st.status(root=t1_project).items()}
    assert after["S0"] == "STALE" and after["S2_5"] == "STALE"

    assert harness_run.main(["status"]) == 0
    assert "STALE" in capsys.readouterr().out


def test_run_s2_5_submission_is_blocked_by_the_gap(t1_project, capsys):
    """同一份输入换成 `--target submission` → 2 → FAIL；缺口台账照样落盘。"""
    harness_run.main(["run", "S0", "--target", "review"])
    rc = harness_run.main([
        "run", "S2_5", "--target", "submission", "--force", "--reason", "同上",
    ])
    capsys.readouterr()
    assert rc == 2
    entry = slot_of(t1_project, "S2_5", "submission")
    assert entry["status"] == "FAIL" and entry["fingerprint"] is None
    sub = json.loads((t1_project / "台账" / "gaps.submission.json").read_text(encoding="utf-8"))
    assert {g["extra"]["stage"] for g in sub["gaps"]} == {"S2_5"}
    # 缺口台账按槽分文件：S0 以 review 跑过，review 那份里没有这次 submission 的缺口
    rev = json.loads((t1_project / "台账" / "gaps.review.json").read_text(encoding="utf-8"))
    assert rev["gaps"] == []
    assert not (t1_project / "config" / "claims.lock.json").exists()   # 没 PASS 就不冻结


def test_gaps_json_aggregates_by_stage(t1_project, capsys):
    """缺口台账按阶段汇总，不是按次覆盖。

    S2.5 判出四条缺口之后、为别的事重跑一次 S0，缺口清单若被整份覆盖就空了——
    而 `输出/证据缺口清单.md` 正是照这份文件生成的。
    """
    harness_run.main(["run", "S0", "--target", "review"])
    harness_run.main(["run", "S2_5", "--target", "review",
                      "--force", "--reason", "D4 测试：S1 的台账是手写夹具"])
    gaps_f = t1_project / "台账" / "gaps.review.json"
    ids = {g["gap_id"] for g in json.loads(gaps_f.read_text(encoding="utf-8"))["gaps"]}
    assert "pending:t1.city_monthly.delta" in ids

    harness_run.main(["run", "S0", "--target", "review"])       # 为别的事重跑上游
    capsys.readouterr()
    after = json.loads(gaps_f.read_text(encoding="utf-8"))["gaps"]
    assert {g["gap_id"] for g in after} == ids
    assert all(g["extra"]["stage"] == "S2_5" for g in after)
