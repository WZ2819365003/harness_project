import insert_point_to_point as ip


def test_parse_md_extracts_zongshu_groups_items_and_labels():
    md = "\n".join([
        "## 点对点应答",
        "我方已逐条研读招标全部条款，无偏离无保留。",
        "### 招标范围（采购需求一）",
        "#### 平台功能",
        "招标要求：平台需支持分钟级调控。",
        "应答：理解并满足。我方平台支持分钟级调控。",
        "### 基本要求（采购需求二）",
        "#### 行业标准",
        "招标要求：遵循 GB/T 44241。",
        "应答：理解并满足。全过程遵循。",
    ])
    zongshu, blocks = ip.parse_md(md)
    assert zongshu.startswith("我方已逐条研读")
    kinds = [k for k, _ in blocks]
    assert kinds == ["h3", "h4", "req", "ans", "h3", "h4", "req", "ans"]
    # 招标要求/应答 各 2 条
    assert sum(1 for k, _ in blocks if k == "req") == 2
    assert sum(1 for k, _ in blocks if k == "ans") == 2


def test_label_regex_matches_both_labels():
    assert ip.LABEL_RE.match("招标要求：原文").group(1) == "招标要求："
    assert ip.LABEL_RE.match("应答：理解并满足。").group(1) == "应答："
    assert ip.LABEL_RE.match("普通正文") is None
