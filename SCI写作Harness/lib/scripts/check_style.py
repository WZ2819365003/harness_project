#!/usr/bin/env python3
"""S5 文风闸（W10-A；**只读**；全部 warn，不阻断审阅稿，也不阻断投稿目标）。

对本稿算与投稿范例同一套统计量（`lib/style_kit`），与写作画像
`assets/journals/<J>/<type>/exemplar_profile.json`（`build_exemplar_profile.py` 生成；没有画像 → harness 缺省阈值）比：

| rule | 查什么 | 阈值（画像键；缺省） |
|---|---|---|
| `abstract_too_long` | 摘要词数 > 上限 | `abstract_words_max`；250 |
| `hedge_density_high` | 摘要 + 正文里含限定语的句数 / 千词 > 上限（清单用画像 `method.hedge_patterns`） | `hedge_per_1000_words_max`；3.0 |
| `spelling_mixed` | 美式 / 英式变体混用，或整体体系与画像不符 | `spelling_system`；US |
| `contribution_not_claim` | 引言贡献条目以否定 / 免责分句收尾（逐条报） | `contribution_disclaimer_share_max`；0 |
| `refs_too_few` | 参考文献数 < 下限 | `refs_min`；30 |
| `refs_recent_share_low` | 近五年（检查当年 − 文献年份 ≤ `recent_window_years`）占比 < 下限 | `refs_recent_share_min`；0.30 |
| `related_work_listy` | 文献综述段（「相关工作」节 ∪ 引言带引用段）引用 ≥ N 篇却没有一个比较 / 综合词（逐段报） | `related_work_listy_min_cites`；3 |

每条消息都写**实测值、阈值、阈值出处**（画像路径 + `threshold_basis`，或「harness 缺省」）。

**正文来源**（`--source auto` 缺省）：`build/docx/flat.tex`（或 `build/flat.tex`）存在且不比 `paper/sections/*.tex`、
`paper/refs.bib` 旧 → 用 flat（`\\EV`/`\\MF` 已渲染、引用已编号）；否则用 `paper/sections/*.tex`（按 `config/paper.json`
的 `sections[]` 顺序）+ `paper/refs.bib`（只算被引的键）。用了哪一个、为什么，写在每条 finding 的 `extra.source`
与 stderr 首行。

执行错误（→ 2）：既没有 flat.tex 也没有 `paper/sections/*.tex`；画像文件存在但不是合法 JSON / 阈值类型不对。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_style.py \\
        --target review|submission [--json] [--profile <exemplar_profile.json>] [--source auto|flat|sections]
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from style_kit import text as T  # noqa: E402
from style_kit.document import Document, read_flat_tex, read_sections_tex  # noqa: E402
from style_kit.measure import DEFAULT_BASIS, DEFAULT_THRESHOLDS, measure_document  # noqa: E402

PROFILE_NAME = "exemplar_profile.json"
FLAT_CANDIDATES = ("build/docx/flat.tex", "build/flat.tex")


def _today_year() -> int:
    """「近五年」的参照年（测试 monkeypatch 这里）。"""
    return datetime.date.today().year


def _add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--profile", default=None,
                   help="写作画像路径（缺省按 config/paper.json 的 journal/article_type 找 "
                        f"assets/journals/<J>/<type>/{PROFILE_NAME}；找不到用 harness 缺省阈值）")
    p.add_argument("--source", choices=("auto", "flat", "sections"), default="auto",
                   help="正文来源：auto（缺省：flat.tex 不比 sections 旧才用它）/ flat / sections")


# ——————————————————————————— 来源与画像 ———————————————————————————

def _paper_config(root: Path) -> dict[str, Any]:
    try:
        doc = json.loads((root / "config" / "paper.json").read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _section_files(root: Path, cfg: dict[str, Any]) -> list[tuple[str, Path]]:
    sec_dir = root / "paper" / "sections"
    if not sec_dir.is_dir():
        return []
    order = [s for s in cfg.get("sections") or [] if isinstance(s, str)]
    files: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for name in order:
        p = sec_dir / f"{name}.tex"
        if p.is_file():
            files.append((f"paper/sections/{name}.tex", p))
            seen.add(p.name)
    for p in sorted(sec_dir.glob("*.tex")):                 # sections[] 没列到的文件也算（排在后面）
        if p.name not in seen:
            files.append((f"paper/sections/{p.name}", p))
    return files


def load_draft(root: Path, mode: str, year: int) -> tuple[Document, str, str]:
    """→ (文档, 来源说明, 缺省报告位置)。来源说明写进每条 finding 的 `extra.source`；
    没有具体行的 finding（拼写、引用数）报在缺省位置（flat.tex 或 `paper/sections`）。"""
    cfg = _paper_config(root)
    sections = _section_files(root, cfg)
    bib = root / "paper" / "refs.bib"
    flat_rel = next((r for r in FLAT_CANDIDATES if (root / r).is_file()), None)
    newest_src = max([p.stat().st_mtime for _, p in sections] + ([bib.stat().st_mtime] if bib.is_file() else []),
                     default=None)
    why = ""
    use_flat = False
    if mode == "flat":
        if flat_rel is None:
            raise FileNotFoundError(f"--source flat：{' / '.join(FLAT_CANDIDATES)} 都不存在（先跑 export_docx.py）")
        use_flat, why = True, "--source flat"
    elif mode == "sections":
        use_flat, why = False, "--source sections"
    elif flat_rel is not None and (newest_src is None or (root / flat_rel).stat().st_mtime >= newest_src):
        use_flat, why = True, "不比 paper/sections、refs.bib 旧"
    elif flat_rel is not None:
        why = f"{flat_rel} 比 paper/sections 或 refs.bib 旧，未用"
    else:
        why = "没有 build/docx/flat.tex"

    if use_flat:
        doc = read_flat_tex(root / flat_rel, rel=flat_rel, year=year)
        return doc, f"{flat_rel}（{why}）", flat_rel
    if not sections:
        raise FileNotFoundError(
            "没有可查的正文：paper/sections/*.tex 与 build/docx/flat.tex 都不存在——没查不等于没问题")
    doc = read_sections_tex(sections, bib_path=bib if bib.is_file() else None, bib_rel="paper/refs.bib", year=year)
    return doc, f"paper/sections/*.tex + paper/refs.bib（{why}）", "paper/sections"


class Thresholds:
    """阈值解析：画像 `thresholds` 里有、类型对 → 用画像（出处 = 画像路径 + `threshold_basis`）；否则 harness 缺省。"""

    _TYPES: dict[str, tuple[type, ...]] = {
        "abstract_words_max": (int, float),
        "hedge_per_1000_words_max": (int, float),
        "refs_min": (int, float),
        "refs_recent_share_min": (int, float),
        "recent_window_years": (int,),
        "related_work_listy_min_cites": (int, float),
        "spelling_system": (str,),
        "contribution_disclaimer_share_max": (int, float),
    }

    def __init__(self, profile: dict[str, Any] | None, profile_rel: str | None) -> None:
        self.profile = profile or {}
        self.profile_rel = profile_rel
        th = self.profile.get("thresholds") or {}
        if not isinstance(th, dict):
            raise ValueError(f"画像 {profile_rel} 的 thresholds 不是对象")
        basis = self.profile.get("threshold_basis") or {}
        self.values: dict[str, Any] = {}
        self.sources: dict[str, str] = {}
        for key, default in DEFAULT_THRESHOLDS.items():
            v = th.get(key)
            if v is not None:
                if isinstance(v, bool) or not isinstance(v, self._TYPES[key]):
                    raise ValueError(f"画像 {profile_rel} 的 thresholds.{key} 类型不对：{v!r}")
                self.values[key] = v
                b = basis.get(key) if isinstance(basis, dict) else None
                self.sources[key] = f"{profile_rel}：{b or f'thresholds.{key}'}"
            else:
                self.values[key] = default
                self.sources[key] = f"harness 缺省（{DEFAULT_BASIS[key]}）" + (
                    f"；画像 {profile_rel} 没给这个键" if profile_rel else "")

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def src(self, key: str) -> str:
        return self.sources[key]

    def hedges(self) -> T.HedgeMatcher:
        pats = (self.profile.get("method") or {}).get("hedge_patterns")
        if isinstance(pats, list) and pats and all(isinstance(x, str) for x in pats):
            return T.HedgeMatcher(pats)
        return T.HedgeMatcher()


def load_thresholds(root: Path, explicit: str | None) -> Thresholds:
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise FileNotFoundError(f"--profile {explicit} 不存在")
    else:
        cfg = _paper_config(root)
        j, t = cfg.get("journal"), cfg.get("article_type")
        if not (isinstance(j, str) and isinstance(t, str)):
            return Thresholds(None, None)
        path = paths.journals_dir() / j / t / PROFILE_NAME
        if not path.is_file():
            return Thresholds(None, None)
    try:
        rel = path.resolve().relative_to(paths.HARNESS_ROOT).as_posix()
    except ValueError:
        rel = str(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"写作画像 {rel} 读不了（{exc}）——重跑 build_exemplar_profile.py 或修好它") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"写作画像 {rel} 不是 JSON 对象")
    return Thresholds(doc, rel)


# ——————————————————————————— 主流程 ———————————————————————————

def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.0%}"


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    year = _today_year()
    th = load_thresholds(root, args.profile)
    doc, source, main_file = load_draft(root, args.source, year)
    print(f"check_style: 正文来源 = {source}；阈值 = {th.profile_rel or 'harness 缺省（无写作画像）'}", file=sys.stderr)
    m = measure_document(doc, th.hedges(), listy_min_cites=int(th["related_work_listy_min_cites"]))
    n = m.numbers
    result = GateResult(target=args.target)

    def warn(rule: str, message: str, *, file: str, line: int = 0, measured: Any = None,
             threshold: Any = None, key: str | None = None, **extra: Any) -> None:
        ex = {"measured": measured, "threshold": threshold, "source": source, **extra}
        if key:
            ex["threshold_key"] = key
            ex["threshold_source"] = th.src(key)
        result.add(Finding(file=file, line=line, rule=rule, severity="warn", message=message, extra=ex))

    # 1. 摘要长度
    limit = th["abstract_words_max"]
    if n["abstract_words"] > limit:
        warn("abstract_too_long",
             f"摘要 {n['abstract_words']} 词 > 上限 {limit}（阈值出处：{th.src('abstract_words_max')}）；"
             "IEEE 摘要按 问题 → 空白 → 方法 → 验证 → 结果 写，限定至多一句，细节留给正文",
             file=doc.abstract_file or main_file, line=doc.abstract_line,
             measured=n["abstract_words"], threshold=limit, key="abstract_words_max")

    # 2. 限定语密度
    limit = th["hedge_per_1000_words_max"]
    if n["hedge_per_1000_words"] > limit:
        top = m.hedge_hits.most_common(6)
        first = m.hedge_locations[0] if m.hedge_locations else (main_file, 0, "")
        warn("hedge_density_high",
             f"限定句密度 {n['hedge_per_1000_words']}/千词（{n['hedge_sentences']} 句 / "
             f"{n['abstract_words'] + n['body_words']} 词）> 上限 {limit}（阈值出处：{th.src('hedge_per_1000_words_max')}）；"
             f"最常见：{', '.join(f'{p!r}×{c}' for p, c in top)}。把限定集中到 Limitations 段，正文陈述用肯定句",
             file=first[0] or main_file, line=first[1],
             measured=n["hedge_per_1000_words"], threshold=limit, key="hedge_per_1000_words_max",
             top_patterns=top, locations=[f"{f}:{ln}" for f, ln, _ in m.hedge_locations[:20]])

    # 3. 拼写体系
    want = th["spelling_system"]
    sc = m.spelling
    if sc is not None and sc.system != "none" and (sc.system == "mixed" or sc.system != want):
        wrong = sc.uk_words if want == "US" else sc.us_words
        listing = ", ".join(f"{w}×{c}" for w, c in wrong.most_common(10)) or "—"
        warn("spelling_mixed",
             f"拼写体系 {sc.system}（美式变体 {sc.us} / 英式变体 {sc.uk}），应统一为 {want}"
             f"（阈值出处：{th.src('spelling_system')}）；需改的变体：{listing}",
             file=main_file, measured={"system": sc.system, "us": sc.us, "uk": sc.uk}, threshold=want,
             key="spelling_system", families=n["spelling"]["families"])

    # 4. 贡献条目形态
    items = m.contributions
    share_max = th["contribution_disclaimer_share_max"]
    n_disc = sum(1 for _, d, _ in items if d)
    if items and n_disc / len(items) > share_max:
        for k, (para, disc, hits) in enumerate(items, 1):
            if not disc:
                continue
            clause = T.last_clause(para.text)
            warn("contribution_not_claim",
                 f"贡献条目 {k}/{len(items)} 以免责分句收尾（命中：{', '.join(hits)}）：「{clause[:100]}」；"
                 f"本稿 {n_disc}/{len(items)} 条是免责句 > 上限 {share_max:.0%}（阈值出处："
                 f"{th.src('contribution_disclaimer_share_max')}）。贡献条目写主张（做了什么、得到什么），限定移到 Limitations",
                 file=para.file or main_file, line=para.line, measured=round(n_disc / len(items), 4),
                 threshold=share_max, key="contribution_disclaimer_share_max", item=k, hits=hits)

    # 5–6. 参考文献
    refs_file = "paper/refs.bib" if doc.kind == "sections" else main_file
    limit = th["refs_min"]
    if n["references"] < limit:
        warn("refs_too_few",
             f"参考文献 {n['references']} 篇 < 下限 {limit}（阈值出处：{th.src('refs_min')}）；"
             "补最接近工作、近五年同领域期刊文献（W10-B 文献检索）",
             file=refs_file, measured=n["references"], threshold=limit, key="refs_min")
    window = int(th["recent_window_years"])
    if n["references"]:
        from style_kit.measure import reference_year

        dated = [y for y in (reference_year(r, latest=year) for r in doc.references) if y is not None]
        recent = [y for y in dated if year - y <= window]
        share = round(len(recent) / n["references"], 4)
        limit = th["refs_recent_share_min"]
        if share < limit:
            warn("refs_recent_share_low",
                 f"近 {window} 年文献占比 {_pct(share)}（{len(recent)}/{n['references']} 篇，参照年 {year}，"
                 f"即 {year - window} 年及以后）< 下限 {_pct(limit)}（阈值出处：{th.src('refs_recent_share_min')}）",
                 file=refs_file, measured=share, threshold=limit, key="refs_recent_share_min",
                 reference_year=year, window_years=window)

    # 7. 文献段罗列
    need = int(th["related_work_listy_min_cites"])
    for para, cites, terms in m.literature:
        if cites >= need and not terms:
            head = " ".join(para.text.split()[:12])
            warn("related_work_listy",
                 f"文献段引了 {cites} 篇却没有一个比较 / 综合词（however、whereas、unlike、in contrast、"
                 f"compared with、limitation …）；≥ {need} 篇即算逐条罗列（阈值出处："
                 f"{th.src('related_work_listy_min_cites')}）。按主题综合，写出最接近工作的不足与本文的差异：「{head} …」",
                 file=para.file or main_file, line=para.line, measured=cites, threshold=need,
                 key="related_work_listy_min_cites", cites=cites)
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S5 文风闸（只读，全部 warn）：摘要长度、限定语密度、拼写体系、贡献条目形态、引用数与近五年占比、文献段罗列",
        prog="check_style.py",
        add_arguments=_add_arguments,
    )
