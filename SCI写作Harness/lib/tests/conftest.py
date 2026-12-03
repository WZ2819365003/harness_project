"""pytest 共用夹具。

两件事：
1. 把 `lib/` 放进 `sys.path`，测试里就能 `from core.protocol import …`（脚本运行时同样的导入形）。
2. 提供 `tmp_project(fixture_name)`：把 `lib/tests/fixtures/<名>` 复制到 tmp 并把
   `SCI_PROJECT` 指过去。**测试永远在副本上做变异，原件只读**——夹具是回归基线，
   被测试改掉一次就再也说不清昨天的绿是真绿还是假绿。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

LIB_ROOT = Path(__file__).resolve().parents[1]
HARNESS_ROOT = LIB_ROOT.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

if str(LIB_ROOT) not in sys.path:
    sys.path.insert(0, str(LIB_ROOT))


@pytest.fixture(autouse=True)
def _clean_project_pointer(monkeypatch):
    """每个测试都从「没有活动项目」起步：外面 shell 里的 SCI_PROJECT 不许漏进来。"""
    monkeypatch.delenv("SCI_PROJECT", raising=False)


@pytest.fixture
def harness_root() -> Path:
    return HARNESS_ROOT


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def tmp_project(tmp_path: Path, monkeypatch):
    """`tmp_project("synthetic")` → 复制到 tmp、设好 `SCI_PROJECT`、返回项目根 Path。"""

    def _make(fixture_name: str, *, as_name: str | None = None, set_env: bool = True) -> Path:
        src = FIXTURES / fixture_name
        if not src.is_dir():
            raise FileNotFoundError(
                f"没有这个夹具：{src}（现有：{', '.join(sorted(p.name for p in FIXTURES.iterdir() if p.is_dir()))}）"
            )
        dst = tmp_path / (as_name or fixture_name)
        shutil.copytree(src, dst)
        if set_env:
            monkeypatch.setenv("SCI_PROJECT", str(dst))
        return dst

    return _make


# ——————————————————————————— D4 夹具（runner / 状态机 / S0 / S2.5）———————————————————————————
# 命名一律 `d4_` 前缀：D2 与 D4 并行开发，共用一个 conftest，谁的夹具是谁的要一眼看得出来。

import json  # noqa: E402 —— 追加块自带导入，不去动 D1 写的文件头（D2 正在并行改这个文件）

#: 手写的 `evidence/ledger.json`（对应 `fixtures/real_t1/evidence/ledger_spec.json` 的 5 条）。
#: **故意不依赖 D2 的 `build_ledger.py`**——S2.5 的测试要能在台账工具尚未完工时独立跑绿；
#: 反过来说，这份手写台账只承诺「过 `ledger.schema.json` + 状态/核验记录符合 real_t1 的期望」，
#: 数值是否真的从 CSV 算得出来由 D2 的 `check_ledger` 负责，不在这里重复断言。
D4_SIX_ITEMS_SHA = "6013c1c4c11ba6c76025dbb7631cf17131e1cbdbdcedae449c5e9452bb356a20"
D4_ABLATION_SHA = "041f638e9e56d2c5a4e2c804506649e09c598f26f5e3487f09f6d8cc20376ee8"


def _d4_real_t1_ledger() -> dict:
    return {
        "version": 1,
        "generated_at": "2026-09-22T00:00:00",
        "entries": [
            {
                "key": "t1.city_monthly.baseline", "kind": "numeric", "status": "pending",
                "label": "地市 月度 · 基线得分",
                "metric_id": "city_monthly_score", "experiment_id": "E_baseline", "better": "higher",
                "value_kind": "value", "unit": "分", "precision": 3, "allowed_views": ["decimal_3"],
                "raw_value": "18.724",
                "source": {
                    "path": "data/six_items.csv", "sha256": D4_SIX_ITEMS_SHA,
                    "selector": {"row": {"序": "5"}, "col": "基线得分"},
                    "original_repr": "18.724",
                    "read_options": {"comment_prefix": "#"},
                },
                "verification_records": [
                    {"who": "fable", "when": "2026-09-22", "scope": "source",
                     "material_sha256": D4_SIX_ITEMS_SHA, "note": "平台返回值，非独立评估"}
                ],
            },
            {
                "key": "t1.city_monthly.final", "kind": "numeric", "status": "pending",
                "label": "地市 月度 · 最终得分",
                "metric_id": "city_monthly_score", "experiment_id": "E_final", "better": "higher",
                "value_kind": "value", "unit": "分", "precision": 3, "allowed_views": ["decimal_3"],
                "raw_value": "19.116",
                "source": {
                    "path": "data/six_items.csv", "sha256": D4_SIX_ITEMS_SHA,
                    "selector": {"row": {"序": "5"}, "col": "最终得分"},
                    "original_repr": "19.116",
                    "read_options": {"comment_prefix": "#"},
                },
                "verification_records": [
                    {"who": "fable", "when": "2026-09-22", "scope": "source",
                     "material_sha256": D4_SIX_ITEMS_SHA, "note": "平台返回值，非独立评估"}
                ],
            },
            {
                # 算得对（0.392）但**仍 pending**：派生状态 = 上游与自身中最差者。
                # 核验范围是齐的（source 继承自上游 + computation 由 build_ledger 自动记），
                # 所以 C1 只会命中 pending 缺口，不会同时命中 scope_incomplete——用例 2b-1 要的就是这一条。
                "key": "t1.city_monthly.delta", "kind": "numeric", "status": "pending",
                "label": "地市 月度 · 最终 − 基线（评分差，不是百分点）",
                "metric_id": "city_monthly_score", "experiment_id": "E_final",
                "baseline_id": "E_baseline", "better": "higher",
                "value_kind": "value", "unit": "分", "precision": 3, "allowed_views": ["decimal_3"],
                "raw_value": "0.392",
                "derived_from": ["t1.city_monthly.final", "t1.city_monthly.baseline"],
                "expression": {"fn": "diff", "args": {"a": "key:t1.city_monthly.final",
                                                      "b": "key:t1.city_monthly.baseline"}},
                "computed_by": {"fn": "diff", "at": "2026-09-22T00:00:00",
                                "upstream": ["t1.city_monthly.final", "t1.city_monthly.baseline"]},
                "verification_records": [
                    # D7 裁决 3：继承来的 source 记录由 build_ledger 写，带 `inherited_from`
                    # 标记——它核的是上游那份材料，所以可以没有自己的 material_sha256。
                    # 手写夹具照同一口径记，否则这条会被判成「没有材料的人工记录」。
                    {"who": "build_ledger", "when": "2026-09-22", "scope": "source",
                     "inherited_from": ["t1.city_monthly.final", "t1.city_monthly.baseline"],
                     "note": "上游来源层记录继承"},
                    {"who": "build_ledger", "when": "2026-09-22", "scope": "computation",
                     "note": "派生值由注册表函数 diff 重算"},
                ],
            },
            {
                "key": "t1.abl.T1-02.platform_delta", "kind": "numeric", "status": "quarantined",
                "quarantine_reason": "部分离线对照不可复现（CSV mechanism_note 09-13 复核）",
                "label": "消融 T1-02 · 平台侧增量（隔离）",
                "metric_id": "city_monthly_score", "experiment_id": "E_abl_T1_02", "better": "higher",
                "value_kind": "value", "unit": "分", "precision": 3, "allowed_views": ["decimal_3"],
                "raw_value": "0.223",
                "source": {
                    "path": "data/feature_ablation_t1.csv", "sha256": D4_ABLATION_SHA,
                    "selector": {"row": {"id": "T1-02"}, "col": "platform_delta_points"},
                    "original_repr": "+0.223",
                },
                "verification_records": [
                    {"who": "fable", "when": "2026-09-22", "scope": "source",
                     "material_sha256": D4_ABLATION_SHA}
                ],
            },
            {
                "key": "t1.abl.T1-20.offline_delta", "kind": "numeric", "status": "quarantined",
                "quarantine_reason": "离线读数口径不明，未进多折、未上平台",
                "label": "消融 T1-20 · 离线增量（隔离）",
                "metric_id": "city_monthly_score", "experiment_id": "E_abl_T1_20", "better": "higher",
                "value_kind": "value", "unit": "分", "precision": 3, "allowed_views": ["decimal_3"],
                "raw_value": "-0.176",
                "source": {
                    "path": "data/feature_ablation_t1.csv", "sha256": D4_ABLATION_SHA,
                    "selector": {"row": {"id": "T1-20"}, "col": "offline_delta_points"},
                    "original_repr": "-0.176",
                },
                "verification_records": [
                    {"who": "fable", "when": "2026-09-22", "scope": "source",
                     "material_sha256": D4_ABLATION_SHA}
                ],
            },
        ],
        "note": "D4 手写夹具：S2.5 的测试不依赖 D2 的 build_ledger。",
    }


@pytest.fixture
def d4_ledger():
    """`d4_ledger(root)` → 把手写台账写进项目的 `evidence/ledger.json`，返回文件路径。"""

    def _write(root: Path, *, entries: list | None = None) -> Path:
        doc = _d4_real_t1_ledger()
        if entries is not None:
            doc["entries"] = entries
        p = root / "evidence" / "ledger.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return p

    _write.doc = _d4_real_t1_ledger  # type: ignore[attr-defined]
    return _write


@pytest.fixture
def d4_claims():
    """`d4_claims(root, keep=("C1",))` → 只留指定主张（测试按需裁剪主张集），返回新文档。"""

    def _trim(root: Path, keep: tuple[str, ...] | list[str] | None = None, **patch) -> dict:
        p = root / "config" / "claims.json"
        doc = json.loads(p.read_text(encoding="utf-8"))
        if keep is not None:
            doc["claims"] = [c for c in doc["claims"] if c["claim_id"] in keep]
            missing = set(keep) - {c["claim_id"] for c in doc["claims"]}
            assert not missing, f"夹具里没有这些主张：{sorted(missing)}"
        for cid, fields in patch.items():
            for c in doc["claims"]:
                if c["claim_id"] == cid:
                    c.update(fields)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return doc

    return _trim


# ——————————————————————————— 2B 夹具（Codex 调用核心 / review_judgment）———————————————————————————
# 命名一律 `b2_` 前缀（切片 2 §2：conftest 只能追加各自前缀的夹具）。
# **测试永远不调真 Codex**：`b2_fake_codex` 把 `CODEX_BIN` 指向假脚本；`codex_call` 在 pytest 里
# 没设 `CODEX_BIN` 会直接拒绝。

import os as _b2_os  # noqa: E402

_B2_FAKE_ENV_PREFIX = "FAKE_CODEX_"

#: 复核三级的最小输入（逻辑名 → 相对项目根的文件与内容）。只为让证据包有东西可哈希、可给 Codex 读；
#: 内容不代表任何真实研究。
B2_REVIEW_INPUTS = {
    "config/method_facts.json": json.dumps({
        "version": 1,
        "facts": [{"fact_id": "syn.objective", "category": "objective", "name": "SYNTHETIC 目标函数",
                   "value": "log(y / b)", "applies_to": ["E_cur"], "note": "b2 夹具"}],
    }, ensure_ascii=False, indent=2) + "\n",
    "config/symbols.json": json.dumps({
        "version": 1,
        "symbols": [{"symbol": "y_t", "meaning": "load at time t", "unit": "MW"}],
    }, ensure_ascii=False, indent=2) + "\n",
    "config/positioning.md": (
        "# 定位（b2 夹具）\n\n"
        "| 最接近工作 | 数据 | 方法 | 指标 | 与我们的区别 | 依据 |\n"
        "|---|---|---|---|---|---|\n"
        "| Hyndman 2006 | M3 | 误差度量 | MASE | 我们用评分口径 | [bib:hyndman2006 p.1] |\n"
    ),
    "bib/verification.json": json.dumps({"entries": {}}) + "\n",
    "paper/refs.bib": "@article{hyndman2006,\n  author = {Hyndman, Rob J. and Koehler, Anne B.},\n"
                      "  title = {Another look at measures of forecast accuracy},\n"
                      "  journal = {International Journal of Forecasting},\n  year = {2006}\n}\n",
    "evidence/ledger.json": json.dumps({"version": 1, "entries": [], "note": "b2 夹具占位"}) + "\n",
    "figures/figure_spec.json": json.dumps({"version": 1, "figures": []}) + "\n",
    "figures/figure_manifest.json": json.dumps({"version": 1, "style_version": "0", "figures": []}) + "\n",
    "台账/citation_candidates.json": json.dumps({"version": 1, "candidates": []}) + "\n",
}


@pytest.fixture
def b2_fake_codex(monkeypatch):
    """`CODEX_BIN` → 假 Codex；清掉外面漏进来的 `FAKE_CODEX_*`；超时宽限与退避调小。

    返回 `mode(name, **env)`：设 `FAKE_CODEX_MODE=name`，`env` 的键自动加 `FAKE_CODEX_` 前缀
    （`mode("needs_fix", ITEM_VERDICTS="J8=needs_fix")`）。值为 None → 删掉该变量。
    """
    import review_core
    from review_core import codex_call

    for key in list(_b2_os.environ):
        if key.startswith(_B2_FAKE_ENV_PREFIX):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CODEX_BIN", str(review_core.FAKE_CODEX_PATH))
    monkeypatch.setattr(codex_call, "TERM_GRACE_S", 0.5)
    monkeypatch.setattr(codex_call, "RETRY_BACKOFF_S", 0.0)

    def mode(name: str = "pass", **env) -> None:
        monkeypatch.setenv("FAKE_CODEX_MODE", name)
        for k, v in env.items():
            key = k if k.startswith(_B2_FAKE_ENV_PREFIX) else _B2_FAKE_ENV_PREFIX + k
            if v is None:
                monkeypatch.delenv(key, raising=False)
            else:
                monkeypatch.setenv(key, str(v))

    mode("pass")
    return mode


@pytest.fixture
def b2_review_inputs():
    """`b2_review_inputs(root, skip=("config/symbols.json",))` → 写复核三级的最小输入，返回写了哪些。

    也给别的任务用：旧夹具（`real_t1` 等）缺 S2.5 preflight 的输入（method_facts / symbols /
    positioning / bib_verification），`check_research_readiness` 接入 preflight 后会报
    `preflight_missing_inputs`（error 2）；在测试里先调它补齐即可回到「缺记录 → 缺口」的口径。
    已存在的文件不覆盖（`overwrite=True` 才覆盖）。
    """

    def _write(root: Path, *, skip: tuple[str, ...] = (), overwrite: bool = False) -> list[str]:
        written = []
        for rel, text in B2_REVIEW_INPUTS.items():
            if rel in skip:
                continue
            p = root / rel
            if p.exists() and not overwrite:
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            written.append(rel)
        return written

    return _write


@pytest.fixture
def b2_project(tmp_project, b2_review_inputs):
    """`synthetic` 副本 + 复核三级的最小输入（`SCI_PROJECT` 已指过去），返回项目根。"""
    root = tmp_project("synthetic")
    b2_review_inputs(root)
    return root


# ——————————————————————————— 2E 夹具（文献 S2 / 引用 S5）———————————————————————————
# 命名一律 `e2_` 前缀（2B/2C/2D 并行追加本文件）。**测试不联网**：`verify_bib.http_get`
# 缺省被换成「一调就失败」的桩；要模拟网络的测试显式给 `proj.http = <假函数>`。

class E2Project:
    """`fixtures/bib` 的 tmp 副本 + 常用动作（跑脚本、塞缓存、写 J9 记录）。"""

    def __init__(self, root: Path, monkeypatch) -> None:
        self.root = root
        self.monkeypatch = monkeypatch
        self.http_calls: list[str] = []
        self.http = None  # None = 禁网

    # —— 路径 ——
    @property
    def bib_path(self) -> Path:
        return self.root / "paper" / "refs.bib"

    @property
    def ver_path(self) -> Path:
        return self.root / "bib" / "verification.json"

    # —— 跑脚本（与脚本入口同一条退出码路径：protocol.gate_main）——
    def run(self, name: str, *argv: str) -> tuple[int, dict]:
        from d2_helpers import run_script

        return run_script(name, list(argv))

    def verify(self, *argv: str) -> tuple[int, dict]:
        return self.run("verify_bib", "--offline", *argv)

    def confirm(self, key: str, *argv: str) -> tuple[int, dict]:
        return self.run("bib_confirm", "--key", key, *argv)

    def check(self, target: str = "review") -> tuple[int, dict]:
        return self.run("check_bib", "--target", target)

    def citations(self, target: str = "review") -> tuple[int, dict]:
        return self.run("check_citations", "--target", target)

    def baseline(self) -> "E2Project":
        """离线核验 + 三份人工确认登记 → check_bib 两目标都 0 的基线。"""
        steps = [self.verify(), self.confirm("csg2026"), self.confirm("ke2017"),
                 self.confirm("hyndman2006", "--claims-only")]
        assert [c for c, _ in steps] == [0, 0, 0, 0], steps
        return self

    # —— 文件 ——
    def ver(self) -> dict:
        return json.loads(self.ver_path.read_text(encoding="utf-8"))

    def write_ver(self, doc: dict) -> None:
        self.ver_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def bib_text(self) -> str:
        return self.bib_path.read_text(encoding="utf-8")

    def write_bib(self, text: str) -> None:
        self.bib_path.write_text(text, encoding="utf-8")

    def put_cache(self, url: str, kind: str, response, *, http_status: int = 200) -> Path:
        from tex_kit import bib as B

        p = self.root / "bib" / "cache" / B.cache_name(url)
        p.parent.mkdir(parents=True, exist_ok=True)
        env = {"kind": kind, "url": url, "http_status": http_status,
               "fetched_at": "2026-09-23T00:00:00+08:00", "response": response}
        p.write_text(json.dumps(env, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return p

    def fixture_response(self, name: str) -> dict:
        return json.loads((FIXTURES / "bib" / "responses" / name).read_text(encoding="utf-8"))

    def add_review(self, name: str, digests: list[str], *, verdict: str = "pass", status: str = "valid",
                   when: str = "2026-09-23T12:00:00+08:00", items: tuple[str, ...] = ("J9",)) -> Path:
        """写一条 J9 section 复核记录（形状过 review_record.schema.json；真记录由 2B 写）。"""
        rec = {
            "record_id": name, "phase": "section", "packet_fingerprint": "0" * 64,
            "criteria_version": "1.0", "outcome": "ok",
            "result": {"verdict": verdict, "items": [{"item_id": i, "verdict": verdict, "issues": []} for i in items],
                       "issues": [], "evidence_seen": ["台账/citation_candidates.json"]},
            "session_id": "fake-session", "when": when,
            "target_ids": list(items) + [f"claim:{d}" for d in digests], "status": status,
        }
        p = self.root / "台账" / "reviews" / f"{name}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return p


@pytest.fixture
def e2_bib(tmp_project, monkeypatch):
    """`e2_bib()` → `fixtures/bib` 的 tmp 副本（`SCI_PROJECT` 已指过去），禁网，返回 `E2Project`。"""

    def _make() -> E2Project:
        import importlib

        root = tmp_project("bib")
        proj = E2Project(root, monkeypatch)
        vb = importlib.import_module("scripts.verify_bib")

        def guarded(url, *, headers, timeout):
            proj.http_calls.append(url)
            if proj.http is None:
                raise AssertionError(f"测试不许联网：{url}")
            return proj.http(url, headers=headers, timeout=timeout)

        monkeypatch.setattr(vb, "http_get", guarded)
        try:
            import requests

            def no_net(*a, **k):
                raise AssertionError("测试不许联网（requests 被直接调用）")

            monkeypatch.setattr(requests, "get", no_net)
            monkeypatch.setattr(requests.Session, "request", no_net)
        except ImportError:  # pragma: no cover
            pass
        return proj

    return _make


# ——————————————————————————— 2D 夹具（S6 拼装编译；前缀 td_）———————————————————————————
# 函数体在 `test_2d_helpers.py`；这里只登记夹具。tectonic 真跑（缓存缺包会联网，§6D-23 不 skip）。


@pytest.fixture(scope="session")
def td_compiled_base(tmp_path_factory):
    """`fixtures/tex` 以 review 模式编译一次（整个会话复用；**只读**，测试请用 `td_project` 副本）。"""
    from test_2d_helpers import make_compiled_base

    return make_compiled_base(tmp_path_factory.mktemp("td_base"))


@pytest.fixture
def td_project(td_compiled_base, tmp_path, monkeypatch):
    """已编译夹具工程的 tmp 副本（`SCI_PROJECT` 已指过去），返回项目根。"""
    dst = tmp_path / "td_tex"
    shutil.copytree(td_compiled_base, dst)
    monkeypatch.setenv("SCI_PROJECT", str(dst))
    return dst


# ——————————————————————————— 2C 夹具（图表生产 S4；前缀 c2_）———————————————————————————
# **测试不调真 Codex**：`c2_codex` 把 `CODEX_BIN` 指向假脚本。出图产物（pdf/png）在 tmp 里现画，不入库。

import importlib as _c2_importlib  # noqa: E402
import os as _c2_os  # noqa: E402

C2_FIXTURE = "figures"
C2_SCRIPT = FIXTURES / "figures" / "codex_script" / "make_figures.py"


def _c2_script(name: str):
    return _c2_importlib.import_module(f"scripts.{name}")


@pytest.fixture
def c2_project(tmp_project):
    """2C 合法夹具（两张图的规格 + 派生小表 + 手写台账）的 tmp 副本，返回项目根。"""
    return tmp_project(C2_FIXTURE)


@pytest.fixture
def c2_spec():
    """`c2_spec(root, fn)`：读 `figures/figure_spec.json` → `fn(doc)` 就地改 → 写回；返回新文档。"""

    def _edit(root: Path, fn=None) -> dict:
        p = root / "figures" / "figure_spec.json"
        doc = json.loads(p.read_text(encoding="utf-8"))
        if fn is not None:
            fn(doc)
            p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return doc

    return _edit


@pytest.fixture
def c2_draw():
    """`c2_draw(root, script=None, targets=None)` → `(synced, GateResult)`。

    模拟 Codex：准备工作区 → 把出图脚本（缺省夹具脚本；给字符串则用它）写进 `figures/work/src/` →
    在工作区跑出产物；然后走**控制器**的复现 / 比对 / 同步 / manifest（`draw_figures.finalize`）。
    """

    def _draw(root: Path, script: str | None = None, targets=None):
        from core.protocol import GateResult
        from figure_kit.spec import load_profile, read_json, spec_rows

        df = _c2_script("draw_figures")
        fp = df.figure_paths(root)
        rows = spec_rows(read_json(fp["spec"], what="图规格 "))
        _prof, prof_file = load_profile(root)
        df._prepare_evidence_parent(fp)
        df.prepare_workspace(root, fp, prof_file)
        text = script if script is not None else C2_SCRIPT.read_text(encoding="utf-8")
        (fp["work_src"] / "make_figures.py").write_text(text, encoding="utf-8")
        proc = df.run_script(fp["work"])
        assert proc.returncode == 0, proc.stderr[-3000:]
        res = GateResult(target="review")
        synced = df.finalize(root, fp, rows, list(targets) if targets is not None else list(rows),
                             prof_file, res)
        return synced, res

    return _draw


@pytest.fixture
def c2_codex(monkeypatch):
    """`CODEX_BIN` → 假 Codex；清掉外面漏进来的 `FAKE_CODEX_*`。返回 `mode(name, **env)`（env 键自动加前缀）。"""
    import review_core

    for key in list(_c2_os.environ):
        if key.startswith("FAKE_CODEX_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CODEX_BIN", str(review_core.FAKE_CODEX_PATH))
    try:
        from review_core import codex_call as _cc

        monkeypatch.setattr(_cc, "TERM_GRACE_S", 0.5, raising=False)
        monkeypatch.setattr(_cc, "RETRY_BACKOFF_S", 0.0, raising=False)
    except ImportError:  # 2B 未落地时由调用处报 NotImplementedError
        pass

    def mode(name: str = "pass", **env) -> None:
        monkeypatch.setenv("FAKE_CODEX_MODE", name)
        for k, v in env.items():
            key = k if k.startswith("FAKE_CODEX_") else "FAKE_CODEX_" + k
            if v is None:
                monkeypatch.delenv(key, raising=False)
            else:
                monkeypatch.setenv(key, str(v))

    mode("pass")
    return mode


# ——————————————————————————— W2 夹具（LaTeX→Word 导出与回收；前缀 w2_）———————————————————————————
# 函数体在 `test_w2_helpers.py`；这里只登记夹具。tectonic 与 pandoc 都真跑（缺工具即失败，不 skip）。


@pytest.fixture(scope="session")
def w2_exported_base(tmp_path_factory):
    """`fixtures/tex` 副本补上 W2 内容后编译并导出一次（整个会话复用；**只读**，测试请用 `w2_project`）。"""
    from test_w2_helpers import make_exported_base

    return make_exported_base(tmp_path_factory.mktemp("w2_base"))


@pytest.fixture
def w2_project(w2_exported_base, tmp_path, monkeypatch):
    """已编译并导出的 W2 夹具工程的 tmp 副本（`SCI_PROJECT` 已指过去），返回项目根。"""
    dst = tmp_path / "w2_tex"
    shutil.copytree(w2_exported_base, dst)
    monkeypatch.setenv("SCI_PROJECT", str(dst))
    return dst


# ——————————————————————————— W3 夹具（Word 稿 IEEE 双栏版式；前缀 w3_）———————————————————————————
# 函数体在 `test_w3_helpers.py`；tectonic 与 pandoc 都真跑。


@pytest.fixture(scope="session")
def w3_rich_base(tmp_path_factory):
    """W2 夹具 + 首字下沉、跨栏图、三线表、多行带号公式、三级标题；编译并以 ieee 版式导出一次（**只读**，测试用 `w3_rich`）。"""
    from test_w3_helpers import make_rich_base

    return make_rich_base(tmp_path_factory.mktemp("w3_base"))


@pytest.fixture
def w3_rich(w3_rich_base, tmp_path, monkeypatch):
    """`w3_rich_base` 的 tmp 副本（`SCI_PROJECT` 已指过去），返回项目根。"""
    dst = tmp_path / "w3_tex"
    shutil.copytree(w3_rich_base, dst)
    monkeypatch.setenv("SCI_PROJECT", str(dst))
    return dst


# ——————————————————————————— W8 夹具（图数下限；前缀 w8_）———————————————————————————
# S3 `check_figure_spec` 按画像 `figure_count_min` / `figure_count_target`（缺省 8 / 10）数图（W8-A）。
# 两张图的 2C 夹具（`figures`）专测别的规则；它的画像在这里改成下限 0、目标 0——**改夹具画像，不削弱规则**。
# 画像换目录走 `paths.journals_dir` 的 monkeypatch（与 `test_2d_limits` 同一做法），真实加载路径照走。
# 图数规则本身的正反例在 `test_w8_figure_count.py`（那里用真画像与缺省值）。


@pytest.fixture
def w8_figure_floor_off(tmp_path, monkeypatch):
    """把画像目录换成 tmp 里的真画像副本（`figure_count_min: 0`、`figure_count_target: 0`），返回画像路径。"""
    from core import paths

    src = paths.HARNESS_ROOT / "assets" / "journals" / "TII" / "regular_paper" / "initial.json"
    prof = json.loads(src.read_text(encoding="utf-8"))
    prof.update(figure_count_min=0, figure_count_target=0)
    d = tmp_path / "journals_w8_floor_off"
    f = d / "TII" / "regular_paper" / "initial.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(prof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    monkeypatch.setattr(paths, "journals_dir", lambda: d)
    return f
