# Harness Writing Gates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop范式A projects from writing draft sections before素材库、映射表、样板确认 and prompt版本快照 are in place.

**Architecture:** Keep preflight checks in `harness_doctor.py`, reuse them from `hook_reference_ready.py`, add a separate read-only `check_draft_scope.py` for draft quality/scope risks, and add `snapshot_prompts.py` to create auditable prompt manifests per project. Tests drive all behavior.

**Tech Stack:** Python standard library, `unittest`, existing Harness path conventions via `_paths.py`.

## Global Constraints

- Do not edit project现场 files under `projects/20260623_*` or `projects/20260618_*`.
- Do not touch `.current_project` or the existing dirty `.gitignore`.
- Use `apply_patch` for file edits.
- Keep generated prompt snapshots under project `config/prompt_snapshot/`; framework keeps only manifest/spec scripts.

---

### Task 1: Doctor/Hook Hard Gates

**Files:**
- Modify: `scripts/harness_doctor.py`
- Modify: `scripts/hook_reference_ready.py`
- Test: `tests/test_harness_doctor.py`
- Create: `tests/test_hook_reference_ready.py`

**Interfaces:**
- Produces: `harness_doctor.run_checks(root, harness_root)` returns `ERROR` for范式A missing `config/业务素材库.md`, missing/invalid `config/映射表.md`, and missing `config/样板确认.md`.
- Produces: `hook_reference_ready.evaluate_event(evt, root, harness_root)` returns `(exit_code, payload)` for tests and CLI hook use.

### Task 2: Draft Scope Check

**Files:**
- Create: `scripts/check_draft_scope.py`
- Create: `tests/test_check_draft_scope.py`
- Modify: `package.json`

**Interfaces:**
- Produces: `check_draft_scope.check_draft(text, max_pending=0)` returning `Issue(level, code, message)`.
- CLI exits `2` on ERROR and supports a draft path argument.

### Task 3: Prompt Version Snapshot

**Files:**
- Create: `prompts/manifest.json`
- Create: `scripts/snapshot_prompts.py`
- Create: `tests/test_snapshot_prompts.py`
- Modify: `package.json`

**Interfaces:**
- Produces: `snapshot_prompts.build_snapshot(root, manifest_path)` with manifest metadata plus sha256 hashes for tracked prompt/workflow files.
- CLI writes `config/prompt_snapshot/manifest.json`.

### Task 4: Documentation

**Files:**
- Modify: `README.md`
- Modify: `workflow/Cursor_ClaudeCode流水线.md`

**Requirement:** Document the new order: `harness_doctor`, `snapshot_prompts`, sample confirmation, then block-by-block writing; `check_draft_scope` before review.
