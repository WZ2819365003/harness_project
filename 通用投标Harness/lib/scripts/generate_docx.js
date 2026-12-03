/**
 * 通用标书 docx 生成器（配置驱动）
 * 用法: node scripts/generate_docx.js <文件编号>
 *   例: node scripts/generate_docx.js 28
 *
 * 通用引擎：读取 config/运行时配置.json（或 项目配置.json + presets/{电网}.json 合并）。
 * 格式参数来自 presets/南网.json | presets/国网.json，可由 parse_template 从标书模板覆盖。
 *
 * 全书自动编号（无需在 md 里手写编号，作者只管层级 ##/###/####）：
 *   章标题格式由配置决定：南网例（三）服务方案；国网例第 二 章 技术部分
 *   ## / #  → 章号.n                                   例：3.1 项目理解
 *   ###     → 章号.n.m                                 例：3.1.1 项目背景
 *   ####    → 章号.n.m.k                             例：3.1.1.1 子模块
 *   #####   → 章号.n.m.k.j                           例：3.1.1.1.1 子功能
 *   [IMAGE: 描述 | 图名]  → 图注自动编号 图章号-序       例：图3-1 图名（图编号在图下方）
 *   [TABLE: 表名]         → 表注自动编号 表章号-序       例：表3-1 表名（表编号在表上方）
 *   作者若在标题/图名/表名里写了旧编号（一、/1.1/图1-1 等）会被自动剥除后重新编号。
 *
 * 格式实测基准（同类型标书成品）：正文宋体小四/行距360(1.5倍)/首行缩进2字；
 *   表头灰底D8D8D8、单元格垂直居中、段前6磅、左右内边距、列宽按内容、长句列左对齐；
 *   图编号在图下方、表编号在表上方。
 */

const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");
const JSZip = require("jszip");        // docx 自带依赖；生成后用它写入 docx 不暴露的 docGrid
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
  Header, Footer, AlignmentType, HeadingLevel,
  BorderStyle, WidthType, ShadingType, PageNumber, VerticalAlign, ImageRun,
  TableLayoutType,
} = require("docx");

// 公式：LaTeX 子集 → docx OMML 真公式对象（移植自专利 harness，docx 同为 8.5.0）。
// 行间 `[FORMULA: …]` 居中成段（.math OMML）；行内 `$…$` 融入正文（parseInline）。
const { parseFormula } = require("./formula");

// ─── 配置加载（预设 + 格式配置 + 项目配置）────────────────────────────────────

const ROOT = path.resolve(__dirname, "..", "..");      // harness 根（lib/scripts → repo 根；框架层，所有项目共享 presets）
// 活动项目根：读 .current_project；不存在/失效则回退 ROOT（兼容旧单项目布局）
function dataRoot() {
  const cp = path.join(ROOT, ".current_project");
  if (fs.existsSync(cp)) {
    const p = path.resolve(ROOT, fs.readFileSync(cp, "utf-8").trim());
    if (fs.existsSync(p)) return p;
  }
  return ROOT;
}
// Parse the CLI before loading any configuration: path mode may belong to a
// project other than .current_project.
const _argv = process.argv.slice(2);
const _outIdx = _argv.indexOf("--out");
let _cliOut = null;
if (_outIdx >= 0) { _cliOut = path.resolve(_argv[_outIdx + 1] || ""); _argv.splice(_outIdx, 2); }
const _projectIdx = _argv.indexOf("--project-root");
let _explicitProjectRoot = null;
if (_projectIdx >= 0) { _explicitProjectRoot = path.resolve(_argv[_projectIdx + 1] || ""); _argv.splice(_projectIdx, 2); }
const _arg0 = _argv[0];
const PATH_MODE = !!_arg0 && (/\.md$/i.test(_arg0) || !!_cliOut);
function nearestProjectRoot(mdPath) {
  let p = path.dirname(path.resolve(mdPath));
  while (true) {
    if (fs.existsSync(path.join(p, "config"))) return p;
    const parent = path.dirname(p);
    if (parent === p) return path.dirname(path.resolve(mdPath));
    p = parent;
  }
}
const DATA_ROOT = _explicitProjectRoot || (PATH_MODE ? nearestProjectRoot(_arg0) : dataRoot());

function ensureFormatConfig() {
  const helper = path.join(__dirname, "check_template_format.py");
  try {
    const out = execFileSync("python3", [helper, "--project-root", DATA_ROOT, "--ensure", "--json"], { encoding: "utf8" });
    return JSON.parse(out.trim());
  } catch (err) {
    console.error(`❌ 模板格式准备失败: ${err.message}`);
    process.exit(1);
  }
}

const CFG = ensureFormatConfig();
const FMT = CFG.格式 || {};

// docx-js 不认 { name, eastAsia }，必须用显式四字段键
const FONT_BODY = FMT.正文字体 || { ascii: "Times New Roman", hAnsi: "Times New Roman", eastAsia: "宋体", cs: "Times New Roman" };
const FONT_HEADING = FMT.标题字体 || { ascii: "宋体", hAnsi: "宋体", eastAsia: "宋体", cs: "宋体" };
const BODY_SIZE = FMT.正文字号 || 24;
const CONTENT_WIDTH = FMT.页面尺寸?.w && FMT.页边距
  ? FMT.页面尺寸.w - (FMT.页边距.left || 0) - (FMT.页边距.right || 0) - (FMT.页边距.gutter || 0)
  : (FMT.内容区宽度 || 8306);
const LINE_BODY = FMT.正文行距 || 360;
const LINE_BODY_RULE = FMT.正文行距规则 || "auto";
// 正文首行缩进：字符值优先（Word 以 firstLineChars 为准），越出 1~4 字视为误测（封面/落款缩进），回退标准 2 字；
// twips 一律由字符值×字号派生，避免 firstLine 与 firstLineChars 两套口径不一致。
function sanitizeIndentChars(v) {
  const n = Number(v);
  if (!Number.isFinite(n) || n < 100 || n > 400) {
    if (v != null) console.warn(`⚠️ 正文首行缩进字符=${v} 越界（合理 100~400），按标准 2 字(200)出件`);
    return 200;
  }
  return Math.round(n);
}
const BODY_INDENT_CHARS = sanitizeIndentChars(FMT.正文首行缩进字符 ?? 200);
const BODY_INDENT = Math.round(BODY_INDENT_CHARS / 100 * BODY_SIZE * 10);
const CELL_BEFORE = FMT.单元格段前 || 120;
const TABLE_HEADER_FILL = FMT.表头底色 || "D8D8D8";
const LINE_TABLE_HEADER = FMT.表头行距 || 360;   // 表头行：1.5 倍
const LINE_TABLE_DATA = FMT.表数据行距 || 240;   // 表数据行：1 倍
const PAGE_MARGINS = FMT.页边距 || { top: 1440, right: 1800, bottom: 1440, left: 1800, footer: 992 };
function alignType(value, fallback = AlignmentType.JUSTIFIED) {
  return ({ left: AlignmentType.LEFT, center: AlignmentType.CENTER, right: AlignmentType.RIGHT,
    both: AlignmentType.JUSTIFIED, justified: AlignmentType.JUSTIFIED, justify: AlignmentType.JUSTIFIED })[value] || fallback;
}
const BODY_ALIGN = alignType(FMT.正文对齐, AlignmentType.JUSTIFIED);
const CHAPTER_ALIGN = alignType(FMT.章标题对齐, AlignmentType.CENTER);
const CELL_MARGIN = { top: 40, bottom: 40, left: 108, right: 108 };

function formatChapterHeading(chap) {
  const tpl = CFG.章标题格式 || "（{中文编号}）{标题}";
  return tpl
    .replace("{节编号}", chap.节编号 || String(chap.章号))
    .replace("{中文编号}", chap.中文编号)
    .replace("{标题}", chap.标题);
}

function numberPrefix(chap) {
  if (CFG.编号体系 === "arabic_section" && chap.节编号) return chap.节编号;
  return String(chap.章号);
}

function figTablePrefix(chap) {
  if (chap.节编号) return chap.节编号;
  return String(chap.章号);
}

// ─── 编号工具 ─────────────────────────────────────────────────────────────────

/** 剥除标题文本开头的旧编号：一、 / （一） / 1.1 / 1.2.3 / 1、 / （1） 等 */
function stripLeadNum(t) {
  return String(t)
    .replace(/^\s*（[一二三四五六七八九十0-9]+）\s*/, "")
    .replace(/^\s*[一二三四五六七八九十]+[、.．]\s*/, "")
    .replace(/^\s*\d+(\.\d+)*[、.．\s]\s*/, "")
    .trim();
}
/** 剥除图/表名开头的旧编号或裸"图/表"前缀：图1-1 / 表 3-2 / 图5.6-V / 图5.6-1 / 图2-2-1（三段式） / "图 总体架构" 等 */
function stripLeadFigTbl(t) {
  return String(t)
    // 章号可带小数点(图5.6-)、序号可为数字或字母(-1 / -V)；(-段)+ 允许多段，覆盖 图X-Y、图5.6-1、图2-2-1 三段式各式手写编号
    .replace(/^\s*[图表]\s*[\d一二三四五六七八九十]+(\.\d+)*(\s*[-－—]\s*[0-9A-Za-z]+)+[\s　.]*/, "")
    .replace(/^\s*[图表][\s　]+/, "")                                            // 裸"图 "/"表 "前缀
    .trim();
}

// ─── 段落辅助 ─────────────────────────────────────────────────────────────────

function body(text) {
  return new Paragraph({
    spacing: { line: LINE_BODY, lineRule: LINE_BODY_RULE, after: 0 },
    indent: { firstLine: BODY_INDENT, firstLineChars: BODY_INDENT_CHARS },
    alignment: BODY_ALIGN,
    children: [new TextRun({ text, font: FONT_BODY, size: BODY_SIZE })],
  });
}

function listItem(text, level = 0) {
  const leftIndent = BODY_INDENT + level * 360;
  return new Paragraph({
    spacing: { line: LINE_BODY, lineRule: LINE_BODY_RULE, after: 0 },
    indent: { left: leftIndent, firstLine: 0 },
    alignment: BODY_ALIGN,
    children: [new TextRun({ text, font: FONT_BODY, size: BODY_SIZE })],
  });
}

/** 章标题（文件顶部）：（中文编号）标题。居中、小三、加粗、不分页（正文从第1页起） */
function chapterTitle(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_1,
    alignment: CHAPTER_ALIGN,
    spacing: { line: 360, lineRule: "auto", before: FMT.章标题段前 ?? 0, after: FMT.章标题段后 ?? 120 },
    pageBreakBefore: false,
    children: [new TextRun({ text, font: FONT_HEADING, bold: true, size: FMT.章标题字号 || 30 })],
  });
}
/** 节标题 章号.n（四号，加粗，左对齐） */
function sectionH(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_2,
    alignment: AlignmentType.LEFT,
    spacing: { line: 360, lineRule: "auto", before: 120, after: 60 },
    children: [new TextRun({ text, font: FONT_BODY, bold: true, size: FMT.节标题字号 || 28 })],
  });
}
/** 子节标题 章号.n.m（小四，加粗，左对齐） */
function subSectionH(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_3,
    alignment: AlignmentType.LEFT,
    spacing: { line: 360, lineRule: "auto", before: 60, after: 60 },
    children: [new TextRun({ text, font: FONT_BODY, bold: true, size: FMT.子节标题字号 || 24 })],
  });
}
/** 子模块标题 章号.n.m.k（第4级，小四加粗黑） */
function subModuleH(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_4,
    alignment: AlignmentType.LEFT,
    spacing: { line: 360, lineRule: "auto", before: 60, after: 60 },
    children: [new TextRun({ text, font: FONT_BODY, bold: true, size: 24, color: "000000" })],
  });
}

/** 子功能标题 章号.n.m.k.j（第5级，小四加粗黑） */
function subFunctionH(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_5,
    alignment: AlignmentType.LEFT,
    spacing: { line: 360, lineRule: "auto", before: 60, after: 60 },
    children: [new TextRun({ text, font: FONT_BODY, bold: true, size: 24, color: "000000" })],
  });
}

/** 子项标题 章号.n.m.k.j.i（第6级，小四加粗黑） */
function subItemH(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_6,
    alignment: AlignmentType.LEFT,
    spacing: { line: 360, lineRule: "auto", before: 60, after: 60 },
    children: [new TextRun({ text, font: FONT_BODY, bold: true, size: 24, color: "000000" })],
  });
}

/** 顶层节（ZYF_LEVELS 模式：# → Heading1，用于张远方式"章下五级"结构，映射到壳 J2） */
function topH(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_1,
    alignment: AlignmentType.LEFT,
    spacing: { line: 360, lineRule: "auto", before: 160, after: 80 },
    children: [new TextRun({ text, font: FONT_BODY, bold: true, size: FMT.节标题字号 || 28 })],
  });
}

/** 图片占位符（灰框）+ 图注（图编号在图下方） */
function imagePlaceholder(desc, caption) {
  const els = [
    new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { before: 120, after: caption ? 0 : 120 },
      border: {
        top:    { style: BorderStyle.SINGLE, size: 1, color: "CCCCCC" },
        bottom: { style: BorderStyle.SINGLE, size: 1, color: "CCCCCC" },
        left:   { style: BorderStyle.SINGLE, size: 1, color: "CCCCCC" },
        right:  { style: BorderStyle.SINGLE, size: 1, color: "CCCCCC" },
      },
      shading: { type: ShadingType.CLEAR, fill: "F5F5F5" },
      children: [new TextRun({ text: `[IMAGE: ${desc}]`, font: FONT_BODY, size: 21, color: "888888" })],
    }),
  ];
  if (caption) {
    els.push(new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { before: 60, after: 120 },
      children: [new TextRun({ text: caption, font: FONT_BODY, size: 21, bold: true })],
    }));
  }
  return els;
}

// 读 PNG/JPEG 真实像素尺寸（嵌图按真实宽高比缩放，不写死 16:9）。读不出返回 null。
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

// 出件图片压缩：长边限 1600px、无透明转 JPEG q85（compress_image.py，结果缓存在 系统临时目录/bid_img_cache）。
// FMT.图片压缩=false 可关闭；压缩失败回落原图并告警，不让渲染崩。
function compressForDocx(absPath, buf) {
  if (FMT.图片压缩 === false || process.env.BID_NO_IMG_COMPRESS === "1") return buf;
  try {
    const cache = path.join(require("os").tmpdir(), "bid_img_cache");
    const maxW = String(FMT.图片最大宽度像素 || 1600);
    const out = execFileSync("python3", [path.join(__dirname, "compress_image.py"), absPath, cache, "--max-w", maxW],
      { encoding: "utf-8" }).trim();
    return fs.readFileSync(out);
  } catch (e) {
    console.warn(`⚠️ 图片压缩失败，用原图：${path.basename(absPath)}（${String(e.message).slice(0, 80)}）`);
    return buf;
  }
}

// 真实素材直插：把素材库里的截图/图片按真实宽高比嵌入（最大宽 600px≈正文宽）。
// 素材缺失时优雅降级为占位框 + 告警，不让整篇渲染崩。
function imageEmbed(absPath, caption) {
  let buf;
  try { buf = fs.readFileSync(absPath); }
  catch (e) {
    console.warn(`⚠️ 素材缺失，改用占位框: ${absPath}`);
    return imagePlaceholder(`素材缺失：${path.basename(absPath)}（请将真实截图放入素材库后重渲染）`, caption);
  }
  buf = compressForDocx(absPath, buf);
  const size = getImageSize(buf);
  // 图宽上限按版心宽动态推算，避免越界：CONTENT_WIDTH(twips)/1440*96=版心像素宽，留 8px 安全边。
  const maxW = Math.max(120, Math.floor(CONTENT_WIDTH / 15) - 8);
  let w = maxW, h = Math.round((maxW * 9) / 16);
  if (size && size.w && size.h) { w = Math.min(maxW, size.w); h = Math.round((w * size.h) / size.w); }
  const els = [new Paragraph({
    alignment: AlignmentType.CENTER,
    keepNext: !!caption,
    spacing: { before: 120, after: caption ? 0 : 120 },
    children: [new ImageRun({ data: buf, transformation: { width: w, height: h } })],
  })];
  if (caption) {
    els.push(new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { before: 60, after: 120 },
      children: [new TextRun({ text: caption, font: FONT_BODY, size: 21, bold: true })],
    }));
  }
  return els;
}

/** 表注（放表格上方），居中、五号、加粗 */
function tableCaption(caption) {
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    keepNext: true,
    spacing: { before: 120, after: 60 },
    children: [new TextRun({ text: caption, font: FONT_BODY, size: 21, bold: true })],
  });
}

const TABLE_BORDERS = {
  top:    { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  bottom: { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  left:   { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  right:  { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  insideHorizontal: { style: BorderStyle.SINGLE, size: 4, color: "auto" },
  insideVertical:   { style: BorderStyle.SINGLE, size: 4, color: "auto" },
};

/** 表头单元格：灰底、加粗、水平+垂直居中、段前6磅、内边距 */
function headerCell(text, width) {
  return new TableCell({
    width: { size: width, type: WidthType.DXA },
    shading: { fill: TABLE_HEADER_FILL, type: ShadingType.CLEAR },
    verticalAlign: VerticalAlign.CENTER,
    margins: CELL_MARGIN,
    children: [new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { line: LINE_TABLE_HEADER, lineRule: "auto", before: CELL_BEFORE, after: 0 },
      children: parseInline(text, { size: 21, bold: true }),   // 表头也支持行内公式/加粗
    })],
  });
}

/** 内容单元格：垂直居中、段前6磅、内边距；长文本列左对齐、短列居中 */
function bodyCell(text, width, align = AlignmentType.CENTER) {
  return new TableCell({
    width: { size: width, type: WidthType.DXA },
    verticalAlign: VerticalAlign.CENTER,
    margins: CELL_MARGIN,
    children: [new Paragraph({
      alignment: align,
      spacing: { line: LINE_TABLE_DATA, lineRule: "auto", before: CELL_BEFORE, after: 0 },
      indent: { firstLine: 0 },
      children: parseInline(text, { size: 21 }),   // 单元格支持行内公式 $…$ 与 **加粗**
    })],
  });
}

// ─── 承诺书/声明函框线（单格表格隔离） ─────────────────────────────────────────
// 标题以 承诺书/承诺函/声明函/声明书/保密承诺 结尾的小节，或作者显式写 [BOX] … [/BOX] 的内容，
// 整段装进 1 行 1 列带框表格；框内仍按正文渲染（首行缩进 2 字、行距同正文）。
const BOX_HEAD_RE = /(承诺书|承诺函|声明函|声明书|保密承诺)\s*$/;
function autoBox(lines) {
  const out = [];
  let open = false;
  for (const raw of lines) {
    const hm = raw.trimEnd().match(/^(#{1,6})\s+(.*)$/);
    if (hm && open) { out.push("[/BOX]"); open = false; }
    out.push(raw);
    if (hm && BOX_HEAD_RE.test(hm[2].trim())) { out.push("[BOX]"); open = true; }
  }
  if (open) out.push("[/BOX]");
  return out;
}
function boxTable(children) {
  const B = { style: BorderStyle.SINGLE, size: 8, color: "000000" };
  return new Table({
    width: { size: CONTENT_WIDTH, type: WidthType.DXA }, columnWidths: [CONTENT_WIDTH],
    layout: TableLayoutType.FIXED,
    borders: { top: B, bottom: B, left: B, right: B, insideHorizontal: B, insideVertical: B },
    rows: [new TableRow({ children: [new TableCell({
      width: { size: CONTENT_WIDTH, type: WidthType.DXA },
      margins: { top: 120, bottom: 120, left: 160, right: 160 },
      children: children.length ? children : [new Paragraph({ children: [] })],
    })] })],
  });
}
// 表格/框线后的间隔段（防图表粘连）：空段、固定 8 磅行高、不缩进
function gapPara() {
  return new Paragraph({ spacing: { line: 160, lineRule: "exact", before: 0, after: 0 }, children: [] });
}

// ─── Markdown 解析器（带全书自动编号） ─────────────────────────────────────────

function parseMd(lines, ctx) {
  // ctx: { 章号, n2, n3, fig, tbl }
  const elements = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i].trimEnd();

    if (!line.trim()) { i++; continue; }            // 空行跳过
    if (/^---+\s*$/.test(line)) { i++; continue; }  // 分隔线跳过
    // 引用/过程批注（> 开头）跳过，避免写作备注混入正文
    if (/^>\s/.test(line)) { i++; continue; }

    // [BOX] … [/BOX]：承诺书/声明类内容装入单格框线表（autoBox 按标题自动补标记）
    if (/^\[BOX\]\s*$/i.test(line.trim())) {
      const inner = [];
      i++;
      while (i < lines.length && !/^\[\/BOX\]\s*$/i.test(lines[i].trim())) { inner.push(lines[i]); i++; }
      i++;
      elements.push(boxTable(parseMd(inner, ctx)));
      elements.push(gapPara());
      continue;
    }

    // 标题：## "节"(章号.n)，### "子节"(章号.n.m)，#### "子模块"，##### "子功能"(均保留作者文本)
    const hm = line.match(/^(#{1,6})\s+(.*)$/);
    if (hm) {
      const hashes = hm[1].length;
      const rawText = hm[2].trim();
      // 保留标题编号：作者已在 md 标题里写好编号（如渲染某章的 5.5-5.9 子区间）时，
      // 置 config 保留标题编号=true，节/子节标题原样保留作者编号、只套节/子节样式，不再从 .1 自动重排。
      const KEEP_NUM = CFG.保留标题编号 === true;
      // ZYF_LEVELS 模式：张远方式"章下五级"——# 单独作最高级(Heading1)，其余顺移，支持 5 级映射到壳 J2–J6
      if (process.env.ZYF_LEVELS === "1") {
        // ZYF_NO_NUM=1：只出纯标题、不加文字编号（编号由目标模板的多级列表 numId 自动生成，如张远方（一）/1.1）
        const NO_NUM = process.env.ZYF_NO_NUM === "1";
        const T = stripLeadNum(rawText);
        if (hashes === 1) {
          ctx.n1 += 1; ctx.n2 = 0; ctx.n3 = 0; ctx.n4 = 0; ctx.n5 = 0;
          elements.push(topH(NO_NUM ? T : (KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n1} ${T}`)));
        } else if (hashes === 2) {
          if (ctx.n1 === 0) ctx.n1 = 1;
          ctx.n2 += 1; ctx.n3 = 0; ctx.n4 = 0; ctx.n5 = 0;
          elements.push(sectionH(NO_NUM ? T : (KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n1}.${ctx.n2} ${T}`)));
        } else if (hashes === 3) {
          if (ctx.n2 === 0) ctx.n2 = 1;
          ctx.n3 += 1; ctx.n4 = 0; ctx.n5 = 0;
          elements.push(subSectionH(NO_NUM ? T : (KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n1}.${ctx.n2}.${ctx.n3} ${T}`)));
        } else if (hashes === 4) {
          if (ctx.n3 === 0) ctx.n3 = 1;
          ctx.n4 += 1; ctx.n5 = 0;
          elements.push(subModuleH(NO_NUM ? T : (KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n1}.${ctx.n2}.${ctx.n3}.${ctx.n4} ${T}`)));
        } else {
          if (ctx.n4 === 0) ctx.n4 = 1;
          ctx.n5 += 1;
          elements.push(subFunctionH(NO_NUM ? T : (KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n1}.${ctx.n2}.${ctx.n3}.${ctx.n4}.${ctx.n5} ${T}`)));
        }
        i++; continue;
      }
      if (hashes <= 2) {
        ctx.n2 += 1; ctx.n3 = 0; ctx.n4 = 0; ctx.n5 = 0; ctx.n6 = 0;
        elements.push(sectionH(KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n2} ${stripLeadNum(rawText)}`));
      } else if (hashes === 3) {
        if (ctx.n2 === 0) ctx.n2 = 1;
        ctx.n3 += 1; ctx.n4 = 0; ctx.n5 = 0; ctx.n6 = 0;
        elements.push(subSectionH(KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n2}.${ctx.n3} ${stripLeadNum(rawText)}`));
      } else if (hashes === 4) {
        if (ctx.n3 === 0) ctx.n3 = 1;
        ctx.n4 += 1; ctx.n5 = 0; ctx.n6 = 0;
        elements.push(subModuleH(KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n2}.${ctx.n3}.${ctx.n4} ${stripLeadNum(rawText)}`)); // #### 子模块，编号 章号.n.m.k
      } else if (hashes === 5) {
        if (ctx.n4 === 0) ctx.n4 = 1;
        ctx.n5 += 1; ctx.n6 = 0;
        elements.push(subFunctionH(KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n2}.${ctx.n3}.${ctx.n4}.${ctx.n5} ${stripLeadNum(rawText)}`)); // ##### 子功能，编号 章号.n.m.k.j
      } else {
        if (ctx.n5 === 0) ctx.n5 = 1;
        ctx.n6 += 1;
        elements.push(subItemH(KEEP_NUM ? rawText : `${ctx.prefix}.${ctx.n2}.${ctx.n3}.${ctx.n4}.${ctx.n5}.${ctx.n6} ${stripLeadNum(rawText)}`)); // ###### 子项，编号 章号.n.m.k.j.i
      }
      i++; continue;
    }

    // 行间公式 [FORMULA: LaTeX子集] → 居中 OMML 公式段。贪婪到行尾最后一个 ]：
    // 公式体常含方括号（\sum[...]、\mathbb{1}[...]），[^\]]* 会在第一个 ] 处截断。
    {
      const fm = line.trim().match(/^\[FORMULA\s*[:：]\s*(.+)\]\s*$/i);
      if (fm) {
        const src = (fm[1] || "").trim();
        if (src) { elements.push(formulaPara(src)); ctx.fml = (ctx.fml || 0) + 1; }
        i++; continue;
      }
    }

    // 游离标记清洗（健壮性兜底）：闭合标签 [/TABLE]/[/IMAGE]/[/xxx]、以及只有开括号没有闭合的
    // 残标记（如 "[TABLE" 单独成行）一律吞掉，绝不能漏成 Word 正文文本。子代理偶尔会写
    // [TABLE: 名]…表格行…[/TABLE] 这种带闭合标签的形式，闭合标签在此被静默丢弃。
    if (/^\[\/[A-Za-z]+\]\s*$/.test(line.trim()) || /^\[(TABLE|IMAGE|IMAGE_ASSET|FORMULA)\b[^\]]*$/i.test(line.trim())) {
      // 吞掉是对的（残标记绝不能漏成正文），但要出声：未闭合的 [IMAGE:/[TABLE: 往往是
      // 作者少打了 ]，静默吞掉会让整张图/表凭空消失且无人察觉。闭合标签 [/X] 属正常语法，不告警。
      if (!/^\[\/[A-Za-z]+\]\s*$/.test(line.trim())) {
        console.warn(`⚠ 第 ${i + 1} 行标记未闭合（缺 ]），已跳过，请检查是否丢图/丢表：${line.trim().slice(0, 60)}…`);
      }
      i++; continue;
    }

    // 兼容裸 [TABLE]（无冒号，子代理常见笔误）：把其后紧邻的"表N 标题"行当作表名，
    // 归一化为 [TABLE: 标题]，避免裸标记被当正文原样输出。
    if (/^\[TABLE\]\s*$/i.test(line.trim())) {
      let j = i + 1;
      while (j < lines.length && lines[j].trim() === "") j++;
      let name = "";
      if (j < lines.length) {
        const nxt = lines[j].trim();
        // 下一行是"表3 标题/表3-1 标题"式题注、或不含竖线的短标题行
        const mm = nxt.match(/^表\s*[\d一二三四五六七八九十]+(?:[-—]\d+)?[\s、.:：-]*(.+)$/);
        if (mm) { name = mm[1].trim(); i = j + 1; }
        else if (!nxt.startsWith("|") && !nxt.startsWith("#") && !nxt.startsWith("[") && [...nxt].length <= 30) { name = nxt; i = j + 1; }
        else { name = "说明表"; i++; }
      } else { name = "说明表"; i++; }
      ctx.tbl += 1;
      elements.push(tableCaption(`表${ctx.figPrefix}-${ctx.tbl} ${stripLeadFigTbl(name)}`));
      continue;
    }

    // 表注 [TABLE: 表名] → 自动编号 表章号-序
    if (/^\[TABLE:/i.test(line)) {
      const m = line.match(/\[TABLE:\s*([^\]]+)\]/i);
      if (m) {
        ctx.tbl += 1;
        const name = stripLeadFigTbl(m[1].trim());
        elements.push(tableCaption(`表${ctx.figPrefix}-${ctx.tbl} ${name}`));
      }
      i++; continue;
    }

    // 表格
    if (/^\|/.test(line)) {
      const tableLines = [];
      while (i < lines.length && /^\|/.test(lines[i].trimEnd())) { tableLines.push(lines[i].trimEnd()); i++; }
      const tableEl = parseTable(tableLines);
      if (tableEl) { elements.push(tableEl); elements.push(gapPara()); }   // 表后间隔段，防与下一图/表粘连
      continue;
    }

    // 真实素材直插 [IMAGE_ASSET: 素材库/xxx.png | 图名] → 嵌入真实图片 + 图注自动编号
    if (/^\[IMAGE_ASSET:/i.test(line.trim())) {
      // 图名段贪婪到行内最后一个 ]，允许图名/提示词里含方括号（如 光伏[源]）。
      const m = line.match(/\[IMAGE_ASSET:\s*([^\]|]+?)(?:\s*\|\s*(.+))?\]\s*$/i);
      if (m) {
        const rel = m[1].trim();
        const abs = path.isAbsolute(rel) ? rel : path.join(DATA_ROOT, rel);
        let caption = "";
        if (m[2]) { ctx.fig += 1; caption = `图${ctx.figPrefix}-${ctx.fig} ${stripLeadFigTbl(m[2].trim())}`; }
        elements.push(...imageEmbed(abs, caption));
        i++; continue;
      }
    }

    // 图片占位 [IMAGE: desc | 图名] → 图注自动编号 图章号-序（在图下方）
    if (/\[IMAGE:/i.test(line)) {
      // 提示词里常含方括号（如"光伏[源]/配电与负荷[网荷]"），旧正则用 [^\]|]+? 会在首个 ] 处
      // 提前截断导致整条标记失配、图被静默丢弃（2026-09 试写实测：3 张图只渲染出 2 张，无任何报错）。
      // 改为 desc 与图名均贪婪匹配到【行内最后一个 ]】，并要求其后到行末只剩空白。
      const m = line.match(/\[IMAGE:\s*([^|]+?)(?:\s*\|\s*(.+))?\]\s*$/i);
      if (!m) console.warn(`⚠ 第 ${i + 1} 行含 [IMAGE: 标记但未能解析，该图将被跳过：${line.trim().slice(0, 60)}…`);
      if (m) {
        const desc = m[1].trim();
        let caption = "";
        if (m[2]) { ctx.fig += 1; caption = `图${ctx.figPrefix}-${ctx.fig} ${stripLeadFigTbl(m[2].trim())}`; }
        elements.push(...imagePlaceholder(desc, caption));
        i++; continue;
      }
    }

    // 列表项
    if (/^[-•]\s/.test(line)) { elements.push(listItem(line.replace(/^[-•]\s/, ""))); i++; continue; }
    if (/^\d+\.\s/.test(line)) { elements.push(listItem(line)); i++; continue; }
    if (/^\s{2,}[-•]\s/.test(line)) { elements.push(listItem(line.replace(/^\s+[-•]\s/, ""), 1)); i++; continue; }

    // 普通段落（行内 **粗体**）
    elements.push(new Paragraph({
      spacing: { line: LINE_BODY, lineRule: LINE_BODY_RULE, after: 0 },
      indent: { firstLine: BODY_INDENT, firstLineChars: BODY_INDENT_CHARS },
      alignment: BODY_ALIGN,
      children: parseInline(line.trim()),
    }));
    i++;
  }
  return elements;
}

function parseInline(text, opts = {}) {
  // 先切行内公式 `$…$` → OMML 对象；再在文本片段里切 `**粗体**`。
  // 行内公式与行间公式共用同一解析器，同一符号在正文/表格/公式里长得一样，
  // 评委才对得上号（`P_ess`、`SOC_min` 等变量此前是平文本、下标对不上）。
  // opts.size 控制字号（正文默认 24=12pt，表格单元格传 21）；opts.bold 强制加粗（表头）。
  const size = opts.size || BODY_SIZE;
  const forceBold = !!opts.bold;
  const runs = [];
  const pushText = (s) => {
    if (!s) return;
    const re = /\*\*(.+?)\*\*/g;
    let last = 0, m;
    while ((m = re.exec(s)) !== null) {
      if (m.index > last) runs.push(new TextRun({ text: s.slice(last, m.index), font: FONT_BODY, size, bold: forceBold }));
      runs.push(new TextRun({ text: m[1], font: FONT_BODY, size, bold: true }));
      last = m.index + m[0].length;
    }
    if (last < s.length) runs.push(new TextRun({ text: s.slice(last), font: FONT_BODY, size, bold: forceBold }));
  };
  const seg = /\$([^$]+)\$/g;
  let last = 0, m;
  while ((m = seg.exec(text)) !== null) {
    pushText(text.slice(last, m.index));
    runs.push(parseFormula(m[1]).math);   // 行内 OMML
    last = m.index + m[0].length;
  }
  pushText(text.slice(last));
  return runs.length ? runs : [new TextRun({ text, font: FONT_BODY, size, bold: forceBold })];
}

/** 行间公式：居中独立成段，是真正的 Word 公式对象（OMML），可直接编辑，不是图片 */
function formulaPara(src) {
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 120, after: 120 },
    children: [parseFormula(src).math],
  });
}

// 显示宽度：汉字/全角字符记 2，半角记 1（与列宽算法、审计脚本同口径）
const dispLen = (s) => { let n = 0; for (const ch of String(s)) n += /[一-龥＀-￯，。；：、！？（）《》—…·]/.test(ch) ? 2 : 1; return n; };

// 每显示单位的 DXA 宽度：正文 12pt、宋体全角=240DXA/字=120DXA/显示单位（经成品标书标定确认）
const DXA_PER_UNIT = 12 * 20 / 2;   // = 120
// 表头一行所需列宽 = 表头显示宽 × 120 + 单元格左右内边距
const headerNeedDxa = (hDisp, marg) => hDisp * DXA_PER_UNIT + marg;

/**
 * 表头优先的列宽分配（纯列宽、不改字号/内容；目标：尽量多的表头维持一行）。
 *   情况一 Σ表头需求 ≤ 表宽：锁定各列表头一行需求，余量按“正文一行欲求”比例分配（长句列多分、少换行）。
 *   情况二 预算不足（列多/表头长，物理放不下全部表头）：贪心——最便宜的表头优先满足，最大化一行表头列数；
 *          单列表头需求封顶 40% 表宽，防一个超长表头饿死其它列。
 * 返回整数列宽数组，且列宽和恰为 W。
 */
function allocColWidths(hDisp, bDisp, W, marg) {
  const n = hDisp.length;
  const effMin = Math.min(760, Math.floor(W / n));          // 列多到 760 都放不下时按均分兜底
  const need = hDisp.map(h => Math.max(headerNeedDxa(h, marg), effMin));
  const want = bDisp.map(b => Math.max(b * DXA_PER_UNIT + marg, effMin));  // 正文一行欲求（软，可换行）
  let w;
  if (need.reduce((a, b) => a + b, 0) <= W) {
    const surplus = W - need.reduce((a, b) => a + b, 0);
    const extra = need.map((nd, i) => Math.max(0, want[i] - nd));
    const tot = extra.reduce((a, b) => a + b, 0);
    w = need.map((nd, i) => nd + (tot > 0 ? surplus * extra[i] / tot : surplus / n));
  } else {
    // 预算不足：按各列表头需求“比例”分配（长表头多分、短表头少分），都不低于 effMin。
    // 避免旧“贪心：短表头先吃满”把长表头饿到最小宽、挤成一字一行（表2-1 竖排 bug）。
    const CAP = 0.5 * W;                                   // 单列封顶，防一个超长表头独吞
    const capNeed = need.map(nd => Math.min(nd, CAP));
    const totNeed = capNeed.reduce((a, b) => a + b, 0) || 1;
    w = capNeed.map(c => Math.max(effMin, W * c / totNeed));
    // 若抬下限致超宽，从最宽列按序回收到不超过 W（回收不动 effMin 下限）
    let over = w.reduce((a, b) => a + b, 0) - W;
    while (over > 0.5) {
      const mi = w.indexOf(Math.max(...w));
      const cut = Math.min(over, w[mi] - effMin);
      if (cut <= 0) break;
      w[mi] -= cut; over -= cut;
    }
  }
  w = w.map(x => Math.round(x));
  const drift = W - w.reduce((a, b) => a + b, 0);
  w[w.indexOf(Math.max(...w))] += drift;
  return w;
}

function parseTable(tableLines) {
  const dataLines = tableLines.filter(l => !/^\|[-:| ]+\|?\s*$/.test(l));
  if (dataLines.length < 1) return null;
  const parseRow = (line) => line.replace(/^\||\|$/g, "").split("|").map(c => c.trim());
  const rows = dataLines.map(parseRow);
  const colCount = rows[0].length;

  // 表头显示宽、正文各列最大显示宽 → 表头优先分配列宽
  const headerDisp = rows[0].map(c => dispLen(c || ""));
  const bodyDisp = Array(colCount).fill(0);
  for (let ri = 1; ri < rows.length; ri++)
    for (let ci = 0; ci < colCount; ci++) bodyDisp[ci] = Math.max(bodyDisp[ci], dispLen(rows[ri][ci] || ""));
  const CELL_MARG = CELL_MARGIN.left + CELL_MARGIN.right;
  const colWidths = allocColWidths(headerDisp, bodyDisp, CONTENT_WIDTH, CELL_MARG);

  // 长文本列（任一内容单元格显示宽度>20，约10汉字）整列左对齐，避免长句居中难看
  const longCol = bodyDisp.map(b => b > 20);

  const tableRows = rows.map((rowData, ri) => {
    const isHeader = ri === 0;
    return new TableRow({
      tableHeader: isHeader,
      children: rowData.map((cellText, ci) =>
        isHeader ? headerCell(cellText, colWidths[ci])
                 : bodyCell(cellText, colWidths[ci], longCol[ci] ? AlignmentType.LEFT : AlignmentType.CENTER)),
    });
  });

  // layout: FIXED 必须——否则 OOXML 默认 autofit，Word/LibreOffice 会按内容重算列宽、
  // 覆盖 gridCol/tcW（表头优先列宽形同失效）。fixed 下 gridCol 被严格执行。
  return new Table({ width: { size: CONTENT_WIDTH, type: WidthType.DXA }, columnWidths: colWidths, layout: TableLayoutType.FIXED, borders: TABLE_BORDERS, rows: tableRows });
}

// ─── 页眉/页脚：三态 ──────────────────────────────────────────────────────────
//  HF 不存在(旧项目未实测)        → 兜底"居中页码"页脚，无页眉（保持老行为不回退）
//  HF.页眉/页脚 = null(模板确无)  → 忠实地不输出该部件
//  HF.页眉/页脚 = 对象(实测内容)  → 原样复刻
const HF = CFG.页眉页脚;              // undefined=旧项目；对象=实测结果(权威)
const HF_SIZE = FMT.页眉页脚字号 || 18;

function hfAlign(s) {
  return s === "center" ? AlignmentType.CENTER
       : s === "right"  ? AlignmentType.RIGHT
       : s === "both"   ? AlignmentType.JUSTIFIED
       :                  AlignmentType.LEFT;
}

/** 把实测的页眉/页脚段落复刻成 docx 段落（文本 + 可选页码域）。无可用段落则返回 null。 */
function hfParagraphs(spec) {
  if (!spec || !Array.isArray(spec.段落) || spec.段落.length === 0) return null;
  return spec.段落.map((ln, idx) => {
    const runs = [];
    const txt = (ln.文本 || "").replace(/\s+$/, "");
    if (txt) runs.push(new TextRun({ text: txt, font: FONT_BODY, size: HF_SIZE }));
    // 含页码域：把"当前页码"放到第一段（模板若本无页码域则不加）
    if (spec.含页码域 && idx === 0) {
      if (txt) runs.push(new TextRun({ text: " ", font: FONT_BODY, size: HF_SIZE }));
      runs.push(new TextRun({ children: [PageNumber.CURRENT], font: FONT_BODY, size: HF_SIZE }));
    }
    if (runs.length === 0) runs.push(new TextRun({ text: "", font: FONT_BODY, size: HF_SIZE }));
    return new Paragraph({ alignment: hfAlign(ln.对齐), children: runs });
  });
}

function buildHeaders() {
  if (!HF) return undefined;                 // 旧项目：无页眉
  const ps = hfParagraphs(HF.页眉);           // 页眉=null → 模板确无 → 不输出
  return ps ? { default: new Header({ children: ps }) } : undefined;
}

function buildFooters() {
  if (!HF) {                                  // 旧项目兜底：居中页码，保证不回退
    return { default: new Footer({ children: [new Paragraph({
      alignment: AlignmentType.CENTER,
      children: [new TextRun({ children: [PageNumber.CURRENT], font: FONT_BODY, size: HF_SIZE })],
    })] }) };
  }
  const ps = hfParagraphs(HF.页脚);            // 页脚=null → 模板确无 → 不输出
  return ps ? { default: new Footer({ children: ps }) } : undefined;
}

// ─── 文档构建 ─────────────────────────────────────────────────────────────────

const PAGE_SIZE = {
  width: (FMT.页面尺寸 && FMT.页面尺寸.w) || 11906,
  height: (FMT.页面尺寸 && FMT.页面尺寸.h) || 16838,
};

function buildDoc(chapterHeadingText, bodyElements) {
  return new Document({
    features: { updateFields: true },
    styles: {
      default: { document: { run: { font: FONT_BODY, size: FMT.正文字号 || 24 } } },
      paragraphStyles: [
        { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { size: FMT.章标题字号 || 30, bold: true, font: FONT_HEADING },
          paragraph: { spacing: { line: LINE_BODY, lineRule: "auto", before: 0, after: 120 }, alignment: CHAPTER_ALIGN, outlineLevel: 0 } },
        { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { size: FMT.节标题字号 || 28, bold: true, font: FONT_BODY },
          paragraph: { spacing: { line: LINE_BODY, lineRule: "auto", before: 120, after: 60 }, alignment: AlignmentType.LEFT, outlineLevel: 1 } },
        { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { size: FMT.子节标题字号 || 24, bold: true, font: FONT_BODY },
          paragraph: { spacing: { line: LINE_BODY, lineRule: "auto", before: 60, after: 60 }, alignment: AlignmentType.LEFT, outlineLevel: 2 } },
        { id: "Heading4", name: "Heading 4", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { size: FMT.子节标题字号 || 24, bold: true, font: FONT_BODY, color: "000000" },
          paragraph: { spacing: { line: LINE_BODY, lineRule: "auto", before: 60, after: 60 }, alignment: AlignmentType.LEFT, outlineLevel: 3 } },
        // 显式定义 Heading5/6（否则 docx 库回退到 Word 默认样式=蓝色，与全文黑体标题不一致）
        { id: "Heading5", name: "Heading 5", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { size: FMT.子节标题字号 || 24, bold: true, font: FONT_BODY, color: "000000" },
          paragraph: { spacing: { line: LINE_BODY, lineRule: "auto", before: 60, after: 60 }, alignment: AlignmentType.LEFT, outlineLevel: 4 } },
        { id: "Heading6", name: "Heading 6", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { size: FMT.子节标题字号 || 24, bold: true, font: FONT_BODY, color: "000000" },
          paragraph: { spacing: { line: LINE_BODY, lineRule: "auto", before: 60, after: 60 }, alignment: AlignmentType.LEFT, outlineLevel: 5 } },
      ],
    },
    sections: [{
      properties: { page: { size: PAGE_SIZE, margin: PAGE_MARGINS } },
      headers: buildHeaders(),
      footers: buildFooters(),
      // 不再插入独立标题页；章标题作为首个元素直接位于第1页顶部
      children: [chapterTitle(chapterHeadingText), ...bodyElements],
    }],
  });
}

// ─── 主程序 ───────────────────────────────────────────────────────────────────

const DRAFT_DIR = path.join(DATA_ROOT, CFG.草稿目录 || "草稿");
const TMPL_DIR = path.join(DATA_ROOT, CFG.输出目录 || "输出");
const BACKUP_DIR = path.join(DATA_ROOT, "备份");

// 入口双模式：
//  ① 编号模式（默认·出件用）：`node generate_docx.js <编号>` → 读 config 章节，渲染到 输出/<out>，自动备份。
//  ② 路径模式（测试/一次性渲染）：`node generate_docx.js <草稿.md> [--out <输出.docx>]` → 直接渲染该 md，
//     章号默认 1、标题取文件名（去 NN_ 前缀），不读 config 章节、不备份。移植自专利 harness 并适配本管线。
let prefix, chap, mdPath, outPath;
if (PATH_MODE) {
  mdPath = path.resolve(_arg0);
  if (!fs.existsSync(mdPath)) { console.error(`❌ 草稿不存在: ${_arg0}`); process.exit(1); }
  const _base = path.basename(mdPath).replace(/\.md$/i, "").replace(/^\d+[_-]?/, "");
  prefix = "1";
  chap = { 章号: 1, 中文编号: "一", 标题: _base || "技术文件", draft: path.basename(mdPath), out: path.basename(_cliOut || `${_base}.docx`) };
  outPath = _cliOut || path.join(path.dirname(mdPath), chap.out);
  if (!fs.existsSync(path.dirname(outPath))) fs.mkdirSync(path.dirname(outPath), { recursive: true });
} else {
  prefix = _arg0;
  chap = CFG.章节 && CFG.章节[prefix];
  if (!prefix || !chap) {
    console.error(`用法: node scripts/generate_docx.js <编号 | 草稿.md [--out 输出.docx]>\n可用编号: ${Object.keys(CFG.章节 || {}).join(", ")}`);
    process.exit(1);
  }
  // 健壮性：配置漏填 章号 时，回退用章节键（多为阿拉伯数字，如 "10"），避免编号渲染成 "undefined.1"。
  if (chap.章号 == null && chap.节编号 == null) {
    const n = parseInt(prefix, 10);
    chap.章号 = Number.isNaN(n) ? prefix : n;
    console.warn(`⚠️ 章节[${prefix}] 缺 章号，已回退用章节键 = ${chap.章号}`);
  }
  mdPath = path.join(DRAFT_DIR, chap.draft);
  outPath = path.join(TMPL_DIR, chap.out);
  if (!fs.existsSync(mdPath)) {
    console.error(`❌ MD 草稿不存在: ${chap.draft}（请先在 ${CFG.草稿目录} 写好）`);
    process.exit(1);
  }
  if (!fs.existsSync(TMPL_DIR)) fs.mkdirSync(TMPL_DIR, { recursive: true });
  if (fs.existsSync(outPath)) {
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const backupSubdir = path.join(BACKUP_DIR, `${ts}-auto-${prefix}`);
    fs.mkdirSync(backupSubdir, { recursive: true });
    fs.copyFileSync(outPath, path.join(backupSubdir, chap.out));
    console.log(`  已备份: 备份/${ts}-auto-${prefix}/${chap.out}`);
  }
}

const templatePaths = (CFG.模板格式绑定?.templates || []).map(t => path.resolve(t.path));
if (templatePaths.includes(path.resolve(outPath))) {
  console.error("❌ 输出路径不能覆盖原框架 Word"); process.exit(2);
}
const lines = fs.readFileSync(mdPath, "utf-8").split("\n");
// 编号纪律（框架②）：默认层级派生——作者只写 ##/###/#### 层级，脚本按 章号基号自动排
// 3.1/3.1.1…。保留标题编号=true 仅限"渲染某连续章的子区间"（如单独出 5.5-5.9）；
// 表单标应给每表单设 章号 基号 + 层级派生，切勿用它照抄手写编号（手写易错乱、装配后跳号）。
if (CFG.保留标题编号 === true) {
  console.warn(`⚠️ 保留标题编号=true：编号照抄草稿手写值、不自动派生。仅限渲染连续章的子区间；`
    + `表单/新章请改为设每块 章号 基号 + 作者只写层级（##/###/####），并跑 check_heading_numbering.py 验证。`);
}
const ctx = { 章号: chap.章号, prefix: numberPrefix(chap), figPrefix: figTablePrefix(chap), n1: 0, n2: 0, n3: 0, n4: 0, n5: 0, n6: 0, fig: 0, tbl: 0, fml: 0 };
const bodyElements = parseMd(autoBox(lines), ctx);
const chapterHeading = formatChapterHeading(chap);

// docx 不暴露 docGrid（行网格）；若实测到则在生成后注入 word/document.xml
const DOC_GRID = FMT.文档网格;
function gridXml(g) {
  let a = "";
  if (g.type) a += ` w:type="${g.type}"`;
  if (g.linePitch != null) a += ` w:linePitch="${g.linePitch}"`;
  if (g.charSpace != null) a += ` w:charSpace="${g.charSpace}"`;
  return `<w:docGrid${a}/>`;
}
async function applyDocGrid(buf) {
  const zip = await JSZip.loadAsync(buf);
  let xml = await zip.file("word/document.xml").async("string");
  // docx 8.5 does not serialize firstLineChars; add the measured character
  // indent only to prose indents, leaving list/table offsets untouched.
  xml = xml.replace(/<w:ind\b[^>]*\/>/g, tag => {
    if (!tag.includes(`w:firstLine="${BODY_INDENT}"`) || /w:(?:left|right|hanging)=/.test(tag)) return tag;
    return tag.replace(/\s+w:firstLineChars="[^"]*"/, "").replace(/\/>$/, ` w:firstLineChars="${BODY_INDENT_CHARS}"/>`);
  });
  if (DOC_GRID && (DOC_GRID.linePitch != null || DOC_GRID.charSpace != null)) {
    const g = gridXml(DOC_GRID);
    xml = /<w:docGrid\b[^>]*\/>/.test(xml)
        ? xml.replace(/<w:docGrid\b[^>]*\/>/g, g)
        : xml.replace(/<\/w:sectPr>/, g + "</w:sectPr>");
  }
  zip.file("word/document.xml", xml);
  return zip.generateAsync({ type: "nodebuffer" });
}

const doc = buildDoc(chapterHeading, bodyElements);
Packer.toBuffer(doc)
  .then(applyDocGrid)
  .then((buf) => {
    fs.writeFileSync(outPath, buf);
    try {
      execFileSync("python3", [path.join(__dirname, "check_template_format.py"), "--project-root", DATA_ROOT, "--stamp", outPath, "--kind", "render"], { encoding: "utf8" });
    } catch (err) {
      console.error(`❌ 模板格式戳写入失败: ${err.message}`); process.exit(1);
    }
    console.log(`✅ 已生成: ${outPath}`);
    console.log(`   章标题: ${chapterHeading}   节数:${ctx.n2} 图:${ctx.fig} 表:${ctx.tbl} 公式:${ctx.fml} 元素:${bodyElements.length}`);
  })
  .catch((err) => { console.error("❌ 生成失败:", err.message); process.exit(1); });
