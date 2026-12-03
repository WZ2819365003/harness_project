import json
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import harness_start  # noqa: E402

TEMPLATE = {
    "发明名称": "",
    "技术领域": "",
    "支柱": [],
    "现有技术缺陷": [],
}


def _fake_harness(tmp_path, monkeypatch):
    tpl_dir = tmp_path / "assets" / "templates"
    tpl_dir.mkdir(parents=True)
    (tpl_dir / "项目配置.template.json").write_text(
        json.dumps(TEMPLATE, ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(harness_start, "HARNESS_ROOT", tmp_path)
    return tmp_path


def test_create_project_makes_dirs_and_config(tmp_path, monkeypatch):
    root = _fake_harness(tmp_path, monkeypatch)
    p = harness_start.create_project("测试项目", "一种基于A的B方法")
    for sub in ("inputs", "config", "草稿", "输出", "素材库"):
        assert (p / sub).is_dir(), f"缺目录 {sub}"
    cfg = json.loads((p / "config" / "项目配置.json").read_text(encoding="utf-8"))
    assert cfg["发明名称"] == "一种基于A的B方法"
    cur = (root / ".current_project").read_text(encoding="utf-8").strip()
    assert cur.startswith("projects/") and cur.endswith("_测试项目")


def test_create_project_copies_inputs(tmp_path, monkeypatch):
    _fake_harness(tmp_path, monkeypatch)
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("资料A", encoding="utf-8")
    (src / "sub" / "b.txt").write_text("资料B", encoding="utf-8")
    p = harness_start.create_project("项目二", "一种C方法", src=src)
    assert (p / "inputs" / "a.txt").read_text(encoding="utf-8") == "资料A"
    assert (p / "inputs" / "sub" / "b.txt").exists()


def test_create_project_without_inputs_is_allowed(tmp_path, monkeypatch):
    """资料可以为空——无素材时走实施例的『老套路』路径。"""
    _fake_harness(tmp_path, monkeypatch)
    p = harness_start.create_project("空手项目", "一种D方法")
    assert (p / "inputs").is_dir()
    assert list((p / "inputs").iterdir()) == []


def test_create_project_rejects_duplicate_name(tmp_path, monkeypatch):
    _fake_harness(tmp_path, monkeypatch)
    harness_start.create_project("同名", "一种E方法")
    p2 = harness_start.create_project("同名", "一种E方法")
    # 时间戳前缀不同即可共存，不应抛异常
    assert p2.exists()


def test_no_switch_leaves_pointer_untouched(tmp_path, monkeypatch):
    """并行会话保护：`--no-switch` 建项目不得动 `.current_project`。

    这个指针是全局唯一的可变状态。同一棵树上有第二个 agent 在跑别的项目时，
    建项目顺手切指针会把对方的流水线掐断——实测发生过：渲染出件落进了
    别人的 输出/，还覆盖了对方的 docx。
    """
    import shutil
    import harness_start as hs
    tpl = hs.HARNESS_ROOT / "assets" / "templates" / "项目配置.template.json"
    dst = tmp_path / "assets" / "templates"
    dst.mkdir(parents=True)
    shutil.copy2(tpl, dst / tpl.name)
    monkeypatch.setattr(hs, "HARNESS_ROOT", tmp_path)
    ptr = tmp_path / ".current_project"
    ptr.write_text("projects/别人的项目\n", encoding="utf-8")

    hs.create_project("我的项目", "一种……方法", switch=False)
    assert ptr.read_text(encoding="utf-8").strip() == "projects/别人的项目"

    hs.create_project("我的项目2", "一种……方法", switch=True)
    assert "我的项目2" in ptr.read_text(encoding="utf-8")


# ---------- 同题目既有项目：不许一声不吭多建一个空壳 ----------
def test_same_topic_refuses_without_force(tmp_path, monkeypatch, capsys):
    root = _fake_harness(tmp_path, monkeypatch)
    harness_start.create_project("订单簿电价预测方法", "一种基于机组隐含报价分解的单节点出清电价预测方法")
    rc = harness_start.main(["--new", "订单簿电价预测", "--topic", "一种基于订单簿的出清电价预测方法"])
    assert rc == 2
    out = capsys.readouterr().out
    assert "未新建" in out and "--switch" in out and "--force-new" in out
    assert len(list((root / "projects").glob("*"))) == 1


def test_force_new_still_creates(tmp_path, monkeypatch):
    root = _fake_harness(tmp_path, monkeypatch)
    harness_start.create_project("订单簿电价预测方法", "一种出清电价预测方法")
    import time; time.sleep(1.1)          # 目录名带秒级时间戳
    assert harness_start.main(["--new", "订单簿电价预测", "--topic", "一种出清电价预测方法", "--force-new"]) == 0
    assert len(list((root / "projects").glob("*"))) == 2


def test_unrelated_topic_is_not_blocked(tmp_path, monkeypatch):
    _fake_harness(tmp_path, monkeypatch)
    harness_start.create_project("订单簿电价预测方法", "一种单节点出清电价预测方法")
    assert harness_start.similar_projects("钢筋笼焊接机器人", "一种钢筋笼自动焊接装置") == []


def test_switch_points_to_existing_project(tmp_path, monkeypatch, capsys):
    root = _fake_harness(tmp_path, monkeypatch)
    p = harness_start.create_project("订单簿电价预测方法", "x方法", switch=False)
    assert harness_start.main(["--switch", "订单簿"]) == 0
    assert (root / ".current_project").read_text(encoding="utf-8").strip() == p.relative_to(root).as_posix()
    assert harness_start.main(["--switch", "不存在"]) == 1


def test_very_short_identical_name_is_still_detected(tmp_path, monkeypatch):
    _fake_harness(tmp_path, monkeypatch)
    harness_start.create_project("A", "一种A方法")
    assert harness_start.similar_projects("A", "一种A方法")
