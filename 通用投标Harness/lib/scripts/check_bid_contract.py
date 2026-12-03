#!/usr/bin/env python3
"""冻结技术要素、正文占位、原文编号和表格机械检查；不检查商务或附件。"""
from __future__ import annotations
import argparse
from dataclasses import asdict, dataclass
import re
from pathlib import Path
from _paths import DATA_ROOT, HARNESS_ROOT
from bid_contract import (read_json, entries, MAP_NAME, FACT_NAME, draft_files,
                          SNAPSHOT_NAME, sections, find_section, normalize, location, path_matches,
                          technical_clause)


@dataclass
class Finding:
    level: str
    code: str
    message: str
    file: str = ""
    line: int = 0


@dataclass
class Response:
    number: str
    quote: str
    answer: str
    line: int = 0


def _p2p_tables(text: str) -> tuple[list[Response], set[int]]:
    records, used, header = [], set(), None
    for i, line in enumerate(text.splitlines(), 1):
        if not (line.strip().startswith("|") and line.strip().endswith("|")):
            header = None
            continue
        cells = [c.strip().replace("\\|", "|").replace("<br>", "\n").replace("<br/>", "\n")
                 for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if any("规范书条款" in c or "招标要求" in c for c in cells):
            q = next(j for j, c in enumerate(cells) if "规范书条款" in c or "招标要求" in c)
            n = next((j for j, c in enumerate(cells) if "条款编号" in c), None)
            a = [j for j, c in enumerate(cells) if any(k in c for k in ("投标人理解", "我方应答", "响应结论")) or c == "应答"]
            header = (n, q, a)
            used.add(i)
            continue
        if header:
            used.add(i)
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                continue
            n, q, answers = header
            if q < len(cells):
                records.append(Response(cells[n] if n is not None and n < len(cells) else "",
                                        cells[q], "\n".join(cells[j] for j in answers if j < len(cells)), i))
    return records, used


# build_point_to_point 的条款编号是骨架内部 ID（如"二-2.1-3"=节+条+项），招标原文里并不存在；
# 点对点统一体例只逐字摘原文，故此类内部 ID 不要求出现在应答中，比对靠原文摘句逐字一致。
SKELETON_ID_RE = re.compile(r"^[一二三四五六七八九十百]+-")


def _number_ok(frozen: str, found: str) -> bool:
    if not frozen or not found or SKELETON_ID_RE.match(frozen):
        return True
    return found == frozen


def own_text(text: str) -> str:
    """隔离招标原文区，避免以原文中的要求冒充我方响应。"""
    tables, table_lines = _p2p_tables(text)
    output, quoted = [r.answer for r in tables], False
    for i, line in enumerate(text.splitlines(), 1):
        if i in table_lines:
            continue
        plain = line.replace("**", "").strip()
        if re.match(r"^(?:招标要求|规范书条款)[：:]", plain):
            quoted = True
            continue
        m = re.match(r"^应答[：:]\s*(.*)", plain)
        if m:
            quoted = False
            output.append(m[1])
        elif re.match(r"^#{1,6}\s", plain) or re.match(r"^\s*\*\*\d+[.、]\s+.+\*\*\s*$", line):
            quoted = False
        elif not quoted:
            output.append(line)
    return "\n".join(output)


def has_response(text: str) -> bool:
    text = own_text(text)
    text = re.sub(r"\[(?:IMAGE|IMAGE_ASSET|TABLE|FACT):[^\n]*\]", "", text)
    text = re.sub(r"〔[^〕]*(?:待|填写|提供)[^〕]*〕", "", text)
    text = re.sub(r"满足[（(]无偏差[）)]|\[?待填写\]?|待补充|待写", "", text)
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z0-9]", text))


def response_records(text: str) -> list[Response]:
    """支持统一渲染管线的粗体条目、编号措施及既有四列表格。"""
    pairs, table_lines = _p2p_tables(text)
    quote, answer, mode, number, start = [], [], None, "", 0

    def flush():
        if quote:
            raw = "\n".join(quote).strip()
            # 无独立编号标题时允许原文自身携带编号；不能据此补造被截断的前缀。
            m = re.match(r"^\s*(\d+(?:[.．]\d+)+)", raw)
            pairs.append(Response(number or (m[1] if m else ""), raw, "\n".join(answer).strip(), start))
        quote.clear()
        answer.clear()

    for i, line in enumerate(text.splitlines(), 1):
        if i in table_lines:
            continue
        plain = line.replace("**", "").strip()
        heading = re.match(r"^#{1,6}\s+(.+)", line)
        bold = re.match(r"^\s*\*\*\d+[.、]\s+(.+?)\*\*\s*$", line)
        if heading or bold:
            flush()
            title = heading[1] if heading else bold[1]
            title = re.sub(r"^\d+[.、]\s+", "", title)
            ident = re.match(r"(?:[一二三四五六七八九十]+-)?\d+(?:[.．]\d+)*(?:-\d+)*(?:[（(]\d+[)）])?", title)
            number = ident[0] if ident else ""
            mode = None
            continue
        m = re.match(r"^招标要求[：:]\s*(.*)", plain)
        if m:
            flush()
            quote.append(m[1])
            mode = "quote"
            start = i
            continue
        m = re.match(r"^应答[：:]\s*(.*)", plain)
        if m:
            answer.append(m[1])
            mode = "answer"
            continue
        if mode == "quote":
            quote.append(plain)
        elif mode == "answer":
            answer.append(plain)
    flush()
    return pairs


def response_pairs(text: str) -> list[tuple[str, str]]:
    """兼容只需要摘句/应答的调用方。"""
    return [(r.quote, r.answer) for r in response_records(text)]


def table_findings(text: str, filename: str = "") -> list[Finding]:
    issues, table, fence = [], [], False

    def columns(line):
        return len(re.split(r"(?<!\\)\|", line.strip().strip("|")))

    def flush():
        if len(table) < 2:
            table.clear()
            return
        width = columns(table[0][1])
        separator = table[1][1]
        cells = re.split(r"(?<!\\)\|", separator.strip().strip("|"))
        if not all(re.fullmatch(r"\s*:?-{3,}:?\s*", cell) for cell in cells):
            issues.append(Finding("ERROR", "table_separator", "Markdown表格缺少合法分隔行", filename, table[1][0]))
        for line, content in table[1:]:
            if columns(content) != width:
                issues.append(Finding("ERROR", "table_columns", f"表格列数不一致：表头{width}列，本行{columns(content)}列", filename, line))
        table.clear()

    for i, line in enumerate(text.splitlines(), 1):
        if re.match(r"^\s*(```|~~~)", line):
            flush()
            fence = not fence
        elif not fence and line.strip().startswith("|") and line.strip().endswith("|"):
            table.append((i, line))
        else:
            flush()
    flush()
    return issues


def check_project(root: Path) -> list[Finding]:
    findings = []
    paths = draft_files(root)
    texts = {p: p.read_text(encoding="utf-8") for p in paths}
    mapping = read_json(root / "config" / MAP_NAME)
    if mapping is None:
        findings.append(Finding("WARN", "mapping_unchecked", "未检查冻结要素：尚无要素大纲对照；沿用既有技术覆盖检查"))
    else:
        for item in entries(mapping):
            # 技术功能、交易业务仍属技术标；仅显式标为商务的条款不归本入口。
            if item.get("范围") == "商务":
                continue
            file, section = find_section(root, item)
            ident = item.get("要素ID", "")
            if section is None:
                findings.append(Finding("ERROR", "element_missing", f"{ident}：缺主响应标题或标题位置不唯一"))
                continue
            if not has_response(section.body):
                findings.append(Finding("ERROR", "response_empty", f"{ident}：主响应位置为空或只有预填占位", str(file), section.line))
            # 逐字编号/摘句核对仅对已声明点对点证据的要素，不强迫所有正文重复原文。
            if item.get("点对点"):
                pairs = response_records(section.body)
                raw = item.get("原文摘句", "").strip()
                number = str(item.get("原文编号", ""))
                matching = [r for r in pairs if r.quote == raw and _number_ok(number, r.number)]
                if not matching:
                    findings.append(Finding("ERROR", "original_mismatch", f"{ident}：原文编号/摘句与冻结原文不一致", str(file), section.line))
                elif not any(has_response(r.answer) for r in matching):
                    findings.append(Finding("ERROR", "response_empty", f"{ident}：点对点只有预填占位，无我方应答", str(file), section.line))

    # 冻结大纲的各层标题只检查结构，不要求额外扩写或统一段式。
    outline_path = root / "config/大纲.md"
    if mapping is not None and outline_path.exists():
        outline_heads = sections(outline_path.read_text(encoding="utf-8"))
        for path, text in texts.items():
            actual = sections(text)
            if not actual:
                continue
            roots = {normalize(s.path[0]) for s in actual}
            expected = [s for s in outline_heads if normalize(s.path[0]) in roots]
            for s in expected:
                if not any(path_matches(s.path, a.path) for a in actual):
                    findings.append(Finding("ERROR", "heading_missing", f"冻结大纲标题缺失：{' / '.join(s.path)}", str(path)))

    all_pairs = []
    for path, text in texts.items():
        findings.extend(table_findings(text, str(path)))
        for i, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^\s*\[IMAGE_ASSET:\s*([^|\]]+)", line)
            if m:
                asset = m[1].strip()
                if not any(p.is_file() for p in (root / asset, HARNESS_ROOT / asset)):
                    findings.append(Finding("ERROR", "image_missing", f"图片路径不存在：{asset}", str(path), i))
        for record in response_records(text):
            all_pairs.append(record)
            if technical_clause({"原文": record.quote}) and not has_response(record.answer):
                findings.append(Finding("ERROR", "p2p_placeholder", f"点对点未填：{record.quote[:55]}", str(path), record.line))

    snapshot = read_json(root / "config" / SNAPSHOT_NAME, {})
    originals = snapshot.get("原文清单", [])
    p2p_config = read_json(root / "config/点对点应答清单.json", {})
    if originals and (all_pairs or p2p_config.get("meta", {}).get("启用")):
        compact = lambda s: re.sub(r"\s+", "", s)
        for clause in originals:
            raw = compact(clause.get("原文", ""))
            number = str(clause.get("编号", ""))
            if raw and not any(compact(r.quote) == raw and _number_ok(number, r.number) for r in all_pairs):
                findings.append(Finding("ERROR", "original_mismatch",
                                        f"原文编号/摘句缺失或被改写：{clause.get('编号', '')} {clause.get('原文', '')[:45]}"))

    # 基础共现检查只给提示；岗位、适用条件和语义矛盾由一次成稿审负责。
    facts = read_json(root / "config" / FACT_NAME)
    if facts is not None:
        corpus = "\n".join(own_text(t) for t in texts.values())
        for fact in entries(facts, "facts"):
            value = str(fact.get("值", ""))
            if re.fullmatch(r"\d+(?:\.\d+)?", value):
                unit = str(fact.get("单位", ""))
                if not re.search(r"(?<![\d.])" + re.escape(value) + r"\s*" + re.escape(unit) + r"(?!\d)", corpus):
                    findings.append(Finding("WARN", "fact_not_seen", f"{fact.get('事实ID', '')}：未见基线值{value}{unit}，成稿审时确认"))
    return findings


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project-root", type=Path, default=DATA_ROOT)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        result = check_project(args.project_root)
    except (ValueError, OSError, TypeError) as exc:
        result = [Finding("ERROR", "contract_read", str(exc))]
    if args.json:
        import json
        print(json.dumps([asdict(f) for f in result], ensure_ascii=False))
    else:
        for f in result:
            print(f"{'FAIL' if f.level == 'ERROR' else 'WARN'} [{f.code}] {f.file}:{f.line} {f.message}")
        if not result:
            print("PASS 技术标机械检查；机制正确性由一次成稿审负责")
    return 2 if any(f.level == "ERROR" for f in result) else 0


if __name__ == "__main__":
    raise SystemExit(main())
