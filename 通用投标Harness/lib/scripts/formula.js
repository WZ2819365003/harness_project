/**
 * 行间/行内公式渲染器 —— 转发件。
 *
 * 来历：本文件原是通用专利 Harness 的 formula.js，投标 harness 直接抄了一份
 * （两边 md5 相同，无功能差异）。2026-09-07 三个 harness（专利/售前/投标）
 * 的公式四件抽成共用模块 `公式模块/`，由 `公式模块/sync.py --to <harness>`
 * 同步进 `lib/scripts/formula_kit/`（带 FORMULA_KIT_VERSION 指纹）。
 *
 * 哨兵句：**渲染器真源在共用模块，本文件只转发。**
 * 要改渲染行为请改 `公式模块/formula.js` 再 sync，别在这里补丁——
 * 本地改动会被下一次 sync 覆盖，且 `sync.py --to . --check` 会报漂移。
 *
 * 调用方（generate_docx.js 的 require("./formula")、lib/tests/test_formula.py）
 * 不受影响：导出面与路径都没变。
 */
module.exports = require("./formula_kit/formula.js");
