"use strict";
/**
 * 行间公式解析器：LaTeX 子集 → docx 的 OMML 公式对象。
 *
 * 为什么必须做这个：范例交底书里有 **62 个行间公式**（另有 160 个行内公式）。
 * 对算法类专利而言公式是主力内容载体，把 `P = a/b` 当普通文本渲染，出来的是
 * 技术说明文不是交底书——代理师要的是能直接搬进说明书的公式对象。
 *
 * 支持的语法（够写专利公式，不做完整 LaTeX）：
 *   \frac{分子}{分母}      分式
 *   \sum_{下标}^{上标}     求和（\prod \int 同理）
 *   \sqrt{被开方}          根式
 *   x_{下标}  x^{上标}     上下标（单字符可省花括号：x_i）
 *   \alpha \beta \eta …    希腊字母
 *   \cdot \times \le \ge \ne \approx \pm \in \forall …  运算与关系符
 *   \min \max \log \exp …  函数名（正体）
 *   其余字符原样进 MathRun
 *
 * 解析不了的片段降级为 MathRun 纯文本——仍是公式对象，比退回普通段落好。
 *
 * **已知差别（如实记录）**：docx@8.5.0 产出的是段落内 `<m:oMath>`，外层没有 Word
 * 手工插入"显示公式"时的 `<m:oMathPara>` 包裹。渲染时用居中独立段落承载，在 Word
 * 里的观感与可编辑性与块级公式一致（代理师可直接复制进说明书），但若下游有工具按
 * `oMathPara` 识别块级公式，需知道这个结构差异。
 */

const {
  Math: DMath, MathRun, MathFraction, MathSum, MathRadical,
  MathSubScript, MathSuperScript, MathSubSuperScript, MathFunction,
} = require("docx");

const GREEK = {
  alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", zeta: "ζ",
  eta: "η", theta: "θ", iota: "ι", kappa: "κ", lambda: "λ", mu: "μ",
  nu: "ν", xi: "ξ", pi: "π", rho: "ρ", sigma: "σ", tau: "τ",
  upsilon: "υ", phi: "φ", chi: "χ", psi: "ψ", omega: "ω",
  Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ", Pi: "Π",
  Sigma: "Σ", Phi: "Φ", Psi: "Ψ", Omega: "Ω",
  varepsilon: "ε", vartheta: "ϑ", varphi: "φ", varrho: "ϱ", varsigma: "ς",
};

const SYMBOLS = {
  cdot: "·", times: "×", div: "÷", pm: "±", mp: "∓",
  le: "≤", leq: "≤", ge: "≥", geq: "≥", ne: "≠", neq: "≠",
  approx: "≈", equiv: "≡", propto: "∝", infty: "∞",
  in: "∈", notin: "∉", subset: "⊂", cup: "∪", cap: "∩",
  forall: "∀", exists: "∃", partial: "∂", nabla: "∇",
  rightarrow: "→", to: "→", leftarrow: "←", Rightarrow: "⇒",
  ldots: "…", cdots: "⋯", mid: "∣", parallel: "∥", angle: "∠", ast: "∗", star: "⋆",
  // 序关系与集合：排序、分层、优先级这类方案里常用。缺了会退化成字面单词
  // （实测 `\prec` 渲染成了 "prec"），代理师看到的是一串英文而不是符号。
  prec: "≺", succ: "≻", preceq: "⪯", succeq: "⪰",
  subseteq: "⊆", supset: "⊃", supseteq: "⊇", setminus: "\\",
  emptyset: "∅", cong: "≅", sim: "∼", perp: "⊥",
  leftrightarrow: "↔", mapsto: "↦", Leftrightarrow: "⇔",
  // 取整与定界符：交底书里做档位取整、绝对值目标函数时常用。
  // 缺了会漏成字面单词（实测 \lceil 渲染成 "lceil"）。
  lceil: "⌈", rceil: "⌉", lfloor: "⌊", rfloor: "⌋",
  langle: "⟨", rangle: "⟩", vert: "|", Vert: "‖",
  // 逻辑与集合运算：判据式里写"任一成立即触发"时常用。
  // 缺了会漏成字面单词（实测 `\vee` 渲染成 "vee"）。
  vee: "∨", wedge: "∧", oplus: "⊕", otimes: "⊗", neg: "¬",
  triangleq: "≜", coloneqq: "≔", gets: "←", implies: "⟹",
};

const FUNCS = new Set([
  "min", "max", "log", "ln", "exp", "sin", "cos", "tan", "arg",
  "lim", "sup", "inf", "det", "dim", "mod",
]);

/** 词法：把 LaTeX 子集切成 token 流 */
function tokenize(src) {
  const toks = [];
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    if (c === "\\") {
      const m = /^\\([A-Za-z]+|.)/.exec(src.slice(i));
      if (m) { toks.push({ t: "cmd", v: m[1] }); i += m[0].length; continue; }
      i++; continue;
    }
    if (c === "{") { toks.push({ t: "{" }); i++; continue; }
    if (c === "}") { toks.push({ t: "}" }); i++; continue; }
    if (c === "_") { toks.push({ t: "_" }); i++; continue; }
    if (c === "^") { toks.push({ t: "^" }); i++; continue; }
    if (/\s/.test(c)) {
      if (toks.length && toks[toks.length - 1].t !== "sp") toks.push({ t: "sp" });
      i++; continue;
    }
    toks.push({ t: "ch", v: c });
    i++;
  }
  return toks;
}

/** 解析一个「组」：花括号包裹的整体，或单个 token */
function parseGroup(toks, pos) {
  if (pos.i >= toks.length) return { children: [], text: "" };
  const tk = toks[pos.i];
  if (tk.t === "{") {
    pos.i++;
    const out = parseSeq(toks, pos, true);
    if (pos.i < toks.length && toks[pos.i].t === "}") pos.i++;
    return out;
  }
  pos.i++;
  if (tk.t === "cmd") return atomFromCmd(tk.v, toks, pos);
  if (tk.t === "ch") return { children: [new MathRun(tk.v)], text: tk.v };
  return { children: [], text: "" };
}

// 纯间距命令：Word 的数学排版器自己按算子决定间距，把它们变成字面空格
// 会在公式里留下真空格（实测 `\quad` 出来是两个空格、`\ ` 是一个空格）。
const SPACING_CMDS = new Set(["quad", "qquad", ",", ";", ":", "!", " ", "\\"]);
// \left \right 只是定界符尺寸修饰，本身不产出内容；不登记会漏成字面
// "left" "right"（实测 `\left| … \right|` 渲染成 "left|…right|"）。
const NOOP_CMDS = new Set(["left", "right", "big", "Big", "bigg", "Bigg", "displaystyle", "limits"]);
// 字体命令：只改字形不改内容，直接把花括号里的内容取出来
const FONT_CMDS = new Set(["mathrm", "mathbf", "mathit", "mathsf", "mathtt", "text",
                           "operatorname", "mathcal", "mathbb", "mathfrak", "boldsymbol"]);
// 重音符：用 Unicode 组合附加符号实现。不登记会漏成字面 "hat"/"bar"
// （实测 `\hat{G}_t` 渲染成 "hatG_t"，代理师看到的是英文单词不是估计量记号）。
const ACCENTS = { hat: "\u0302", bar: "\u0304", tilde: "\u0303", vec: "\u20D7",
                  dot: "\u0307", ddot: "\u0308", check: "\u030C", acute: "\u0301" };

function atomFromCmd(name, toks, pos) {
  if (SPACING_CMDS.has(name) || NOOP_CMDS.has(name)) return { children: [], text: "" };
  if (ACCENTS[name]) {
    const g = parseGroup(toks, pos);
    // 组合符加在被修饰内容的**第一个字符之后**，Word 会把它叠在该字符上
    const txt = g.text || "";
    const marked = txt ? txt[0] + ACCENTS[name] + txt.slice(1) : "";
    return { children: marked ? [new MathRun(marked)] : g.children, text: marked, simple: false };
  }
  if (FONT_CMDS.has(name)) {
    // 不处理会漏成字面单词（实测 `\mathrm{round}` 渲染成 "mathrmround"）
    const g = parseGroup(toks, pos);
    return { children: g.children, text: g.text };
  }
  // simple 标记：只产出一个普通字符的命令。序列层会把它并进字符缓冲，
  // 免得 `\Delta P` 变成 Δ、P 两个相邻 run，中间被 Word 撑出字距。
  if (GREEK[name]) return { children: [new MathRun(GREEK[name])], text: GREEK[name], simple: true };
  if (SYMBOLS[name]) return { children: [new MathRun(SYMBOLS[name])], text: SYMBOLS[name], simple: true };
  if (name === "frac") {
    const num = parseGroup(toks, pos);
    const den = parseGroup(toks, pos);
    return {
      children: [new MathFraction({
        numerator: num.children.length ? num.children : [new MathRun("")],
        denominator: den.children.length ? den.children : [new MathRun("")],
      })],
      text: `(${num.text})/(${den.text})`,
    };
  }
  if (name === "sqrt") {
    const g = parseGroup(toks, pos);
    return {
      children: [new MathRadical({
        children: g.children.length ? g.children : [new MathRun("")],
      })],
      text: `√(${g.text})`,
    };
  }
  if (name === "sum" || name === "prod" || name === "int") {
    // \sum_{...}^{...} 后面跟被求和式，交给序列层继续拼，这里只产出带上下限的算子
    let sub = null, sup = null;
    for (let guard = 0; guard < 2; guard++) {
      if (pos.i < toks.length && toks[pos.i].t === "_") { pos.i++; sub = parseGroup(toks, pos); }
      else if (pos.i < toks.length && toks[pos.i].t === "^") { pos.i++; sup = parseGroup(toks, pos); }
      else break;
    }
    const opts = { children: [] };
    if (sub) opts.subScript = sub.children;
    if (sup) opts.superScript = sup.children;
    // 🔥 只有下标时不能用 MathSum。docx 在缺上标时会输出 `<m:supHide m:val="1"/>`，
    // LibreOffice 处理该属性时把 `<m:e>`（被求和式）整个渲染成一个方框——
    // 生成的 XML 完全合规、Word 里也正常，但**转出来的 PDF 是坏的**，
    // 而 PDF 才是最终交付件。实测三式对照：`\sum_i y_i(t)` 出方框，
    // `\sum_{t=1}^{T} e_t`（上下标俱全）正常，`\prod_i`（走回退路径）也正常。
    // 故：上下标俱全才用 nary，只有下标时退回「∑ 带下标 + 被求和式跟随」的写法。
    if (name === "sum" && sub && sup) {
      // 必须把被求和式喂给 MathSum：children 为空时 Word 会画一个虚线空占位框
      // （实测 `\sum_{m \prec i} x_m` 渲染成 `Σ ⬚ x_m`，被用户抓到）。
      // 取"下一个原子连同紧跟的上下标"作为被求和式——正好吃掉 x_m 而不会
      // 越界吞掉后面的 `+ y`。
      const body = parseAtomWithScripts(toks, pos);
      opts.children = body.children.length ? body.children : [new MathRun("")];
      return { children: [new MathSum(opts)], text: `Σ${body.text}` };
    }
    // 退化为「算子符号 + 上下标」的写法：prod/int 本就没有专用类，
    // 只有下标的 sum 也走这条路（见上方注释）。
    const sym = name === "prod" ? "∏" : name === "int" ? "∫" : "∑";
    return wrapScripts([new MathRun(sym)], sym, sub, sup);
  }
  if (FUNCS.has(name)) {
    // 函数名直接当文本 run。原先用 MathFunction 包一个空 children，
    // Word 会在函数名后画一个虚线空占位框（`min ⬚ (…)`）——函数的实参本就
    // 跟在后面由序列层拼出来，这里不需要也不该再占一个空位。
    return { children: [new MathRun(name)], text: name, isFunc: true, funcName: name };
  }
  // 未知命令：原样当文本，不让整条公式崩掉
  return { children: [new MathRun(name)], text: name };
}

function wrapScripts(children, text, sub, sup) {
  if (sub && sup) {
    return {
      children: [new MathSubSuperScript({
        children, subScript: sub.children, superScript: sup.children,
      })],
      text: `${text}_${sub.text}^${sup.text}`,
    };
  }
  if (sub) {
    return {
      children: [new MathSubScript({ children, subScript: sub.children })],
      text: `${text}_${sub.text}`,
    };
  }
  if (sup) {
    return {
      children: [new MathSuperScript({ children, superScript: sup.children })],
      text: `${text}^${sup.text}`,
    };
  }
  return { children, text };
}

// 标识符尾巴：`SOC_{min}` 的下标应挂在整个 SOC 上而不是最后一个 C。
// 严格 LaTeX 只把 C 作基，但交底书里的 SOC / COP / SOH 都是整体符号，
// 按整体挂下标才是作者本意（本框架的公式源都是自己写的，口径可控）。
// 拉丁标识符优先；缓冲以希腊字母结尾时只取那一个字符——
// `R \eta_{cop}` 的下标属于 η 而不是 "Rη"。
const TRAIL_IDENT_RE = /[A-Za-z][A-Za-z0-9]*$/;

/** 解析序列：逐个原子，遇到 _ / ^ 就把前一个原子包成上下标 */
function parseSeq(toks, pos, stopAtBrace) {
  const children = [];
  let text = "";
  let prev = null;   // 上一个原子，供 _ ^ 附着
  let buf = "";      // 连续普通字符缓冲

  // 🔥 连续字符必须并进同一个 MathRun。
  // 逐字符各占一个 run 时，Word 会在 run 之间加字距，`SOC` 排成 `S O C`、
  // `\min(...)` 排成 `m i n (`——XML 里没有任何空格字符，靠查 <m:t> 空白
  // 根本发现不了，只有看渲染结果才暴露（实测被用户在成稿里指出）。
  const flushBuf = () => {
    if (buf) { children.push(new MathRun(buf)); text += buf; buf = ""; }
  };
  const flush = () => {
    if (prev) { children.push(...prev.children); text += prev.text; prev = null; }
  };

  while (pos.i < toks.length) {
    const tk = toks[pos.i];
    if (stopAtBrace && tk.t === "}") break;

    if (tk.t === "_" || tk.t === "^") {
      pos.i++;
      const script = parseGroup(toks, pos);
      let base;
      if (buf) {                       // 上下标挂在缓冲里的标识符尾巴上
        const m = TRAIL_IDENT_RE.exec(buf);
        const ident = m ? m[0] : buf.slice(-1);   // 希腊字母等非拉丁：只取尾字符
        const head = buf.slice(0, buf.length - ident.length);
        if (head) { children.push(new MathRun(head)); text += head; }
        buf = "";
        base = { children: [new MathRun(ident)], text: ident };
      } else {
        base = prev || { children: [new MathRun("")], text: "" };
      }
      prev = null;
      let sub = null, sup = null;
      if (tk.t === "_") sub = script; else sup = script;
      // 紧接着的另一半（x_i^2）
      if (pos.i < toks.length && (toks[pos.i].t === "_" || toks[pos.i].t === "^")) {
        const t2 = toks[pos.i].t;
        pos.i++;
        const s2 = parseGroup(toks, pos);
        if (t2 === "_") sub = s2; else sup = s2;
      }
      prev = wrapScripts(base.children, base.text, sub, sup);
      continue;
    }

    // LaTeX 的空白只是分隔符，没有排版含义——数学排版器自己按算子决定间距。
    // 原先把它当字面空格 push 进去，Word 里就是一串真空格（显示为间隔点）。
    if (tk.t === "sp") { pos.i++; continue; }

    if (tk.t === "ch") { flush(); buf += tk.v; pos.i++; continue; }

    flush();
    const atom = parseGroup(toks, pos);
    if (atom.simple) { buf += atom.text; continue; }   // 单字符符号并入缓冲
    flushBuf();
    prev = atom;
  }
  flush(); flushBuf();
  return { children, text };
}

/** 一个原子 + 紧跟其后的上下标（供 \sum 之类取被作用式用） */
function parseAtomWithScripts(toks, pos) {
  while (pos.i < toks.length && toks[pos.i].t === "sp") pos.i++;
  if (pos.i >= toks.length) return { children: [], text: "" };
  let atom = parseGroup(toks, pos);
  while (pos.i < toks.length && (toks[pos.i].t === "_" || toks[pos.i].t === "^")) {
    const t = toks[pos.i].t; pos.i++;
    const s = parseGroup(toks, pos);
    atom = t === "_" ? wrapScripts(atom.children, atom.text, s, null)
                     : wrapScripts(atom.children, atom.text, null, s);
  }
  return atom;
}

/**
 * 把一条公式源码变成 docx Math 对象。
 * 返回 { math, text }——text 是纯文本近似，供对账与闸门统计用。
 */
function parseFormula(src) {
  const source = String(src).trim();
  try {
    const toks = tokenize(source);
    const seq = parseSeq(toks, { i: 0 }, false);
    const children = seq.children.length ? seq.children : [new MathRun(source)];
    return { math: new DMath({ children }), text: seq.text || source, ok: true };
  } catch (e) {
    // 任何解析异常都降级为整条纯文本公式对象，绝不让一条公式毁掉整篇渲染
    return { math: new DMath({ children: [new MathRun(source)] }), text: source, ok: false };
  }
}

module.exports = { parseFormula, tokenize };
