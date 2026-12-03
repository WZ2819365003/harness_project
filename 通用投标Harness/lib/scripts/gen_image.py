#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 生图引擎（AI生图 skill 的执行脚本）。

把草稿里的 [IMAGE: 类型。提示词 | 图名] 占位，经生图 API 变成真实 png，
并（可选 --apply）把占位改写为 [IMAGE_ASSET: 素材库/AI生图/xx.png | 图名] 供 generate_docx 直插。

用法：
  # 单张：纯提示词
  python3 lib/scripts/gen_image.py --prompt "深色科技风…" --out 素材库/AI生图/测试.png
  # 单张：带参考图（风格/布局参照，走 images/edits）
  python3 lib/scripts/gen_image.py --prompt "…" --ref assets/标书素材/xx.png --out yy.png
  # 批量：扫草稿全部 [IMAGE:] 占位生成（默认 dry-run 只列清单；--go 才真调 API 花钱）
  python3 lib/scripts/gen_image.py --draft 草稿/1_xx.md [--go] [--apply] [--only 实况图]

开关：批量模式读项目 config/项目配置.json 的 "AI生图.启用"（缺省 false=关）。
      关闭时 --go 会拒绝执行（--force 可越过）。单张 --prompt 模式不受开关限制。
密钥：环境变量 MINIROUTER_API_KEY，或 lib/config/image_api.key（已 gitignore，一行一个 key）。
"""
from __future__ import annotations
import argparse, base64, json, os, re, sys, time, urllib.request, urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import figure_plan  # noqa: E402  单一图谱读写零件（兼容 list/object 两形）
ROOT = HERE.parent.parent
API_BASE = "https://minirouter.vip/v1"
MODEL = "gpt-image-2"
DEFAULT_SIZE = "1536x1024"   # 16:9 近似横版（gpt-image 系列支持 1024x1024 / 1536x1024 / 1024x1536）
DEFAULT_QUALITY = "low"      # ⚠ minirouter 网关 60s 超时：quality=low 约 45-55s 可过，medium/auto/high 复杂提示词必超时被掐

IMG_RE = re.compile(r"^\s*\[IMAGE:\s*(?:(实况图|非实况图|流程图|架构图|示意图)。)?([^\]|]+?)(?:\s*\|\s*([^\]]+))?\]\s*$", re.M)

# ---------- 密钥 ----------
def api_key() -> str:
    k = os.environ.get("MINIROUTER_API_KEY", "").strip()
    if not k:
        f = ROOT / "lib" / "config" / "image_api.key"
        if f.exists():
            k = f.read_text(encoding="utf-8").strip().splitlines()[0].strip()
    if not k:
        sys.exit("❌ 未找到 API key：设 MINIROUTER_API_KEY 或写入 lib/config/image_api.key")
    return k

# ---------- 提示词包装（三类图统一后缀，与写作子代理铁律一致） ----------
STYLE = {
    "实况图":  "深色科技数据大屏风格：深蓝近黑背景、青蓝辉光边框、橙黄高亮数据、顶部KPI指标卡，界面质感如真实虚拟电厂监控平台截图。",
    "非实况图": "白底浅色专业示意图风格：分层/分块布局、圆角矩形框、细箭头连线、企业蓝灰配色，如投标文件中的架构示意图。",
    "架构图":  "白底浅色专业架构图风格：水平分层、圆角矩形框、细箭头连线、企业蓝灰配色。",
    "示意图":  "白底浅色专业示意图风格：分块布局、圆角矩形框、细箭头连线、企业蓝灰配色。",
    "流程图":  "白底专业流程图风格：圆角矩形节点、单向箭头串联、企业蓝灰配色、可含泳道。",
}
COMMON = "全中文标注，文字简洁清晰无乱码，16:9横版，布局工整逻辑清晰，图中不加任何标题。信息密度适中：避免只有少量孤立图标卡，也避免堆满长句；由提示词的对象、关系与结果要求决定版式，不预设固定模板。方法图应读得出工作、衔接和产出；结果图应读得出具体判断关系。涉及空间分区、站点、资源、负荷、机会或风险时，采用浅色路网底图叠加专题图层，右下角配精简图例、指北针和比例尺。"

# V3 是提示词声明的软预算。它只帮助 dry-run 发现明显过密的声明，
# 不尝试从生成图片反推字数或节点数，也不把预算当作无条件硬闸。
DEFAULT_TEXT_MAX = 60
DEFAULT_NODES_MAX = 7
DEFAULT_PANELS_MAX = 6

_DENSE_PHRASES = (
    "信息密度较高", "信息密度高", "留白少", "文字墙", "每个环节配小图标",
    "一行产出注释", "上下泳道", "泳道矩阵", "8~12个面板", "8-12个面板",
)

def _declared_count(prompt: str, pattern: str) -> int | None:
    """读取提示词中明确写出的数量；未声明数量时返回 None。"""
    m = re.search(pattern, prompt, re.I)
    if not m:
        return None
    try:
        return int(m.group(1))
    except (TypeError, ValueError):
        return None


def validate_prompt_budget(prompt: str, typ: str = "", budget: dict | None = None) -> list[str]:
    """返回提示词声明层面的 WARN；不声称核验最终图片中的文字或节点。"""
    b = budget or {}
    text_max = int(b.get("text_max", DEFAULT_TEXT_MAX))
    nodes_max = b.get("nodes_max", DEFAULT_NODES_MAX if typ == "流程图" else None)
    panels_max = int(b.get("panels_max", DEFAULT_PANELS_MAX))
    warnings = []
    if nodes_max is not None:
        n = _declared_count(prompt, r"(\d+)\s*(?:个)?\s*节点")
        if n is not None and n > int(nodes_max):
            warnings.append(f"提示词声明 {n} 个节点，超过预算 {nodes_max}（仅提示词 WARN）")
    panels = _declared_count(prompt, r"(\d+)\s*(?:个)?\s*面板")
    if panels is not None and panels > panels_max:
        warnings.append(f"提示词声明 {panels} 个面板，超过预算 {panels_max}（仅提示词 WARN）")
    for phrase in _DENSE_PHRASES:
        if phrase in prompt:
            warnings.append(f"提示词含高密度指令“{phrase}”（仅提示词 WARN）")
    return warnings


def summarize_prompt_budget(prompt: str, typ: str = "", budget: dict | None = None) -> dict:
    """生成可写入配图图谱的提示词元数据与软预算告警。"""
    b = budget or {}
    return {
        "prompt_chars": len(prompt),
        "text_max": int(b.get("text_max", DEFAULT_TEXT_MAX)),
        "nodes_max": b.get("nodes_max", DEFAULT_NODES_MAX if typ == "流程图" else None),
        "warnings": validate_prompt_budget(prompt, typ, b),
    }


def _planned_budget(planned: list, typ: str, name: str) -> dict:
    """取声明条目的局部预算；没有匹配声明时使用 V3 默认值。"""
    for row in planned:
        if not isinstance(row, dict):
            continue
        label = str(row.get("unit") or row.get("module") or row.get("name") or "")
        if name and label and (name == label or name in label or label in name):
            source = row.get("budget") if isinstance(row.get("budget"), dict) else row
            return {k: source[k] for k in ("text_max", "nodes_max", "panels_max") if k in source}
    return {}

def wrap_prompt(typ: str, prompt: str) -> str:
    p = prompt.strip()
    sty = STYLE.get(typ or "", "")
    if sty and sty[:6] not in p:
        p = f"{p}。{sty}{COMMON}"
    else:
        p = f"{p}。{COMMON}"
    return p

# ---------- API 调用 ----------
# 底层走 curl：Cloudflare 会按 TLS 指纹掐 Python urllib（连接直接被重置），curl 不受影响
def _curl(args: list[str]) -> dict:
    import subprocess
    r = subprocess.run(["curl", "-sS", "--http1.1", "--max-time", "300", *args],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"curl 失败: {r.stderr.strip()[:300]}")
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"API 返回非 JSON: {r.stdout[:300]}")

def _post_json(url: str, payload: dict, key: str) -> dict:
    return _curl(["-X", "POST", url,
                  "-H", f"Authorization: Bearer {key}",
                  "-H", "Content-Type: application/json",
                  "-d", json.dumps(payload, ensure_ascii=False)])

def _post_multipart(url: str, fields: dict, files: dict, key: str) -> dict:
    args = ["-X", "POST", url, "-H", f"Authorization: Bearer {key}"]
    for k, v in fields.items():
        args += ["-F", f"{k}={v}"]
    for k, path in files.items():
        args += ["-F", f"{k}=@{path}"]
    return _curl(args)

def _save_from_resp(resp: dict, out: Path):
    d = (resp.get("data") or [{}])[0]
    if d.get("b64_json"):
        out.write_bytes(base64.b64decode(d["b64_json"]))
    elif d.get("url"):
        import subprocess
        r = subprocess.run(["curl", "-sSL", "--max-time", "300", "-o", str(out), d["url"]],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"下载图片失败: {r.stderr.strip()[:200]}")
    else:
        raise RuntimeError(f"API 响应无图: {json.dumps(resp, ensure_ascii=False)[:400]}")

def generate(prompt: str, out: Path, ref: str | None = None, size: str = DEFAULT_SIZE,
             quality: str = DEFAULT_QUALITY, retries: int = 2):
    key = api_key()
    out.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for att in range(retries + 1):
        try:
            if ref:
                resp = _post_multipart(f"{API_BASE}/images/edits",
                    {"prompt": prompt, "model": MODEL, "n": "1", "size": size, "quality": quality},
                    {"image": ref}, key)
            else:
                resp = _post_json(f"{API_BASE}/images/generations",
                    {"prompt": prompt, "model": MODEL, "n": 1, "size": size, "quality": quality}, key)
            _save_from_resp(resp, out)
            return
        except Exception as e:
            last = str(e)[:400]
            if att < retries:
                time.sleep(5 * (att + 1))
    raise RuntimeError(f"生图失败（重试{retries}次后）: {last}")

# ---------- 批量 ----------
def project_config(draft: Path) -> dict:
    for base in [draft.parent.parent, draft.parent]:
        f = base / "config" / "项目配置.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    return {}

def slug(name: str, i: int) -> str:
    s = re.sub(r"[\\/:*?\"<>|\s]+", "", (name or f"图{i:02d}"))[:24]
    return f"{i:02d}_{s}.png"

def batch(draft: Path, go: bool, apply: bool, only: str | None, size: str, quality: str, force: bool):
    text = draft.read_text(encoding="utf-8")
    hits = [(m.group(1) or "未标类型", m.group(2).strip(), (m.group(3) or "").strip(), m.group(0))
            for m in IMG_RE.finditer(text)]
    if only:
        hits = [h for h in hits if h[0] == only]
    if not hits:
        print("没有匹配的 [IMAGE:] 占位"); return
    cfg = project_config(draft)
    sw = bool((cfg.get("AI生图") or {}).get("启用"))
    outdir = draft.parent.parent / "素材库" / "AI生图"
    print(f"共 {len(hits)} 张 | 开关 AI生图.启用={sw} | 输出 {outdir}")
    if not go:
        for i, (typ, p, name, _) in enumerate(hits, 1):
            print(f"  [{i:02d}][{typ}] {name or '(无图名)'} ← {p[:50]}…")
            for warning in validate_prompt_budget(p, typ):
                print(f"   WARN: {warning}")
        print("\n（dry-run。加 --go 才真调 API 生成，花钱操作）"); return
    # 提示词硬 lint（lint_image_prompts）：有违规不许出图，先改提示词
    from lint_image_prompts import lint_one
    bad = [(name or f"#{i}", e) for i, (typ, p, name, _) in enumerate(hits, 1)
           if (e := lint_one({"type": typ, "prompt": p}))]
    if bad:
        for n, e in bad:
            print(f"❌ {n}: {'；'.join(e)}")
        sys.exit(f"❌ 提示词 lint 未通过 {len(bad)} 张（见 skills/AI生图 规则），修提示词后再 --go")
    if not sw and not force:
        sys.exit("❌ 项目 config『AI生图.启用』未开。确认要花钱批量生图：config 打开开关，或 --force")
    ok, fail = 0, []
    for i, (typ, p, name, marker) in enumerate(hits, 1):
        out = outdir / slug(name, i)
        try:
            print(f"[{i}/{len(hits)}] {typ} {name or ''} → {out.name} …", flush=True)
            generate(wrap_prompt(typ, p), out, size=size, quality=quality)
            ok += 1
            if apply:
                rel = f"素材库/AI生图/{out.name}"
                text = text.replace(marker, f"[IMAGE_ASSET: {rel} | {name or out.stem}]", 1)
        except Exception as e:
            fail.append((i, name, str(e)[:120])); print(f"   ⚠ {e}")
    if apply and ok:
        draft.write_text(text, encoding="utf-8")
        print(f"✅ 已把 {ok} 个 [IMAGE:] 改写为 [IMAGE_ASSET:]（草稿已更新，重跑 generate_docx 生效）")
    print(f"完成 {ok}/{len(hits)}" + (f"；失败 {len(fail)}: {fail}" if fail else ""))

def _hits(draft: Path):
    text = draft.read_text(encoding="utf-8")
    return text, [(m.group(1) or "未标类型", m.group(2).strip(), (m.group(3) or "").strip(), m.group(0))
                  for m in IMG_RE.finditer(text)]

def _plan_path(draft: Path) -> Path:
    return draft.parent.parent / "config" / "配图图谱.json"

def _load_plan(path: Path) -> list:
    """既有登记表（images）——经 figure_plan 兼容 list/object 两形读取。"""
    return figure_plan.images(path)

def _uniq_file(name: str, idx: int, used: set) -> tuple[str, int]:
    """给新图分配不与已登记文件冲突的 slug（避免跨图/跨章重名覆盖）。"""
    fn = slug(name, idx)
    while f"素材库/AI生图/{fn}" in used:
        idx += 1
        fn = slug(name, idx)
    return fn, idx

def emit_plan(draft: Path, out: Path | None):
    """导出/维护配图图谱（供外部生图器如 Codex image_gen 逐张生成）。
    追加式：既有图谱项（按提示词识别）保持 index/file 不变，只为草稿里新增的 [IMAGE:] 追加登记，
    新图分配不冲突的文件名。提示词已含风格与 16:9 描述，原样喂即可。"""
    _, hits = _hits(draft)
    out = out or _plan_path(draft)
    existing = _load_plan(out)
    planned_rows = figure_plan.planned(out)
    rows = list(existing)                                   # 保留全部既有登记（含已回填成 IMAGE_ASSET 的）
    for entry in rows:
        meta = summarize_prompt_budget(str(entry.get("prompt", "")), str(entry.get("type", "")),
                                       _planned_budget(planned_rows, str(entry.get("type", "")), str(entry.get("name", ""))))
        for field in ("prompt_chars", "text_max", "nodes_max"):
            entry.setdefault(field, meta[field])  # 补字段，不覆盖既有自定义预算或稳定路径
    by_prompt = {e.get("prompt"): e for e in existing}
    used = {e.get("file") for e in existing}
    next_id = max([e.get("index", 0) for e in existing], default=0)
    added = 0
    for (typ, p, name, _) in hits:
        if p in by_prompt:                                  # 稳定：既有项不动、不重编号
            continue
        next_id += 1
        fn, next_id = _uniq_file(name, next_id, used)
        used.add(f"素材库/AI生图/{fn}")
        meta = summarize_prompt_budget(p, typ, _planned_budget(planned_rows, typ, name))
        entry = {"index": next_id, "type": typ, "file": f"素材库/AI生图/{fn}",
                 "name": name or f"图{next_id:02d}", "prompt": p,
                 "prompt_chars": meta["prompt_chars"], "text_max": meta["text_max"],
                 "nodes_max": meta["nodes_max"]}
        rows.append(entry); by_prompt[p] = entry; added += 1
    if out:
        # 保留既有 planned 声明（对象形），只更新 images；无 planned 时 dump 回落写扁平 list。
        prev = figure_plan.load(out)
        figure_plan.dump(out, {"planned": prev.get("planned", []), "images": rows})
        print(f"✅ 图谱 {len(rows)} 张（本次新增 {added}）→ {out}")
    else:
        print(json.dumps(rows, ensure_ascii=False, indent=2))

def reconcile(draft: Path):
    """不调 API：把草稿里 [IMAGE:] 占位中、目标 png 已存在的，就地改写为 [IMAGE_ASSET:]。
    映射按【图谱提示词】稳定命中（不靠当前占位位序，避免部分回填后序号漂移/错图）；
    无图谱时回退旧的位序命名。缺图的占位保持不动并列出。"""
    text, hits = _hits(draft)
    root = draft.parent.parent
    by_prompt = {e.get("prompt"): e for e in figure_plan.images(_plan_path(draft))}
    done, miss = 0, []
    for i, (typ, p, name, marker) in enumerate(hits, 1):
        e = by_prompt.get(p)
        if e:                                               # 稳定映射：按提示词命中图谱项
            fn = e["file"].split("/")[-1]; disp = e.get("name") or name or Path(fn).stem
        else:                                               # 无图谱回退位序
            fn = slug(name, i); disp = name or Path(fn).stem
        if (root / "素材库" / "AI生图" / fn).exists():
            text = text.replace(marker, f"[IMAGE_ASSET: 素材库/AI生图/{fn} | {disp}]", 1)
            done += 1
        else:
            miss.append((i, disp))
    if done:
        draft.write_text(text, encoding="utf-8")
    print(f"✅ 回填 {done}/{len(hits)} 张（草稿已更新，重跑 generate_docx 生效）")
    if miss:
        print(f"⚠ 仍缺 {len(miss)} 张（占位保留，待生成）：" + "，".join(f"[{i}]{n}" for i, n in miss))

def main():
    ap = argparse.ArgumentParser(description="AI 生图（minirouter / gpt-image-2）")
    ap.add_argument("--prompt"); ap.add_argument("--out")
    ap.add_argument("--ref", help="参考图路径（走 images/edits）")
    ap.add_argument("--draft", help="批量：草稿 md 路径")
    ap.add_argument("--go", action="store_true", help="批量模式真正调 API（默认 dry-run）")
    ap.add_argument("--apply", action="store_true", help="生成后把 [IMAGE:] 改写为 [IMAGE_ASSET:]")
    ap.add_argument("--only", choices=["实况图", "非实况图", "流程图", "架构图", "示意图"])
    ap.add_argument("--size", default=DEFAULT_SIZE)
    ap.add_argument("--quality", default=DEFAULT_QUALITY, choices=["low","medium","high","auto"], help="⚠ 网关60s超时，非low大概率被掐")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--raw", action="store_true", help="单张模式不加风格/通用后缀，提示词原样发送")
    ap.add_argument("--plan-out", help="导出配图清单(图谱)json到指定文件，供外部生图器(Codex image2)逐张生成")
    ap.add_argument("--reconcile", action="store_true", help="不调API：把已生成的png就地回填为[IMAGE_ASSET:]（配合Codex生成）")
    a = ap.parse_args()
    if a.reconcile and a.draft:
        reconcile(Path(a.draft)); return
    if a.plan_out is not None and a.draft:
        emit_plan(Path(a.draft), Path(a.plan_out) if a.plan_out else None); return
    if a.prompt:
        out = Path(a.out or "gen_image_out.png")
        p = a.prompt if a.raw else f"{a.prompt.strip()}。{COMMON}"
        generate(p, out, ref=a.ref, size=a.size, quality=a.quality)
        print(f"✅ {out} ({out.stat().st_size//1024} KB)")
    elif a.draft:
        batch(Path(a.draft), a.go, a.apply, a.only, a.size, a.quality, a.force)
    else:
        ap.print_help()

if __name__ == "__main__":
    main()
