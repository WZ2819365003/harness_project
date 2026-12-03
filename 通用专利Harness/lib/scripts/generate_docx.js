#!/usr/bin/env node
/**
 * 交底书渲染器：草稿 Markdown → 单文件 Word。
 *
 * 与投标 Harness 的 generate_docx.js 同源，但做了三处专利化改造：
 *   1. **图号表号全文连续**（图1..图N / 表1..表N），不是「章-序」——实例就是这么编的
 *   2. 章节树固定为 7 章：`## N.章名` / `### N.M` / `#### （n）`
 *   3. 单文件输出，不装配进任何外部框架文档
 *   4. 标题带 Word 大纲级别（文档标题 0、章 1、节 2、小点 3），支持导航窗格与自动目录
 *
 * 原样保留的：表头优先列宽分配算法 allocColWidths（k=120 标定，纯列宽、不改字号不改内容）、
 * 真实图片按宽高比直插与缺失降级、裸 [TABLE] 容错归一化。
 *
 * 标记约定：
 *   [TABLE: 表名]                    紧跟 markdown 表格行，表注渲染在表格上方
 *   [FIGURE: 图名]                   占位框（尚未生图）
 *   [IMAGE: 类型。提示词 | 图名]      占位框，框内显示提示词
 *   [IMAGE_ASSET: 素材库/x.png | 图名] 真实图片直插
 *   行末 [P1] / [P1-2] / [D1]        支柱锚，渲染时剥除
 *
 * 用法：node lib/scripts/generate_docx.js [草稿文件...]
 *      不给参数则渲染 草稿/ 下所有 NN_*.md（按文件名排序）
 */
"use strict";

const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, ImageRun,
  Table, TableRow, TableCell, WidthType, AlignmentType,
  BorderStyle, ShadingType, VerticalAlign, HeadingLevel,
} = require("docx");

const { parseFormula } = require("./formula");

const ROOT = path.resolve(__dirname, "..", "..");

function dataRoot() {
  // 环境变量优先，语义与 lib/scripts/_paths.py 一致：`.current_project` 是全框架
  // 共享的单一可变指针，别的会话切项目会当场改掉它。长流程用 PATENT_PROJECT 钉死。
  const env = (process.env.PATENT_PROJECT || "").trim();
  if (env) {
    const p = path.isAbsolute(env) ? env : path.resolve(ROOT, env);
    if (!fs.existsSync(p)) {
      console.error(`❌ 环境变量 PATENT_PROJECT 指向的项目不存在: ${env}`);
      process.exit(1);
    }
    return p;
  }
  const cp = path.join(ROOT, ".current_project");
  if (fs.existsSync(cp)) {
    const rel = fs.readFileSync(cp, "utf-8").trim();
    if (rel) {
      const p = path.resolve(ROOT, rel);
      if (fs.existsSync(p)) return p;
    }
  }
  return ROOT;
}

const DATA_ROOT = dataRoot();
const PRESET = JSON.parse(
  fs.readFileSync(path.join(ROOT, "assets", "presets", "交底书.json"), "utf-8")
);

// ─── 样式常量（全部取自 presets/交底书.json，即实例 docx 的实测样式）─────────
const CM_TO_DXA = 567;                                   // 1cm = 567 twips
const CONTENT_WIDTH = Math.round(PRESET.页面.版心宽cm * CM_TO_DXA);   // ≈8306

const PT = (pt) => Math.round(pt * 2);                   // docx size 用半磅
const PT_DXA = (pt) => Math.round(pt * 20);              // 1pt = 20 twips

const F = (spec) => ({
  ascii: spec.西文字体, hAnsi: spec.西文字体,
  eastAsia: spec.中文字体, cs: spec.西文字体,
});
const S_BODY = PRESET.正文, S_CH = PRESET.章标题, S_SEC = PRESET.节标题;
const S_SUB = PRESET.小点标题, S_FIG = PRESET.图注, S_TBL = PRESET.表注;
const S_TABLE = PRESET.表格, S_TITLE = PRESET.文档标题;

const CELL_MARGIN = { top: 40, bottom: 40, left: 108, right: 108 };
const TABLE_HEADER_FILL = "D8D8D8";

// ─── 标记正则 ────────────────────────────────────────────────────────────────
// 连锚两侧的空白一起吃掉：中文正文里 "辨识。 [D1] 现有系统" 若只剥标记
// 会留下一个多余空格（"辨识。 现有系统"），在 Word 里很显眼
const ANCHOR_RE = /\s*\[(?:P\d+(?:-\d+)?|D\d+)\]\s*/g;
const CHAPTER_RE = /^##\s+(\d)\s*[.．、]\s*(.*)$/;
const SECTION_RE = /^###\s+(\d)\.(\d+)\s*(.*)$/;
const SUBPOINT_RE = /^####\s*[（(](\d+)[)）]\s*(.*)$/;
// 与公式同理贪婪到行尾：表名/图名/提示词里可能含方括号
const TABLE_MARK_RE = /^\[TABLE\s*[:：]?\s*(.*)\]\s*$/;
const FIGURE_MARK_RE = /^\[(FIGURE|IMAGE|IMAGE_ASSET)\s*[:：]\s*(.*)\]\s*$/;
// 贪婪匹配到行尾最后一个 ]：公式体里常含方括号（\sum[...]、\mathbb{1}[...]），
// 用 [^\]]* 会在第一个 ] 处截断，导致公式漏渲染且标记字样漏进 Word
const FORMULA_MARK_RE = /^\[FORMULA\s*[:：]\s*(.+)\]\s*$/;
const STRAY_CLOSE_RE = /^\[\/(TABLE|IMAGE|FIGURE|IMAGE_ASSET|FORMULA)\]\s*$/;

const stripAnchors = (s) => String(s).replace(ANCHOR_RE, "").replace(/[ \t]{2,}/g, " ").trim();

// ─── 表头优先列宽分配（原样保留，k=120 标定；纯列宽，不改字号不改内容）──────
const dispLen = (s) => {
  let n = 0;
  for (const ch of String(s)) n += /[一-龥＀-￯，。；：、！？（）《》—…·]/.test(ch) ? 2 : 1;
  return n;
};
/** 量的是"渲染后"的宽度，不是 markdown 源码宽度。
 *  行内公式 `$T_{d,i}$` 源码 10 字符、渲染出来只有 4 个字位；
 *  用源码长度估列宽会把宽度算虚，正文列抢走表头列的空间，
 *  表头一行率随之掉下去（实测给正文套上行内公式后从 77% 掉到 69%）。 */
function renderedText(s) {
  return String(s)
    .replace(/\$([^$]+)\$/g, (_, src) => parseFormula(src).text)
    .replace(/\*\*(.+?)\*\*/g, "$1");
}

const DXA_PER_UNIT = 12 * 20 / 2;   // = 120
const headerNeedDxa = (hDisp, marg) => hDisp * DXA_PER_UNIT + marg;

function allocColWidths(hDisp, bDisp, W, marg) {
  const n = hDisp.length;
  const effMin = Math.min(760, Math.floor(W / n));
  const need = hDisp.map((h) => Math.max(headerNeedDxa(h, marg), effMin));
  const want = bDisp.map((b) => Math.max(b * DXA_PER_UNIT + marg, effMin));
  let w;
  if (need.reduce((a, b) => a + b, 0) <= W) {
    const surplus = W - need.reduce((a, b) => a + b, 0);
    const extra = need.map((nd, i) => Math.max(0, want[i] - nd));
    const tot = extra.reduce((a, b) => a + b, 0);
    w = need.map((nd, i) => nd + (tot > 0 ? (surplus * extra[i]) / tot : surplus / n));
  } else {
    const CAP = 0.4 * W;
    const capNeed = need.map((nd) => Math.min(nd, CAP));
    w = Array(n).fill(effMin);
    let rem = W - effMin * n;
    const order = [...Array(n).keys()].sort(
      (a, b) => capNeed[a] - effMin - (capNeed[b] - effMin)
    );
    for (const i of order) {
      const c = Math.max(0, capNeed[i] - effMin);
      if (rem >= c) { w[i] += c; rem -= c; }
    }
    const extra = w.map((wi, i) => Math.max(0, want[i] - wi));
    const tot = extra.reduce((a, b) => a + b, 0);
    for (let i = 0; i < n; i++) {
      w[i] += tot > 0 ? (Math.max(0, rem) * extra[i]) / tot : Math.max(0, rem) / n;
    }
  }
  w = w.map((x) => Math.round(x));
  const drift = W - w.reduce((a, b) => a + b, 0);
  w[w.indexOf(Math.max(...w))] += drift;
  return w;
}

// ─── 图片尺寸探测（PNG/JPEG 头，无需依赖）────────────────────────────────────
function getImageSize(buf) {
  if (buf.length >= 24 && buf.toString("ascii", 1, 4) === "PNG") {
    return { w: buf.readUInt32BE(16), h: buf.readUInt32BE(20) };
  }
  if (buf.length >= 4 && buf[0] === 0xff && buf[1] === 0xd8) {
    let off = 2;
    while (off + 9 < buf.length) {
      if (buf[off] !== 0xff) { off++; continue; }
      const marker = buf[off + 1];
      if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
        return { h: buf.readUInt16BE(off + 5), w: buf.readUInt16BE(off + 7) };
      }
      off += 2 + buf.readUInt16BE(off + 2);
    }
  }
  return null;
}

// ─── 段落构件 ────────────────────────────────────────────────────────────────
function para(text, spec, { align, indent, spacingBefore = 0, spacingAfter = 0,
                            outlineLevel } = {}) {
  return new Paragraph({
    // 大纲级别：给 Word 的导航窗格与自动目录用。
    // 这里用 outlineLevel 而非 heading——heading 会套上 Word 内置的 Heading 样式，
    // 把按范例标定的字体字号颜色一并改掉；outlineLevel 只标结构、不动外观。
    ...(outlineLevel !== undefined ? { outlineLevel } : {}),
    alignment:
      align === "center" ? AlignmentType.CENTER :
      align === "right" ? AlignmentType.RIGHT :
      align === "both" ? AlignmentType.BOTH : AlignmentType.LEFT,
    spacing: {
      before: spacingBefore, after: spacingAfter,
      ...(spec.行距 ? { line: Math.round(spec.行距 * 240), lineRule: "auto" } : {}),
    },
    indent: { firstLine: PT_DXA(indent != null ? indent : (spec.首行缩进pt || 0)) },
    children: inlineRuns(String(text), spec),
  });
}

/**
 * 行内强调 → 多个 TextRun。
 *
 * 契约要求第 5 章每个小点写「**解决的问题**：」这样的要素前缀，
 * 此前整段只生成一个 TextRun，`**` 会原样漏进 Word 正文（实测被用户抓到）。
 * 只认最常用的 `**粗体**`：交底书正文用不到斜体，多认反而容易把公式里的
 * `*` 误吃掉。未配对的 `**` 原样保留，不做猜测性修补。
 */
/** 行内公式：`$…$` → 段落内的 OMML 对象。与行间公式共用同一个解析器，
 *  同一个符号在正文与公式里长得一样，这是代理师"对得上号"的前提。 */
function inlineMath(src) {
  return parseFormula(src).math;
}

function inlineRuns(text, spec) {
  const mk = (t, bold) => new TextRun({
    text: t, font: F(spec), size: PT(spec.字号pt), bold: !!spec.加粗 || bold,
  });
  // 先切行内公式 `$…$`，再在文本片段里切 `**粗体**`。
  // 行内公式是必须的：正文与表格里的变量此前是纯文本（`P0` `SOCmin` `Td,i`），
  // 下标全是平的，与行间公式里的同一符号长得不一样，代理师对不上号。
  const out = [];
  const seg = /\$([^$]+)\$/g;
  let last = 0, m;
  const pushText = (s) => {
    if (!s) return;
    const re = /\*\*(.+?)\*\*/g;
    let l = 0, b;
    while ((b = re.exec(s)) !== null) {
      if (b.index > l) out.push(mk(s.slice(l, b.index), false));
      out.push(mk(b[1], true));
      l = b.index + b[0].length;
    }
    if (l < s.length) out.push(mk(s.slice(l), false));
  };
  while ((m = seg.exec(text)) !== null) {
    pushText(text.slice(last, m.index));
    out.push(inlineMath(m[1]));
    last = m.index + m[0].length;
  }
  pushText(text.slice(last));
  return out.length ? out : [mk(text, false)];
}

const bodyPara = (t) => para(t, S_BODY, { align: S_BODY.对齐 || "left", spacingAfter: 40 });
const docTitle = (t) => para(t, S_TITLE, { align: "center", indent: 0, spacingAfter: 240, outlineLevel: 0 });
const chapterTitle = (t) => para(t, S_CH, { indent: 0, spacingBefore: 240, spacingAfter: 120, outlineLevel: 1 });
const sectionTitle = (t) => para(t, S_SEC, { indent: 0, spacingBefore: 160, spacingAfter: 100, outlineLevel: 2 });
const subpointTitle = (t) => para(t, S_SUB, { spacingBefore: 120, spacingAfter: 80, outlineLevel: 3 });
const figCaption = (t) => para(t, S_FIG, { align: "center", indent: 0, spacingBefore: 60, spacingAfter: 160 });
const tblCaption = (t) => para(t, S_TBL, { align: "center", indent: 0, spacingBefore: 160, spacingAfter: 60 });

/** 行间公式：居中独立成段，是真正的 Word 公式对象（OMML），不是文本 */
function formulaPara(src) {
  const { math } = parseFormula(src);
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 120, after: 120 },
    indent: { firstLine: 0 },
    children: [math],
  });
}

/** 未生图的占位框：灰底提示词块，渲染出来一眼能看出"这里还缺图" */
function imagePlaceholder(desc) {
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 120, after: 0 },
    shading: { fill: "F2F2F2", type: ShadingType.CLEAR },
    border: {
      top: { style: BorderStyle.DASHED, size: 4, color: "AAAAAA" },
      bottom: { style: BorderStyle.DASHED, size: 4, color: "AAAAAA" },
      left: { style: BorderStyle.DASHED, size: 4, color: "AAAAAA" },
      right: { style: BorderStyle.DASHED, size: 4, color: "AAAAAA" },
    },
    indent: { firstLine: 0 },
    children: [new TextRun({
      text: `【待生图】${desc}`, font: F(S_BODY), size: PT(10.5), color: "808080", italics: true,
    })],
  });
}

/** 真实图片直插：按真实宽高比缩放到版心宽内；素材缺失优雅降级为占位框 */
function imageEmbed(absPath, rawDesc) {
  if (/\.svg$/i.test(absPath)) {
    throw new Error(`禁止 SVG 附图资产，请用 Image 2 直接生成 PNG/JPEG: ${absPath}`);
  }
  let buf;
  try {
    buf = fs.readFileSync(absPath);
  } catch (e) {
    console.warn(`⚠️  素材缺失，降级为占位框: ${absPath}`);
    return [imagePlaceholder(`素材缺失：${path.basename(absPath)}`)];
  }
  const size = getImageSize(buf);
  const maxW = Math.max(120, Math.floor(CONTENT_WIDTH / 15) - 8);
  let w = maxW, h = Math.round((maxW * 9) / 16);
  if (size && size.w && size.h) {
    w = Math.min(maxW, size.w);
    h = Math.round((w * size.h) / size.w);
  }
  return [new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 120, after: 0 },
    indent: { firstLine: 0 },
    children: [new ImageRun({ data: buf, transformation: { width: w, height: h } })],
  })];
}

// ─── 表格 ────────────────────────────────────────────────────────────────────
function headerCell(text, width) {
  return new TableCell({
    width: { size: width, type: WidthType.DXA },
    shading: { fill: TABLE_HEADER_FILL, type: ShadingType.CLEAR },
    verticalAlign: VerticalAlign.CENTER,
    margins: CELL_MARGIN,
    children: [new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { line: 240, lineRule: "auto", before: 60, after: 0 },
      indent: { firstLine: 0 },
      children: inlineRuns(text, { ...S_BODY, 字号pt: S_TABLE.字号pt, 加粗: !!S_TABLE.表头加粗 }),
    })],
  });
}

function bodyCell(text, width, align = AlignmentType.CENTER) {
  return new TableCell({
    width: { size: width, type: WidthType.DXA },
    verticalAlign: VerticalAlign.CENTER,
    margins: CELL_MARGIN,
    children: [new Paragraph({
      alignment: align,
      spacing: { line: 240, lineRule: "auto", before: 60, after: 0 },
      indent: { firstLine: 0 },
      children: inlineRuns(text, { ...S_BODY, 字号pt: S_TABLE.字号pt }),
    })],
  });
}

const TABLE_BORDERS = {
  top: { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  bottom: { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  left: { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  right: { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  insideHorizontal: { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  insideVertical: { style: BorderStyle.SINGLE, size: 4, color: "auto" },
};

function buildTable(rows) {
  const colCount = Math.max(...rows.map((r) => r.length));
  const norm = rows.map((r) => {
    const c = r.slice();
    while (c.length < colCount) c.push("");
    return c;
  });
  const headerDisp = norm[0].map((c) => dispLen(renderedText(c || "")));
  const bodyDisp = Array(colCount).fill(0);
  for (let ri = 1; ri < norm.length; ri++) {
    for (let ci = 0; ci < colCount; ci++) {
      bodyDisp[ci] = Math.max(bodyDisp[ci], dispLen(renderedText(norm[ri][ci] || "")));
    }
  }
  const marg = CELL_MARGIN.left + CELL_MARGIN.right;
  const widths = allocColWidths(headerDisp, bodyDisp, CONTENT_WIDTH, marg);

  const trs = [new TableRow({
    tableHeader: true,
    children: norm[0].map((c, i) => headerCell(c, widths[i])),
  })];
  for (let ri = 1; ri < norm.length; ri++) {
    trs.push(new TableRow({
      children: norm[ri].map((c, i) =>
        bodyCell(c, widths[i], dispLen(renderedText(c)) > 24 ? AlignmentType.LEFT : AlignmentType.CENTER)
      ),
    }));
  }
  return new Table({
    rows: trs,
    width: { size: CONTENT_WIDTH, type: WidthType.DXA },
    columnWidths: widths,
    borders: TABLE_BORDERS,
  });
}

const isTableRow = (l) => /^\s*\|.*\|\s*$/.test(l);
// 支持 \| 转义：正则、枚举、位运算等技术字段里 `A|B` 很常见，
// 直接 split("|") 会把一格劈成两格并让整行错位
const splitRow = (l) => {
  const s = l.trim().replace(/^\|/, "").replace(/\|\s*$/, "");
  const cells = [];
  let cur = "";
  for (let i = 0; i < s.length; i++) {
    if (s[i] === "\\" && s[i + 1] === "|") { cur += "|"; i++; continue; }
    if (s[i] === "|") { cells.push(cur); cur = ""; continue; }
    cur += s[i];
  }
  cells.push(cur);
  return cells.map((c) => c.trim());
};
const isSepRow = (l) => /^\s*\|[\s:|-]+\|\s*$/.test(l);

// ─── 主解析 ──────────────────────────────────────────────────────────────────
function renderMarkdown(lines, ctx) {
  const els = [];
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trimEnd();
    // 剥掉列表符号再识别标记：写成 `- [TABLE: 名]` 时不剥就会当普通段落，
    // 把 "[TABLE: 名]" 原样漏进 Word（大纲体例里标记就是挂在列表项上的）
    const s = line.trim().replace(/^[-*]\s+(?=\[(TABLE|FIGURE|IMAGE|IMAGE_ASSET|FORMULA)\b)/, "");

    if (!s) { i++; continue; }
    if (/^---+$/.test(s)) { i++; continue; }
    if (/^>\s?/.test(s)) { i++; continue; }              // 过程批注不进正文
    if (STRAY_CLOSE_RE.test(s)) { i++; continue; }        // 游离闭合标签静默吞掉

    let m;
    if ((m = s.match(CHAPTER_RE))) {
      els.push(chapterTitle(`${m[1]}.${stripAnchors(m[2])}`));
      i++; continue;
    }
    if ((m = s.match(SECTION_RE))) {
      els.push(sectionTitle(`${m[1]}.${m[2]} ${stripAnchors(m[3])}`));
      i++; continue;
    }
    if ((m = s.match(SUBPOINT_RE))) {
      els.push(subpointTitle(`（${m[1]}）${stripAnchors(m[2])}`));
      i++; continue;
    }
    if (/^#{1,6}\s/.test(s)) {                            // 文档大标题等
      const t = stripAnchors(s.replace(/^#{1,6}\s+/, ""));
      if (t) els.push(docTitle(t));
      i++; continue;
    }

    // 行间公式
    if ((m = s.match(FORMULA_MARK_RE))) {
      const src = (m[1] || "").trim();
      if (src) { els.push(formulaPara(src)); ctx.formula += 1; }
      i++; continue;
    }

    // 表格标记：表注在上方，紧跟表格行
    if ((m = s.match(TABLE_MARK_RE))) {
      const name = stripAnchors(m[1] || "").trim();
      let j = i + 1;
      while (j < lines.length && !lines[j].trim()) j++;
      const rows = [];
      while (j < lines.length && isTableRow(lines[j])) {
        if (!isSepRow(lines[j])) rows.push(splitRow(lines[j]));
        j++;
      }
      if (rows.length) {
        ctx.tbl += 1;
        els.push(tblCaption(`表${ctx.tbl} ${name || "（未命名表）"}`));
        els.push(buildTable(rows));
        els.push(new Paragraph({ text: "", spacing: { after: 120 } }));
        i = j; continue;
      }
      // 裸标记但后面没有表格行：容错——静默丢弃，绝不把 "[TABLE]" 原样写进 Word
      console.warn(`⚠️  第 ${i + 1} 行有表格标记但其后无表格行，已跳过: ${s}`);
      i++; continue;
    }

    // 图片标记
    if ((m = s.match(FIGURE_MARK_RE))) {
      const kind = m[1];
      const payload = m[2] || "";
      const bar = payload.lastIndexOf("|");
      const before = (bar >= 0 ? payload.slice(0, bar) : payload).trim();
      const capName = stripAnchors(bar >= 0 ? payload.slice(bar + 1) : payload).trim();
      ctx.fig += 1;
      if (kind === "IMAGE_ASSET") {
        const rel = before.replace(/^素材库[\/\\]/, "素材库/");
        const abs = path.isAbsolute(rel) ? rel : path.join(DATA_ROOT, rel);
        els.push(...imageEmbed(abs, capName));
      } else {
        els.push(imagePlaceholder(before || capName));
      }
      els.push(figCaption(`图${ctx.fig} ${capName || before || "（未命名图）"}`));
      i++; continue;
    }

    // 裸表格（没有 [TABLE:] 标记）：仍然渲染，但提醒源头补标记
    if (isTableRow(s)) {
      const rows = [];
      let j = i;
      while (j < lines.length && isTableRow(lines[j])) {
        if (!isSepRow(lines[j])) rows.push(splitRow(lines[j]));
        j++;
      }
      if (rows.length) {
        console.warn(`⚠️  第 ${i + 1} 行是无表注的裸表格，建议加 [TABLE: 表名]`);
        els.push(buildTable(rows));
        els.push(new Paragraph({ text: "", spacing: { after: 120 } }));
      }
      i = j; continue;
    }

    // 列表项与普通段落
    if (/^[-*]\s+/.test(s)) {
      els.push(bodyPara(stripAnchors(s.replace(/^[-*]\s+/, ""))));
      i++; continue;
    }
    els.push(bodyPara(stripAnchors(s)));
    i++;
  }
  return els;
}

// ─── 入口 ────────────────────────────────────────────────────────────────────
function collectDrafts(argv) {
  if (argv.length) return argv.map((p) => path.resolve(p));
  const dir = path.join(DATA_ROOT, "草稿");
  if (!fs.existsSync(dir)) return [];
  // 🔥 排除 00_大纲.md：大纲是计划不是章节，混进来会把图表标记重复计入成品
  return fs.readdirSync(dir)
    .filter((f) => /^\d{2}_.*\.md$/.test(f) && !/^00_/.test(f))
    .sort()
    .map((f) => path.join(dir, f));
}

async function main() {
  const argv = process.argv.slice(2);
  const outFlagIdx = argv.indexOf("--out");
  let outPath = null;
  if (outFlagIdx >= 0) {
    outPath = path.resolve(argv[outFlagIdx + 1]);
    argv.splice(outFlagIdx, 2);
  }

  const drafts = collectDrafts(argv);
  if (!drafts.length) {
    console.error("❌ 没有找到草稿（草稿/NN_*.md）");
    process.exit(1);
  }

  let title = "专利技术交底书";
  const cfgPath = path.join(DATA_ROOT, "config", "项目配置.json");
  if (fs.existsSync(cfgPath)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, "utf-8"));
      if (cfg.发明名称) title = cfg.发明名称;
    } catch (e) { /* 配置坏了也要能出件 */ }
  }

  const ctx = { fig: 0, tbl: 0, formula: 0 };   // 🔥 全文连续编号，跨文件累加
  const children = [docTitle(title)];
  for (const d of drafts) {
    const lines = fs.readFileSync(d, "utf-8").split(/\r?\n/);
    children.push(...renderMarkdown(lines, ctx));
  }

  const doc = new Document({
    styles: {
      default: {
        document: {
          run: { font: F(S_BODY), size: PT(S_BODY.字号pt) },
        },
      },
    },
    sections: [{
      properties: {
        page: {
          margin: {
            top: Math.round(PRESET.页面.页边距cm.上 * CM_TO_DXA),
            bottom: Math.round(PRESET.页面.页边距cm.下 * CM_TO_DXA),
            left: Math.round(PRESET.页面.页边距cm.左 * CM_TO_DXA),
            right: Math.round(PRESET.页面.页边距cm.右 * CM_TO_DXA),
          },
        },
      },
      children,
    }],
  });

  const outDir = path.join(DATA_ROOT, "输出");
  fs.mkdirSync(outDir, { recursive: true });
  const out = outPath || path.join(outDir, `${title}_交底书.docx`);
  const buf = await Packer.toBuffer(doc);
  fs.writeFileSync(out, buf);
  console.log(`✅ 已生成: ${out}`);
  console.log(`   ${drafts.length} 个草稿文件 → 图 ${ctx.fig} 张、表 ${ctx.tbl} 张、行间公式 ${ctx.formula} 个（图表全文连续编号）`);
}

main().catch((e) => { console.error(e); process.exit(1); });
