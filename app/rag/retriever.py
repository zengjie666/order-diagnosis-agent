"""检索：订单状态元数据过滤 + 向量召回 + 相似度阈值。

低于阈值就当作“没找到”，由上层走追问或转人工，而不是硬塞一个不相关的 SOP 给模型。
后续可加：BM25 混合检索、重排（rerank）、问题改写。
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass

from app.core.config import settings


@dataclass
class SopHit:
    text: str
    score: float
    source: str
    scenario: str
    section: str

    def to_dict(self) -> dict:
        return asdict(self)


def _search_sync(query: str, order_status: str | None, k: int, threshold: float) -> list[SopHit]:
    from app.rag.store import get_vectorstore

    flt = {"order_status": {"$in": [order_status, "ANY"]}} if order_status else None
    results = get_vectorstore().similarity_search_with_relevance_scores(query, k=k, filter=flt)
    hits = []
    for doc, score in results:
        if score < threshold:
            continue
        m = doc.metadata
        hits.append(SopHit(doc.page_content, float(score), m.get("source", ""),
                           m.get("scenario", ""), m.get("section", "")))
    return hits


async def search_sop(query: str, order_status: str | None = None,
                     k: int | None = None, threshold: float | None = None) -> list[SopHit]:
    return await asyncio.to_thread(
        _search_sync, query, order_status,
        k or settings.rag_top_k,
        settings.rag_score_threshold if threshold is None else threshold,
    )
