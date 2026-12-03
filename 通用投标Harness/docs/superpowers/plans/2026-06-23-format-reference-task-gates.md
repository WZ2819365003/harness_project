# Format Reference Task Gates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prevent范式A写作者“一口气写完整章” and force each draft block to carry an auditable task scope plus format-reference material pack.

**Architecture:** Add two small standard-library CLIs: one builds `config/写作任务清单.md` from the outline, the other retrieves deterministic format-reference snippets into `config/retrieval_log/`. Extend `harness_doctor.py` and `hook_reference_ready.py` so范式A草稿写入 must have exactly one active task and a matching retrieval log. Extend `check_draft_scope.py` with an optional new-content breadth gate.

**Tech Stack:** Python standard library, `unittest`, existing Harness path conventions via `_paths.py`; no vector database or third-party RAG dependency in this pass.

## Global Constraints

- Do not edit project现场 files under `projects/20260623_*` or `projects/20260618_*`.
- Do not touch `.current_project` or the existing dirty `.gitignore`.
- Use `apply_patch` for file edits.
- Keep retrieval deterministic and auditable: every reference snippet must include source path and “可借/禁用”.
- Treat prior bid text as format/material organization reference only unless it comes from the current project `inputs/` or `config/业务素材库.md`.

---

### Task 1: Format Reference Retrieval

**Files:**
- Create: `scripts/retrieve_format_reference.py`
- Create: `tests/test_retrieve_format_reference.py`
- Modify: `package.json`

**Interfaces:**
- Produces: `collect_snippets(harness_root: Path, project_root: Path) -> list[Snippet]`
- Produces: `rank_snippets(query: str, snippets: list[Snippet], limit: int = 5) -> list[RankedSnippet]`
- Produces: `build_reference_pack(query: str, ranked: list[RankedSnippet]) -> str`
- CLI writes `config/retrieval_log/<task_id>.md` when `--task-id <id> --write` is supplied.

- [x] Write failing tests for source labeling, `可借/禁用`, and current-project factual-source separation.
- [x] Run target test and verify it fails because the module is missing.
- [x] Implement the minimal deterministic retrieval module.
- [x] Run target test and verify it passes.

### Task 2: Writing Task List

**Files:**
- Create: `scripts/build_writing_tasks.py`
- Create: `tests/test_build_writing_tasks.py`
- Modify: `package.json`

**Interfaces:**
- Produces: `extract_tasks(outline_text: str) -> list[WritingTask]`
- Produces: `render_tasks(tasks: list[WritingTask], active_id: str | None = None) -> str`
- CLI writes `config/写作任务清单.md`, with at most one `active` row.

- [x] Write failing tests for outline parsing and single-active rendering.
- [x] Run target test and verify it fails because the module is missing.
- [x] Implement the minimal task-list builder.
- [x] Run target test and verify it passes.

### Task 3: Doctor and Hook Gates

**Files:**
- Modify: `scripts/harness_doctor.py`
- Modify: `scripts/hook_reference_ready.py`
- Modify: `tests/test_harness_doctor.py`
- Modify: `tests/test_hook_reference_ready.py`

**Interfaces:**
- Consumes: `config/写作任务清单.md` rows with `active` status.
- Consumes: `config/retrieval_log/<active_task_id>.md`.
- Produces: `ERROR` codes `writing_task_list_missing`, `writing_task_active_missing`, `writing_task_active_multiple`, and `format_reference_missing`.

- [x] Write failing tests for missing task list, no active task, multiple active tasks, and missing retrieval log.
- [x] Run target tests and verify they fail for missing error codes.
- [x] Implement task-list parsing and gate checks in `harness_doctor.py`.
- [x] Run target tests and verify they pass.

### Task 4: Draft Breadth Gate and Docs

**Files:**
- Modify: `scripts/check_draft_scope.py`
- Modify: `tests/test_check_draft_scope.py`
- Modify: `README.md`
- Modify: `workflow/Cursor_ClaudeCode流水线.md`

**Interfaces:**
- Produces: optional `check_new_content_scope(text: str, max_h4: int = 1, max_h5: int = 3) -> list[Issue]`.
- CLI supports `--new-content --max-h4 1 --max-h5 3` for checking the latest block before it is merged into a full chapter.

- [x] Write failing test for new content spanning multiple H4 modules.
- [x] Run target test and verify it fails because the function/CLI option is absent.
- [x] Implement breadth checks without changing full-draft default behavior.
- [x] Update docs with the block loop: build task list → activate one task → retrieve format pack → write only that block → scope check → review.
- [x] Run full verification.
