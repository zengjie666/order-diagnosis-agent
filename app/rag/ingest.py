"""重建知识库：python -m app.rag.ingest"""
from __future__ import annotations

import logging

from app.core.config import settings
from app.rag.knowledge import load_sop_documents

log = logging.getLogger(__name__)


def ingest(rebuild: bool = True) -> int:
    from app.rag.store import get_vectorstore

    docs = load_sop_documents(settings.knowledge_dir)
    vs = get_vectorstore()
    if rebuild:
        vs.reset_collection()
    if docs:
        vs.add_documents(docs)
    log.info("ingested %s chunks from %s", len(docs), settings.knowledge_dir)
    return len(docs)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(f"已写入 {ingest()} 个片段")
