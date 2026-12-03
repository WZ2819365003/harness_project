# 通用投标 Harness 插件化重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把意大利面式 harness 重构成一个 CC 插件——三层（lib 引擎 / assets 资产 / projects 数据）+ 7 个 phase-skills（原生按需加载）。

**Architecture:** 只搬家+改路径+折叠规则文档，不改任何机制算法。每步一 commit，路径相关步骤后 `pytest lib/tests -q`（迁移后）/`pytest tests -q`（迁移前）必须 67 全绿，作为回归守门。崩了 `git reset --hard` 回上一步。

**Tech Stack:** git mv（保历史）、python/pytest、node(docx)、CC skills/plugin.json。

---

### Task 1：建骨架

**Files:** Create `lib/`, `assets/`, `assets/contracts/`, `.claude-plugin/`

- [ ] **Step 1：建目录**
```bash
cd 通用投标Harness
mkdir -p lib/scripts lib/tests assets/contracts .claude-plugin skills
```
- [ ] **Step 2：基线测试绿（迁移前）**
Run: `python3 -m pytest tests -q` → Expected: 67 passed
- [ ] **Step 3：commit**
```bash
git add -A && git commit -m "refactor(1): 建 lib/assets/.claude-plugin 骨架"
```

### Task 2：搬引擎 + 修 _paths 根算法

**Files:** Move `scripts/*`→`lib/scripts/`、`tests/*`→`lib/tests/`；Modify `lib/scripts/_paths.py`

- [ ] **Step 1：git mv 脚本与测试**
```bash
git mv scripts/* lib/scripts/
git mv tests/* lib/tests/
```
- [ ] **Step 2：改 _paths.py 的 HARNESS_ROOT**
`lib/scripts/_paths.py` 里 `HARNESS_ROOT = Path(__file__).resolve().parents[1]` → `parents[2]`（lib/scripts → repo 根）。DATA_ROOT 逻辑不变。
- [ ] **Step 3：测试绿**
Run: `python3 -m pytest lib/tests -q` → Expected: 67 passed（若失败=路径没对，修到绿）
- [ ] **Step 4：commit**
```bash
git add -A && git commit -m "refactor(2): scripts→lib/scripts, tests→lib/tests, _paths 根上移一层"
```

### Task 3：修字符串路径引用 + hooks 注册

**Files:** Modify 全仓库引用 `scripts/`、`skills/逐块深写编排`、`templates/`、`presets/`、`范例`、`标书素材`、`方法论.md` 的字符串；`.claude/settings.json`、`.codex/hooks.json`

- [ ] **Step 1：定位所有引用**
```bash
grep -rn -E "scripts/|skills/逐块深写编排|templates/|presets/|范例/|标书素材|方法论\.md" lib/ .claude/ .codex/ --include=*.py --include=*.js --include=*.json --include=*.md | grep -v lib/tests
```
- [ ] **Step 2：逐个改为新路径**（`scripts/`→`lib/scripts/`；hook 注册路径同改；assets 类先记录、Task4 后再统一指向 `assets/`）
- [ ] **Step 3：测试 + 实测渲染**
Run: `python3 -m pytest lib/tests -q`（67 绿）+ `node lib/scripts/generate_docx.js 10`（南部县仍出件、0 undefined）
- [ ] **Step 4：commit**
```bash
git add -A && git commit -m "refactor(3): 修脚本内路径引用 + hook 注册指向 lib/scripts"
```

### Task 4：搬资产 + 抽契约 + 方法论归位

**Files:** Move `templates/ presets/ 范例/大纲范例 标书素材/ examples/`→`assets/`；`方法论.md`→`assets/methodology.md`；契约从 `skills/逐块深写编排/references/` 抽到 `assets/contracts/`；插图脚本 `assets/标书素材/insert_*.py`→`lib/scripts/`

- [ ] **Step 1：git mv 资产**
```bash
git mv templates assets/templates; git mv presets assets/presets
git mv 范例/大纲范例 assets/大纲范例; git mv 标书素材 assets/标书素材
git mv examples assets/examples; git mv 方法论.md assets/methodology.md
git mv assets/标书素材/insert_screenshots*.py lib/scripts/ 2>/dev/null || true
git mv "skills/逐块深写编排/references/块级要素契约.md" assets/contracts/
```
- [ ] **Step 2：改指向 assets 的路径引用**（Task3 记录的 + 插图脚本里 `标书素材`→`assets/标书素材`、`截图素材` 路径核对）
- [ ] **Step 3：测试 + 实测**
Run: `python3 -m pytest lib/tests -q`（67 绿）+ 实测 `assemble`/`insert_screenshots_南部县`（仍工作）
- [ ] **Step 4：commit**
```bash
git add -A && git commit -m "refactor(4): templates/presets/范例/标书素材/契约/方法论 → assets/"
```

### Task 5：建 7 个 phase-skill（折叠 roles/workflow/方法论）

**Files:** Create `skills/{投标总纲,标书理解,大纲生成,逐块撰写,拼装出件,终极审查,点对点应答}/SKILL.md`；合并旧 `skills/参照成品写作`+`逐块深写编排`→`逐块撰写`

- [ ] **Step 1：逐个 skill 写 SKILL.md**（frontmatter: name/description 触发词；body: 该阶段加载的 assets 契约 + lib 脚本用法 + 读写产物。内容来源：roles/0→大纲生成、1→标书理解、2→逐块撰写、3→终极审查、4→拼装出件；workflow/* 与 methodology 对应段折入）
- [ ] **Step 2：搬旧 skill 内容**
```bash
git mv skills/逐块深写编排/prompts skills/逐块撰写/prompts 2>/dev/null || true
```
- [ ] **Step 3：测试绿**（skills 是 md，不影响 pytest，但跑一遍确认没误删脚本）
Run: `python3 -m pytest lib/tests -q` → 67 passed
- [ ] **Step 4：commit**
```bash
git add -A && git commit -m "refactor(5): 建 7 个 phase-skill，折叠 roles/workflow/方法论"
```

### Task 6：plugin.json + hooks 迁移

**Files:** Create `.claude-plugin/plugin.json`；对齐 `.claude/settings.json` hook 注册

- [ ] **Step 1：写 plugin.json**（name=通用投标harness；description；skills 列出 7 个；hooks: PostToolUse→lib/scripts/hook_draft_scope.py、PreToolUse→hook_reference_ready/font_check）
- [ ] **Step 2：确认 hook 路径与 settings.json 一致**
- [ ] **Step 3：commit**
```bash
git add -A && git commit -m "refactor(6): .claude-plugin/plugin.json + hooks 注册"
```

### Task 7：清理 + 重写 README

**Files:** Delete `输入/`、`仓库结构.md`、空 `roles/ workflow/ prompts/ scripts/ tests/ templates/ presets/ 范例/`；Rewrite `README.md`

- [ ] **Step 1：删死目录/冗余**
```bash
git rm -r 输入 仓库结构.md 2>/dev/null || true
git rm -r roles workflow prompts 2>/dev/null || true   # 内容已折入 skills/assets
rmdir scripts tests templates presets 范例 2>/dev/null || true
```
- [ ] **Step 2：重写 README.md 为目录地图**（三层 + 7 skill + 指向投标总纲；唯一入口）
- [ ] **Step 3：commit**
```bash
git add -A && git commit -m "refactor(7): 清理死目录 + 重写 README 为目录地图"
```

### Task 8：整体验收

- [ ] **Step 1：全量测试**
Run: `python3 -m pytest lib/tests -q` → 67 passed
- [ ] **Step 2：南部县流水线代表性脚本跑通**
Run: `node lib/scripts/generate_docx.js 10`（0 undefined）+ `python3 lib/scripts/assemble_into_framework.py` + `python3 lib/scripts/check_draft_scope.py <草稿>`（OK）
- [ ] **Step 3：目录树自查**（lib/assets/skills/projects/docs 五个顶层 + plugin.json；无散落根文件）
- [ ] **Step 4：最终 commit**
```bash
git add -A && git commit -m "refactor(8): 插件化重构整体验收通过"
```
