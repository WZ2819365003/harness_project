#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 生图引擎（AI生图 skill 的执行脚本）。

把草稿里的 [IMAGE: 类型。提示词 | 图名] 占位，经生图 API 变成真实 png，
并（可选 --apply）把占位改写为 [IMAGE_ASSET: 素材库/AI生图/xx.png | 图名] 供 generate_docx 直插。

用法：
  # 单张：纯提示词
  python3 lib/scripts/gen_image.py --prompt "深色科技风…" --out 素材库/AI生图/测试.png
  # 单张：带参考图（风格/布局参照，走 images/edits）
  python3 lib/scripts/gen_image.py --prompt "…" --ref 素材库/参考图.png --out yy.png
  # 批量：扫草稿全部 [IMAGE:] 占位生成（默认 dry-run 只列清单；--go 才真调 API 花钱）
  python3 lib/scripts/gen_image.py --draft 草稿/05_技术方案.md [--go] [--apply] [--only 附图]
  # Codex 通道（首选）：出任务书 → 逐批交 Codex 生成 → 认领回填
  python3 lib/scripts/gen_image.py --taskbook
  python3 lib/scripts/gen_image.py --adopt 路径清单.txt [--dry]
  python3 lib/scripts/gen_image.py --show-prompt 图名片段      # 重画时取回提示词

开关：批量模式读项目 config/项目配置.json 的 "AI生图.启用"（缺省 false=关）。
      关闭时 --go 会拒绝执行（--force 可越过）。单张 --prompt 模式不受开关限制。
密钥：环境变量 MINIROUTER_API_KEY，或 lib/config/image_api.key（已 gitignore，一行一个 key）。
"""
from __future__ import annotations

import argparse, base64, json, os, re, sys, time, urllib.request, urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
API_BASE = "https://minirouter.vip/v1"
MODEL = "gpt-image-2"
DEFAULT_SIZE = "1536x1024"   # 16:9 近似横版（gpt-image 系列支持 1024x1024 / 1536x1024 / 1024x1536）
DEFAULT_QUALITY = "low"      # ⚠ minirouter 网关 60s 超时：quality=low 约 45-55s 可过，medium/auto/high 复杂提示词必超时被掐

# 类型词表就是本框架的两套范式（见 assets/presets/生图范式.md 与 skills/AI生图）。
# 别再塞投标 harness 的「实况图/流程图/架构图」——那套词表在专利侧一个都对不上，
# 结果是每张图都被标成「未标类型」，范式校验形同虚设。
IMG_RE = re.compile(
    r"^\[IMAGE:\s*(?:(附图|界面|实景)。)?([^\]|]+?)(?:\s*\|\s*([^\]]+))?\]\s*$", re.M)
# 只用来发现"写了 [IMAGE: 却没被 IMG_RE 收走"的行——静默漏图是最贵的失败
LOOSE_IMG_RE = re.compile(r"^.*\[IMAGE:.*$", re.M)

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

# ---------- 提示词包装（两套范式，与 assets/presets/生图范式.md 一致） ----------
# 交底书的图分两类，风格截然不同：
#   附图范式（1–5 章）：白底黑线，是正式附图候选——国知局正式附图以黑白线条为原则
#   界面范式（第 6 章）：界面版面示意，允许克制功能色，佐证工程落地
STYLE = {
    # 本框架的两套范式（IMG_RE 的类型词表就是这两个键）
    "附图":      "Image 2直接生成的PNG位图，禁止SVG、SVG转PNG及程序制图替代。"
                  "白底黑线示意图风格：圆角矩形框、黑色细箭头连线，"
                  "无灰度渐变、无装饰色块、无立体阴影，图内不写标题或图号，"
                  "只画正文已经定义的实体，可直接作为正式附图候选。",
    "界面":      "真实产品页面观感的截图风格：导航栏、面包屑、带刻度与图例的图表、"
                  "带表头底色与斑马纹的表格，企业蓝为主色、卡片圆角与轻微阴影，"
                  "不出现任何公司名与品牌。",
    # 以下为旧口径键，仅作兼容保留
    "技术路线图": "白底黑线技术路线示意图风格：横向分段、圆角矩形框、黑色细箭头连线，"
                  "无灰度渐变、无装饰色块、无立体阴影。",
    "流程图":    "白底黑线流程图风格：纵向或横向节点串联、圆角矩形框、黑色单向箭头，"
                  "判断处用菱形框，无灰度渐变、无装饰色块。",
    "架构图":    "白底黑线分层架构示意图风格：自下而上分层、圆角矩形框、黑色细箭头标注接口，"
                  "无灰度渐变、无装饰色块。",
    "示意图":    "白底黑线示意图风格：分块布局、圆角矩形框、黑色细箭头连线，"
                  "无灰度渐变、无装饰色块。",
    "界面示意图": "界面版面示意图风格：顶部标题栏与导航页签、一行指标卡、中央主图表区、"
                  "左右侧面板、底部表格区，允许克制的功能色区分区块，不出现任何公司名与品牌。",
}
# 兼容写法：草稿里若沿用投标口径的"实况图/非实况图"，映射到交底书的两套范式
STYLE["实况图"] = STYLE["界面示意图"]
STYLE["非实况图"] = STYLE["示意图"]

COMMON = "全中文标注，文字简洁清晰无乱码，16:9横版，布局工整逻辑清晰，图中不加任何标题。"

# 附图范式（1–5 章）禁止出现的界面词——用错范式的图代理师没法当正式附图用
INTERFACE_ONLY_TYPES = {"界面", "界面示意图", "实况图"}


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
    # 写了占位却没被收走 = 静默漏图。实测踩过：标记后面粘着正文（`[IMAGE: …]接着写…`），
    # 占位数 9 张、盘点只出 8 张，一路漏到装配才发现。这里当场报出来并中止。
    # strip：IMG_RE 尾部的 `\s*$` 在 MULTILINE 下会把换行一并吃进 group(0)，
    # 不归一化会把每一张合法图都误判成 stray。
    matched = {m.group(0).strip() for m in IMG_RE.finditer(text)}
    stray = [ln for ln in LOOSE_IMG_RE.findall(text) if ln.strip() not in matched]
    if stray:
        print(f"❌ {len(stray)} 处 [IMAGE: 占位格式不合法，未被收录（会静默漏图）：")
        for ln in stray:
            print(f"  - {ln.strip()[:70]}…")
        print("  规范：`[IMAGE: 附图|界面|实景。提示词 | 图名]` 独占一行，"
              "闭合 ] 之后不得再接正文")
        raise SystemExit(1)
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
        print("\n（dry-run。加 --go 才真调 API 生成，花钱操作）"); return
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

# ---------- Codex 通道（首选通道的正门） ----------
# Codex CLI 的 image_gen 是首选通道（本地、无网关超时），但它此前**没有任何脚本入口**：
# 任务书靠手拼、返回路径靠手抄、尺寸与 md5 靠手核、[IMAGE:]→[IMAGE_ASSET:] 靠临时脚本回填，
# 回填之后提示词随标记一起消失——某张图被复核闸判重画时，只能凭记忆把提示词重写一遍。
# 机制建了没入口等于没建。这里补两个动作：
#   --taskbook  盘点全部章草稿的 [IMAGE:]，全稿统一编号，出分批任务书，并把提示词存档
#   --adopt F   读 Codex 返回的路径清单（一行一个，按任务书顺序），核格式/横版/md5 后
#               复制进 素材库/AI生图/ 并回填草稿（先备份）
PROMPT_ARCHIVE = "提示词存档.json"
TASK_MANIFEST = "任务清单.json"
TASK_HEAD = ("必须调用 image_gen 工具生成图片，严禁编写任何 Python／PIL／matplotlib／SVG／HTML 代码绘图"
             "（代码画图量不准中文字宽，会裁字、撑破边框）。"
             "请用你的 image_gen 工具依次生成 {n} 张图，一次只生成一张，生成完一张再生成下一张。"
             "每张 16:9 横版、全中文标注、图内不要出现标题文字与图号。\n\n"
             "生成完成后，请把 {n} 张图的绝对路径按顺序逐行列出（只列路径，不要复制文件）。\n")


def _project_root(draft=None) -> Path:
    if draft:
        return Path(draft).resolve().parent.parent
    sys.path.insert(0, str(HERE))
    from _paths import DATA_ROOT
    return DATA_ROOT


def resolve_draft(arg: str) -> Path:
    """--draft 既可给绝对/相对 cwd 的路径，也可给相对**活动项目**的路径（草稿/05_x.md）。
    skill 里的示例写的就是后者，而此前只按 cwd 解析，照抄示例直接 FileNotFoundError。"""
    p = Path(arg)
    if p.exists():
        return p
    q = _project_root() / arg
    if q.exists():
        return q
    sys.exit(f"❌ 找不到草稿：{arg}（按当前目录与活动项目 {_project_root().name} 都没找到）")


def inventory(root: Path) -> list[dict]:
    """全稿 [IMAGE:] 盘点，按章文件序 + 行序统一编号。"""
    out = []
    for d in sorted((root / "草稿").glob("0[1-9]_*.md")):
        text = d.read_text(encoding="utf-8")
        matched = {m.group(0).strip() for m in IMG_RE.finditer(text)}
        stray = [ln for ln in LOOSE_IMG_RE.findall(text) if ln.strip() not in matched]
        if stray:
            sys.exit(f"❌ {d.name} 有 {len(stray)} 处 [IMAGE: 占位格式不合法（会静默漏图）："
                     + "；".join(x.strip()[:40] for x in stray))
        for m in IMG_RE.finditer(text):
            out.append({"草稿": d.name, "类型": m.group(1) or "未标类型",
                        "提示词": m.group(2).strip(), "图名": (m.group(3) or "").strip(),
                        "标记": m.group(0).strip()})
    # 已回填过的图占着编号：补图时新图接着往后编。基数取**已有最大编号**而不是文件个数
    # ——删过图之后个数 < 最大编号，按个数编会撞上旧文件名、copyfile 把旧图盖掉，
    # 旧草稿的引用就悄悄指向了新图。
    base = 0
    for f in (root / "素材库" / "AI生图").glob("*.*"):
        m = re.match(r"(\d+)_", f.name)
        if m:
            base = max(base, int(m.group(1)))
    for i, it in enumerate(out, base + 1):
        it["文件"] = slug(it["图名"], i)
    return out


def _fingerprint(inv: list[dict]) -> list[str]:
    import hashlib
    return [hashlib.sha256((it["草稿"] + "\n" + it["标记"]).encode("utf-8")).hexdigest()[:16]
            for it in inv]


def taskbook(root: Path, per_batch: int) -> int:
    inv = inventory(root)
    if not inv:
        print("没有待生成的 [IMAGE:] 占位（若草稿里还是 [FIGURE:]，先按 生图范式.md 写提示词）")
        return 0
    outdir = root / "素材库" / "AI生图"
    outdir.mkdir(parents=True, exist_ok=True)
    arch_f = outdir / PROMPT_ARCHIVE
    arch = json.loads(arch_f.read_text(encoding="utf-8")) if arch_f.exists() else {}
    # 主键用文件名（全稿唯一）。用图名当主键的话，两章各有一张「流程图」时后者覆盖前者，
    # 重画时取回的是另一张图的提示词。
    for it in inv:
        arch[it["文件"]] = {"图名": it["图名"], "类型": it["类型"], "提示词": it["提示词"],
                            "草稿": it["草稿"]}
    arch_f.write_text(json.dumps(arch, ensure_ascii=False, indent=1), encoding="utf-8")
    # 任务清单：认领是按顺序一一对应的，任务书出了之后草稿占位若增删或换序，
    # 条数可能照样相等，图却会交叉回填。存下占位序列的指纹，认领时比对。
    (outdir / TASK_MANIFEST).write_text(json.dumps(
        {"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "指纹": _fingerprint(inv),
         "图名": [it["图名"] for it in inv]}, ensure_ascii=False, indent=1), encoding="utf-8")
    long_ = [it for it in inv if len(re.sub(r"\s", "", it["提示词"])) > 250]
    for k in range(0, len(inv), per_batch):
        part = inv[k:k + per_batch]
        print(f"\n===== 任务书 第 {k // per_batch + 1} 批（图 {k + 1}–{k + len(part)}）=====\n")
        print(TASK_HEAD.format(n=len(part)))
        for j, it in enumerate(part, 1):
            print(f"第{j}张：{it['提示词']}\n")
    print(f"共 {len(inv)} 张 → {(len(inv) + per_batch - 1) // per_batch} 批；"
          f"提示词已存档 {arch_f.relative_to(root)}")
    print("逐批顺序执行、严禁并发；每批返回的路径按顺序追加进一个文本文件，全部完成后：")
    print("  python3 lib/scripts/gen_image.py --adopt <路径清单.txt>")
    if long_:
        print(f"⚠️  {len(long_)} 张提示词超 250 字（{'、'.join(x['图名'][:10] for x in long_)}）"
              "——实测超长会压掉 16:9，出竖版就回头砍「第四段」")
    return 0


def _png_intact(b: bytes) -> bool:
    """逐块走一遍：CRC 对、有 IDAT、以 IEND 收尾。只看签名和 IHDR 的话，
    24 字节的残片也会被认成合法横版图，回填进去 Word 里是一张打不开的图。"""
    import zlib
    i, seen_idat = 8, False
    while i + 12 <= len(b):
        n = int.from_bytes(b[i:i + 4], "big")
        tag = b[i + 4:i + 8]
        end = i + 12 + n
        if end > len(b) or zlib.crc32(b[i + 4:i + 8 + n]) & 0xFFFFFFFF != int.from_bytes(b[end - 4:end], "big"):
            return False
        if tag == b"IDAT":
            seen_idat = True
        if tag == b"IEND":
            return seen_idat
        i = end
    return False


def _image_size(p: Path):
    """(格式, 宽, 高)；文件残缺返回 (None, 0, 0)。不依赖 PIL：PNG 逐块验 CRC，JPEG 扫 SOF 段并要求 EOI。"""
    b = p.read_bytes()
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        if not _png_intact(b):
            return None, 0, 0
        return "PNG", int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
    if b[:2] == b"\xff\xd8":
        if b.rstrip(b"\x00")[-2:] != b"\xff\xd9":
            return None, 0, 0
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            mk = b[i + 1]
            if mk in (0xC0, 0xC1, 0xC2):
                return "JPEG", int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
            i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
        return "JPEG", 0, 0
    return None, 0, 0


def adopt(root: Path, listing: Path, dry: bool) -> int:
    import hashlib, shutil
    inv = inventory(root)
    paths = [Path(x.strip()) for x in listing.read_text(encoding="utf-8").splitlines()
             if x.strip() and not x.strip().startswith("#")]
    mf = root / "素材库" / "AI生图" / TASK_MANIFEST
    if not mf.exists():
        sys.exit("❌ 没有任务清单——先跑 --taskbook 出任务书（认领靠它核对占位顺序）")
    if json.loads(mf.read_text(encoding="utf-8")).get("指纹") != _fingerprint(inv):
        sys.exit("❌ 草稿里的 [IMAGE:] 占位自上次 --taskbook 之后变过（增删、换序或改了提示词）——"
                 "路径清单是按旧任务书顺序排的，照着认领会交叉回填。重跑 --taskbook 并按新任务书重出变动的图")
    if len(paths) != len(inv):
        sys.exit(f"❌ 路径 {len(paths)} 条 ≠ 待生成占位 {len(inv)} 张——按顺序一一对应才能认领，"
                 "对不上就是漏了图或多抄了行，不猜")
    errs, seen = [], {}
    outdir = root / "素材库" / "AI生图"
    for f in outdir.glob("*.png"):
        seen[hashlib.md5(f.read_bytes()).hexdigest()] = f.name
    for it, src in zip(inv, paths):
        if not src.is_file():
            errs.append(f"{it['图名']}：文件不存在 {src}")
            continue
        fmt, w, h = _image_size(src)
        if (outdir / it["文件"]).exists():
            errs.append(f"{it['图名']}：目标 {it['文件']} 已存在，拒绝覆盖")
        if fmt is None or w <= 0 or h <= 0:
            errs.append(f"{it['图名']}：不是完整的 PNG/JPEG 位图（禁 SVG 与程序制图；文件残缺也算）")
        elif w <= h:
            errs.append(f"{it['图名']}：{w}×{h} 不是横版——竖版是硬伤，重画")
        md5 = hashlib.md5(src.read_bytes()).hexdigest()
        if md5 in seen:
            errs.append(f"{it['图名']}：与「{seen[md5]}」是同一张图（md5 相同），路径抄重了")
        seen[md5] = it["图名"]
    if errs:
        print("❌ 认领被拒，一张都没动：")
        for e in errs:
            print("  - " + e)
        return 1
    for it, src in zip(inv, paths):
        fmt, w, h = _image_size(src)
        print(f"  {it['文件']}  ← {src.name}  {w}×{h}")
    if dry:
        print("（--dry：只核对，未复制未回填）")
        return 0
    bak = root / "备份" / ("草稿_回填前_" + time.strftime("%Y%m%d_%H%M%S"))
    bak.mkdir(parents=True, exist_ok=True)
    outdir.mkdir(parents=True, exist_ok=True)
    by_draft = {}
    for it, src in zip(inv, paths):
        _copy_opaque(src, outdir / it["文件"])
        by_draft.setdefault(it["草稿"], []).append(it)
    for name, items in by_draft.items():
        d = root / "草稿" / name
        shutil.copyfile(d, bak / name)
        text = d.read_text(encoding="utf-8")
        for it in items:
            text = text.replace(it["标记"], f"[IMAGE_ASSET: 素材库/AI生图/{it['文件']} | "
                                            f"{it['图名'] or Path(it['文件']).stem}]", 1)
        d.write_text(text, encoding="utf-8")
        # 启用算例数据层的项目：成稿由 草稿/源/ 解析而来。只改成稿的话，下次
        # resolve_data_refs --write 会用源稿里的旧 [IMAGE:] 把回填抹掉（或被覆盖保护拦住）。
        # 源稿里同一标记同步替换，并把解析日志里的成稿指纹更新为回填后的内容。
        _sync_source_draft(root, name, items, bak, text)
    print(f"✅ 认领 {len(inv)} 张并回填（草稿备份在 {bak.relative_to(root)}）。下一步：")
    print("  python3 lib/scripts/check_figure_review.py --run    # 独立上下文复核，不许自己验自己")
    return 0


def _copy_opaque(src: Path, dst: Path) -> None:
    """复制进素材库；带透明通道的图压到白底。生成器偶发输出透明背景 PNG：Word 里衬白纸看着正常，
    但复核器、预览器、深色主题下整张发黑、文字不可辨（实测被独立复核判"主体不可见"打回）。"""
    import shutil
    try:
        from PIL import Image
    except ImportError:
        shutil.copyfile(src, dst)
        return
    im = Image.open(src)
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        bg.save(dst, "PNG")
        print(f"  · {dst.name}：透明背景已压到白底")
    else:
        shutil.copyfile(src, dst)


def _sync_source_draft(root: Path, name: str, items: list[dict], bak: Path, draft_text: str) -> None:
    import hashlib, shutil
    src = root / "草稿" / "源" / name
    if not src.exists():
        return
    (bak / "源").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, bak / "源" / name)
    stext = src.read_text(encoding="utf-8")
    missed = []
    for it in items:
        new = f"[IMAGE_ASSET: 素材库/AI生图/{it['文件']} | {it['图名'] or Path(it['文件']).stem}]"
        if it["标记"] in stext:
            stext = stext.replace(it["标记"], new, 1)
            continue
        # 源稿提示词里写的是 {{键}}，成稿里是解析后的数字，整条标记对不上——按图名认领
        hits = list(re.finditer(r"\[IMAGE\s*[:：][^\]\n]*\|\s*" + re.escape(it["图名"] or "") + r"\s*\]", stext)) if it["图名"] else []
        if len(hits) == 1:
            stext = stext[:hits[0].start()] + new + stext[hits[0].end():]
        else:
            missed.append(it["图名"])
    src.write_text(stext, encoding="utf-8")
    if missed:
        print(f"⚠️  草稿/源/{name} 里找不到 {len(missed)} 处占位（{'、'.join(missed)}）——"
              "源稿与成稿已失步，回填只进了成稿；把这几处搬回源稿后再跑 resolve_data_refs.py --write")
        return
    log_f = root / "config" / "数据引用日志.json"
    if log_f.exists():
        log = json.loads(log_f.read_text(encoding="utf-8"))
        ent = (log.get("文件") or {}).get(name)
        if isinstance(ent, dict) and "成稿指纹" in ent:
            ent["成稿指纹"] = hashlib.sha256(draft_text.encode("utf-8")).hexdigest()
            log_f.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  · 源稿 草稿/源/{name} 同步回填 {len(items)} 处")


def show_prompt(root: Path, key: str) -> int:
    f = root / "素材库" / "AI生图" / PROMPT_ARCHIVE
    arch = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    hits = {k: v for k, v in arch.items() if key in k or key in v.get("图名", "")}
    if not hits:
        print(f"存档里没有含「{key}」的图（存档只收录走过 --taskbook 的图）")
        return 1
    for k, v in hits.items():
        print(f"【{v.get('图名', '')}】→ {k}（{v.get('草稿', '')}）\n{v['提示词']}\n")
    print("重画：改好提示词单张出图后，直接覆盖同名 png（sha 变了，复核记录自动失效须重核）")
    return 0


def main():
    ap = argparse.ArgumentParser(description="AI 生图（minirouter / gpt-image-2）")
    ap.add_argument("--prompt"); ap.add_argument("--out")
    ap.add_argument("--ref", help="参考图路径（走 images/edits）")
    ap.add_argument("--draft", help="批量：草稿 md 路径")
    ap.add_argument("--go", action="store_true", help="批量模式真正调 API（默认 dry-run）")
    ap.add_argument("--apply", action="store_true", help="生成后把 [IMAGE:] 改写为 [IMAGE_ASSET:]")
    # 词表与 IMG_RE 的类型词表一致。此前这里留着投标侧的「实况图/流程图/架构图」，
    # 在专利侧一个都筛不中——传了 --only 就是 0 张。
    ap.add_argument("--only", choices=["附图", "界面", "实景"])
    ap.add_argument("--taskbook", action="store_true",
                    help="Codex 通道：盘点全稿 [IMAGE:]，出分批任务书并存档提示词（不花钱）")
    ap.add_argument("--batch", type=int, default=4, help="--taskbook 每批张数（默认 4）")
    ap.add_argument("--adopt", metavar="路径清单", help="Codex 通道：认领返回路径→核验→复制→回填")
    ap.add_argument("--dry", action="store_true", help="配合 --adopt：只核验不落盘")
    ap.add_argument("--show-prompt", metavar="图名片段", help="从存档取回某张图的提示词（重画用）")
    ap.add_argument("--size", default=DEFAULT_SIZE)
    ap.add_argument("--quality", default=DEFAULT_QUALITY, choices=["low","medium","high","auto"], help="⚠ 网关60s超时，非low大概率被掐")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--raw", action="store_true", help="单张模式不加风格/通用后缀，提示词原样发送")
    a = ap.parse_args()
    if a.taskbook:
        raise SystemExit(taskbook(_project_root(), max(1, a.batch)))
    if a.adopt:
        raise SystemExit(adopt(_project_root(), Path(a.adopt), a.dry))
    if a.show_prompt:
        raise SystemExit(show_prompt(_project_root(), a.show_prompt))
    if a.prompt:
        out = Path(a.out or "gen_image_out.png")
        p = a.prompt if a.raw else f"{a.prompt.strip()}。{COMMON}"
        generate(p, out, ref=a.ref, size=a.size, quality=a.quality)
        print(f"✅ {out} ({out.stat().st_size//1024} KB)")
    elif a.draft:
        batch(resolve_draft(a.draft), a.go, a.apply, a.only, a.size, a.quality, a.force)
    else:
        ap.print_help()

if __name__ == "__main__":
    main()
