"""SOP 知识库加载与切片：按“问题场景”切，而不是按固定长度硬切。

切片策略：
1. 先按 Markdown 标题（# 场景、## 步骤/原因/方案）切，一个小节就是一个语义单元；
2. 小节过长时再用递归字符切分兜底（chunk 600、overlap 80）；
3. 每片带元数据：scenario、order_status、section、source，检索时可先按订单状态过滤。
"""
from __future__ import annotations

from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from app.core.frontmatter import parse_frontmatter

_HEADERS = [("#", "h1"), ("##", "h2")]


def load_sop_documents(knowledge_dir: str | Path) -> list[Document]:
    root = Path(knowledge_dir)
    md_split = MarkdownHeaderTextSplitter(headers_to_split_on=_HEADERS, strip_headers=False)
    char_split = RecursiveCharacterTextSplitter(chunk_size=600, chunk_overlap=80)
    docs: list[Document] = []
    for f in sorted(root.rglob("*.md")):
        meta, body = parse_frontmatter(f.read_text(encoding="utf-8"))
        base = {
            "source": str(f.relative_to(root)),
            "scenario": meta.get("scenario", f.stem),
            "order_status": str(meta.get("order_status", "ANY")),
        }
        for sec in md_split.split_text(body):
            sec.metadata = {**base, "section": sec.metadata.get("h2") or sec.metadata.get("h1", "")}
            docs.extend(char_split.split_documents([sec]))
    return docs
