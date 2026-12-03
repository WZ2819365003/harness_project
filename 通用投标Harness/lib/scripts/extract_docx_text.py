#!/usr/bin/env python3
"""把 .docx 抽成纯文本（仅用标准库 zipfile+正则，无需 python-docx）。
给 理解者/审查者 读 招标文件/技术规范书/参考标书 用：抽出来再喂进豆包，或 grep 定位评分表/条款。

用法:
  python3 lib/scripts/extract_docx_text.py "inputs/招标文件.docx"            # 打印全文
  python3 lib/scripts/extract_docx_text.py "inputs/招标文件.docx" > 招标.txt  # 存文件
  python3 lib/scripts/extract_docx_text.py "inputs/招标文件.docx" 评分 评标   # 只打印含关键词的段落
"""
import sys, re, zipfile

def extract(path):
    """按文档顺序返回段落列表（含表格单元格文本）。"""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    # 按段落 <w:p> 切分，逐段把所有 <w:t> 文本拼起来；<w:tab>→制表，<w:br>/段落→换行
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        p = re.sub(r"<w:tab\b[^>]*/>", "\t", p)
        texts = re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S)
        line = re.sub(r"<[^>]+>", "", "".join(texts))  # 兜底：剥除任何残留标记，正文不含 XML 标签
        line = (line.replace("&amp;", "&").replace("&lt;", "<")
                    .replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'"))
        if line.strip():
            paras.append(line.strip())
    return paras

def main():
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(1)
    path = sys.argv[1]
    keywords = sys.argv[2:]
    try:
        paras = extract(path)
    except Exception as e:
        print(f"读取失败: {e}", file=sys.stderr); sys.exit(1)
    for ln in paras:
        if not keywords or any(k in ln for k in keywords):
            print(ln)

if __name__ == "__main__":
    main()
