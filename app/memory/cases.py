"""Case retrieval uses an independent vector collection and authoritative SQLite records."""
from __future__ import annotations

import logging

from app.core.config import settings

log = logging.getLogger(__name__)


class CaseMemory:
    def __init__(self, store):
        self.store = store

    def vectors(self):
        from langchain_chroma import Chroma
        from app.rag.store import get_embeddings
        return Chroma(collection_name="diagnosis_cases", persist_directory=settings.chroma_dir,
                      embedding_function=get_embeddings(), collection_metadata={"hnsw:space": "cosine"})

    def sync(self, case_id: str | None = None):
        cases = self.store.cases()
        vs = self.vectors()
        for case in cases:
            if case_id and case["id"] != case_id:
                continue
            cid = case["id"]
            vs.delete(ids=[cid])
            if case["status"] == "active":
                text = " ".join(str(case.get(k, "")) for k in ("scenario", "symptom", "root_cause"))
                vs.add_texts([text], ids=[cid], metadatas=[{"scenario": case["scenario"],
                                                            "order_status": case["order_status"]}])
                self.store.indexed(cid)

    def retrieve(self, scenario: str, order_status: str, symptom: str, version: str = "v1") -> list[dict]:
        active = {c["id"]: c for c in self.store.cases("active")
                  if c.get("scenario") == scenario and c.get("order_status") in {order_status, "ANY"}
                  and c.get("sop_version") == version}
        if not active:
            return []
        try:
            hits = self.vectors().similarity_search_with_relevance_scores(
                symptom, k=settings.memory_case_k,
                filter={"$and": [{"scenario": scenario}, {"order_status": {"$in": [order_status, "ANY"]}}]})
            result = []
            for doc, score in hits:
                cid = getattr(doc, "id", None)
                if cid in active and score >= settings.memory_min_score:
                    c = active[cid]
                    result.append({k: c.get(k) for k in
                                   ("id", "symptom", "root_cause", "effective_steps", "solution")})
            return result
        except Exception:
            log.exception("case retrieval unavailable")
            return []
