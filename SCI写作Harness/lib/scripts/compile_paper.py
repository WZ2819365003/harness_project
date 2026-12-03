#!/usr/bin/env python3
"""compile_paper.py —— 在干净临时目录里用 tectonic 编译 `paper/main.tex`（切片 2 §3D / §6D-19 / §7D-11）。

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/compile_paper.py

步骤（顺序即契约）：

1. **先删旧产物**：`build/{paper.pdf, main.log, main.blg, compile_record.json, deps.json, compile_console.log}`
   与残留的 `build/tmp_*`。编译失败时盘上不许留着上一次的 PDF——「旧 PDF 假绿」就是这么来的。
2. 建 `build/tmp_<时间戳>/`，把 `paper/**` → `tmp/paper/`、`figures/out/**` → `tmp/figures/out/`
   逐字节复制（跳过 `.` 开头的路径段），**边复制边算 sha256**：记录里的输入就是 tectonic 实际看到的字节。
3. `tectonic -X compile main.tex --bundle <锁定 URL> --outdir tmp/out --keep-logs --keep-intermediates
   --makefile-rules tmp/out/deps.mk`（cwd = `tmp/paper`；`--only-cached` 可选，禁网）。
4. `rc == 0` 才把 `main.pdf` 复制为 `build/paper.pdf`；日志（`main.log`/`main.blg`）与控制台输出无论成败都留。
   BibTeX 产出的 `main.bbl` 复制为 `build/main.bbl`（W2：Word 导出按它的 `\\bibitem` 顺序编号参考文献），
   记录里加 `bbl_sha`（没有 bbl → null）。旧的 `build/main.bbl` 与其他旧产物一起在第 1 步删掉。
5. 写 `build/deps.json`（解析 `\\input/\\include/\\includegraphics/\\bibliography` + 模板 + `evidence.tex` +
   `refs.bib`，并附 tectonic `--makefile-rules` 报告的实际读取文件）与 `build/compile_record.json`：
   `{rc, tectonic_version, bundle{url, source, digest, lock_digest}, inputs[{scope, path, sha256}], log_sha,
   pdf_sha, mode, when, elapsed_s, pages, command}`。
6. 删临时目录（`--keep-tmp` 保留以便排查）。

编译失败 → `block compile_failed`（退 2）；`check_compile` 是 S6 的判定者，这里只把现场留全。
**本脚本是构建器，不是闸**：S6 的 runner 不调它，由人在跑 S6 之前先跑。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from core.store import atomic_write_json  # noqa: E402
from pdf_kit import compile_log as CL  # noqa: E402
from pdf_kit import layout  # noqa: E402

__all__ = ["main", "dependency_manifest", "engine_dependencies"]

OLD_PRODUCTS = ("pdf", "log", "blg", "record", "deps", "console")


def _copy_tree(root: Path, tmp: Path) -> list[dict[str, str]]:
    """把编译输入逐字节复制进 `tmp`（保持相对项目根的布局），返回边复制边算的摘要。"""
    items: list[dict[str, str]] = []
    for rel, src in CL.iter_input_files(root):
        data = src.read_bytes()
        dst = tmp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        items.append({"scope": "project", "path": rel, "sha256": CL.sha256_bytes(data)})
    tpl = CL.template_path()
    items.append({
        "scope": "harness",
        "path": CL.template_rel(),
        "sha256": CL.sha256_file(tpl) if tpl.is_file() else "MISSING",
    })
    return items


def _sha_or_none(p: Path) -> str | None:
    return CL.sha256_file(p) if p.is_file() else None


def engine_dependencies(deps_mk: Path, outdir: Path, tmp: Path) -> list[str]:
    """tectonic `--makefile-rules` 报告的实际读取文件，换算成相对项目根的路径。

    0.17 实测：依赖路径被写成「outdir 前缀 + 相对输入目录的名字」（`../out/refs.bib` 指的是
    `paper/refs.bib`），所以先剥掉 outdir 前缀，再相对 `tmp/paper` 解析。
    """
    if not deps_mk.is_file():
        return []
    text = deps_mk.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
    _, _, rhs = text.partition(":")
    paper_dir = tmp / "paper"
    prefix = str(Path("..") / outdir.name) if outdir.parent == tmp else str(outdir)
    out: list[str] = []
    for tok in rhs.split():
        name = tok
        for pre in (prefix + "/", str(outdir) + "/"):
            if name.startswith(pre):
                name = name[len(pre):]
                break
        p = (paper_dir / name).resolve()
        try:
            rel = p.relative_to(tmp.resolve()).as_posix()
        except ValueError:
            continue
        if rel not in out:
            out.append(rel)
    return sorted(out)


def dependency_manifest(root: Path) -> dict[str, Any]:
    """解析出的依赖清单（`build/deps.json` 的 `files` 部分）。"""
    scan = layout.scan_tex(root)
    files: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(rel: str, kind: str, via: str, scope: str = "project") -> None:
        key = f"{scope}:{rel}"
        if key in seen:
            return
        seen.add(key)
        p = (paths.HARNESS_ROOT / rel) if scope == "harness" else (root / rel)
        files.append({
            "scope": scope, "path": rel, "kind": kind, "via": via,
            "sha256": _sha_or_none(p), "exists": p.is_file(),
        })

    for f in scan.files:
        add(f.rel, "tex", "main" if f.rel == "paper/main.tex" else "\\input")
    for g in scan.graphics:
        if g.resolved:
            add(g.resolved, "figure", "\\includegraphics")
    for _, _, names in scan.bibliographies:
        for n in names:
            add(f"paper/{n if n.endswith('.bib') else n + '.bib'}", "bib", "\\bibliography")
    add("paper/evidence.tex", "tex", "evidence")
    add("paper/refs.bib", "bib", "refs")
    add(CL.template_rel(), "template", "build_main_tex", scope="harness")
    missing = [
        {"file": w, "line": ln, "target": t, "kind": "tex"} for w, ln, t in scan.missing_inputs
    ] + [
        {"file": g.file, "line": g.line, "target": g.target, "kind": "figure"}
        for g in scan.graphics if not g.resolved
    ]
    return {"files": files, "missing": missing, "bundle_resources": ["IEEEtran.cls", "IEEEtran.bst"]}


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--only-cached", action="store_true",
                        help="禁网：只用 tectonic 本地缓存（缓存缺包即编译失败）")
    parser.add_argument("--keep-tmp", action="store_true", help="保留 build/tmp_<ts>/ 以便排查")
    parser.add_argument("--timeout", type=int, default=900, help="tectonic 超时秒数（缺省 900）")


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    P = paths.project_paths(root)
    B = CL.build_files(root)
    main_tex = P["paper"] / "main.tex"
    if not main_tex.is_file():
        raise FileNotFoundError("paper/main.tex 不存在；先跑 build_main_tex.py --mode review")
    mode = CL.read_mode(main_tex.read_text(encoding="utf-8"))
    if mode is None:
        raise ValueError(
            "paper/main.tex 没有 `% harness-mode: review|final` 标记——它不是 build_main_tex.py 生成的；"
            "重跑 build_main_tex.py"
        )

    binary = CL.find_tectonic()
    version = CL.tectonic_version(binary)
    lock_url, lock_digest = CL.locked_bundle()
    url = lock_url or CL.FALLBACK_BUNDLE_URL
    cache_dir = CL.tectonic_cache_dir(binary)

    # 1. 先删旧产物
    B["dir"].mkdir(parents=True, exist_ok=True)
    bbl = B["dir"] / "main.bbl"  # W2：Word 导出的参考文献编号来源
    for key in OLD_PRODUCTS:
        if B[key].exists():
            B[key].unlink()
    if bbl.exists():
        bbl.unlink()
    for old in B["dir"].glob("tmp_*"):
        if old.is_dir():
            shutil.rmtree(old, ignore_errors=True)

    # 2. 干净临时目录
    ts = datetime.now().strftime("%Y%m%dT%H%M%S_%f")
    tmp = B["dir"] / f"tmp_{ts}"
    tmp.mkdir(parents=True)
    inputs = _copy_tree(root, tmp)
    outdir = tmp / "out"
    outdir.mkdir()

    # 3. tectonic
    argv = [
        binary, "-X", "compile", "main.tex",
        "--bundle", url,
        "--outdir", str(outdir),
        "--keep-logs", "--keep-intermediates",
        "--makefile-rules", str(outdir / "deps.mk"),
    ]
    if args.only_cached:
        argv.append("--only-cached")
    t0 = time.monotonic()
    try:
        proc = subprocess.run(argv, cwd=str(tmp / "paper"), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=args.timeout)
        rc, console = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        rc, console = -1, f"tectonic 超时（{args.timeout} s）\n{exc.stdout or ''}{exc.stderr or ''}"
    elapsed = round(time.monotonic() - t0, 2)

    # 4. 搬产物（PDF 只在 rc == 0 时搬）
    pdf_src = outdir / "main.pdf"
    if rc == 0 and pdf_src.is_file():
        shutil.copyfile(pdf_src, B["pdf"])
    for name, key in (("main.log", "log"), ("main.blg", "blg")):
        if (outdir / name).is_file():
            shutil.copyfile(outdir / name, B[key])
    if rc == 0 and (outdir / "main.bbl").is_file():
        shutil.copyfile(outdir / "main.bbl", bbl)
    B["console"].write_text(console if isinstance(console, str) else str(console), encoding="utf-8")

    pages = None
    if B["pdf"].is_file():
        try:
            from pdf_kit.pages import page_count

            pages = page_count(B["pdf"])
        except Exception:  # noqa: BLE001 —— 页数只是记录；PDF 读不了由 check_* 判
            pages = None

    # 5. deps.json + compile_record.json
    deps = dependency_manifest(root)
    deps["engine_files"] = engine_dependencies(outdir / "deps.mk", outdir, tmp)
    parsed = {f["path"] for f in deps["files"] if f["scope"] == "project"}
    deps["engine_only"] = [p for p in deps["engine_files"] if p not in parsed]
    deps["version"] = 1
    deps["main"] = "paper/main.tex"
    atomic_write_json(B["deps"], deps)

    record = {
        "version": CL.RECORD_VERSION,
        "rc": rc,
        "mode": mode,
        "when": datetime.now().isoformat(timespec="seconds"),
        "elapsed_s": elapsed,
        "tectonic_version": version,
        "bundle": {
            "url": url,
            "source": "lock" if lock_url else "fallback",
            "digest": CL.cached_bundle_digest(url, cache_dir),
            "lock_digest": lock_digest,
            "cache_dir": str(cache_dir) if cache_dir else None,
            "only_cached": bool(args.only_cached),
        },
        "command": [Path(argv[0]).name, *(a.replace(str(root) + "/", "") for a in argv[1:])],
        "inputs": inputs,
        "log_sha": _sha_or_none(B["log"]),
        "pdf_sha": _sha_or_none(B["pdf"]),
        "bbl_sha": _sha_or_none(bbl),
        "pages": pages,
    }
    atomic_write_json(B["record"], record)

    # 6. 清临时目录
    if not args.keep_tmp:
        shutil.rmtree(tmp, ignore_errors=True)

    result = GateResult(target=args.target)
    if rc != 0 or record["pdf_sha"] is None:
        first_err = ""
        if B["log"].is_file():
            log = CL.parse_log(B["log"].read_text(encoding="utf-8", errors="replace"))
            issues = log.errors + log.missing_files
            if issues:
                first_err = f"；日志首个错误（build/main.log:{issues[0].log_line}）：{issues[0].message}"
        tail = " ".join(console.strip().splitlines()[-2:]) if console else ""
        result.add(Finding(
            file="build/main.log" if B["log"].is_file() else "build/compile_console.log", line=0,
            rule="compile_failed", severity="block",
            message=f"tectonic 退 {rc}，没有产出 PDF{first_err}（控制台：{tail[:300]}）",
            extra={"rc": rc, "elapsed_s": elapsed},
        ))
    if not args.json:
        print(json.dumps({k: record[k] for k in ("rc", "mode", "elapsed_s", "pages", "pdf_sha")},
                         ensure_ascii=False))
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="在 build/tmp_<ts>/ 干净目录里用 tectonic 编译 paper/main.tex，写 build/paper.pdf 与 compile_record.json",
        prog="compile_paper.py",
        add_arguments=_add_arguments,
    )
