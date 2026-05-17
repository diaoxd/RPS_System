"""ChromaDB 向量库封装：存储 / 检索语义向量"""

import time
from pathlib import Path
from typing import List, Optional
import logging

from .models import DocumentChunk, SearchResult, MatchType
from ..config import VECTOR_DB_DIR, VECTOR_COLLECTION_NAME, VECTOR_SEARCH_TOP_K

logger = logging.getLogger(__name__)


class VectorStore:
    """管理 ChromaDB 集合，封装 chunk 的增/删/查。

    使用方式：
        store = VectorStore()
        store.add_chunks(chunks)
        results = store.search("如何更换电池", top_k=5)
    """

    def __init__(self, db_dir: Optional[Path] = None, collection_name: Optional[str] = None):
        self._db_dir = db_dir or VECTOR_DB_DIR
        self._db_dir.mkdir(parents=True, exist_ok=True)
        self._collection_name = collection_name or VECTOR_COLLECTION_NAME
        self._client = None
        self._collection = None
        self._model = None

    # ── 属性（懒加载） ──────────────────────────

    @property
    def client(self):
        if self._client is None:
            import chromadb
            self._client = chromadb.PersistentClient(path=str(self._db_dir))
        return self._client

    @property
    def collection(self):
        if self._collection is None:
            self._collection = self.client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection

    @property
    def embedding_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            from ..config import EMBEDDING_MODEL_NAME

            self._model = SentenceTransformer(EMBEDDING_MODEL_NAME)
        return self._model

    # ── 写入 ─────────────────────────────────

    def add_chunks(self, chunks: List[DocumentChunk]) -> int:
        """将 chunk 列表写入向量库。返回写入数量。返回前确保落盘。"""
        if not chunks:
            return 0

        ids = [c.chunk_id for c in chunks]
        texts = [c.text for c in chunks]
        metadatas = [
            {
                "source_file": c.source_file,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "heading_path": " > ".join(c.heading_path) if c.heading_path else "",
                "context_full": c.context_full,
                "chunk_type": c.chunk_type.value,
                "char_offset": c.char_offset,
            }
            for c in chunks
        ]

        embeddings = self.embedding_model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        ).tolist()

        self.collection.upsert(ids=ids, embeddings=embeddings, documents=texts, metadatas=metadatas)

        return len(chunks)

    def remove_source(self, source_file: str) -> int:
        """删除指定源文件的所有 chunk。返回删除数量。"""
        existing = self.collection.get(
            where={"source_file": source_file},
            include=["metadatas"],
        )
        if existing["ids"]:
            self.collection.delete(ids=existing["ids"])
        return len(existing["ids"])

    def clear_all(self) -> int:
        """清空整个集合，返回删除数量。"""
        count = self.count()
        self.client.delete_collection(self._collection_name)
        self._collection = None
        return count

    # ── 查询 ─────────────────────────────────

    def search(self, query: str, top_k: int = VECTOR_SEARCH_TOP_K) -> List[SearchResult]:
        """语义搜索，返回 top_k 条结果。"""
        start = time.perf_counter()
        query_vec = self.embedding_model.encode(
            [query], normalize_embeddings=True, show_progress_bar=False
        ).tolist()

        raw = self.collection.query(
            query_embeddings=query_vec,
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )

        elapsed = (time.perf_counter() - start) * 1000
        logger.info("向量搜索 '%s' → %d 条结果, %.0fms", query[:40], len(raw["ids"][0]), elapsed)

        results: List[SearchResult] = []
        for i in range(len(raw["ids"][0])):
            meta = raw["metadatas"][0][i]
            dist = raw["distances"][0][i]

            chunk = DocumentChunk(
                chunk_id=raw["ids"][0][i],
                text=raw["documents"][0][i],
                context_full=meta.get("context_full", ""),
                page_start=meta.get("page_start", 0),
                page_end=meta.get("page_end", 0),
                heading_path=meta.get("heading_path", "").split(" > ") if meta.get("heading_path") else [],
                source_file=meta.get("source_file", ""),
                chunk_type=ChunkType(meta.get("chunk_type", "paragraph")),
                char_offset=meta.get("char_offset", 0),
            )
            # cosine 距离 → 0-1 得分（余弦相似度）
            score = round(1.0 - dist, 4)

            results.append(
                SearchResult(
                    chunk=chunk,
                    score=score,
                    match_type=MatchType.SEMANTIC,
                    vector_matched=True,
                )
            )

        return results

    # ── 元信息 ─────────────────────────────────

    def count(self) -> int:
        """当前集合中的 chunk 总数。"""
        return self.collection.count()

    def stats(self) -> dict:
        """返回集合统计信息。"""
        n = self.count()
        size_mb = 0
        db_file = self._db_dir / "chroma.sqlite3"
        if db_file.exists():
            size_mb = db_file.stat().st_size / (1024 * 1024)
        vector_files = list(self._db_dir.rglob("*.bin"))
        for vf in vector_files:
            size_mb += vf.stat().st_size / (1024 * 1024)

        return {
            "collection": self._collection_name,
            "total_chunks": n,
            "db_disk_mb": round(size_mb, 2),
            "db_path": str(self._db_dir),
        }
