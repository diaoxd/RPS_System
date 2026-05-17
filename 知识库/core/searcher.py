"""混合检索引擎：关键词 Grep + 语义向量搜索 → 合并去重 → 排序输出"""

import time
from pathlib import Path
from typing import List, Dict, Set, Optional
import subprocess

from .models import DocumentChunk, SearchResult, SearchResponse, MatchType
from .vector_store import VectorStore
from ..config import DOCS_DIR, VECTOR_SEARCH_TOP_K, COMBINED_RESULT_TOP_N


class HybridSearcher:
    """双路混合检索引擎。

    使用方式：
        searcher = HybridSearcher()
        resp = searcher.search("电池怎么换")
        print(resp.to_text())
    """

    def __init__(self, vector_store: Optional[VectorStore] = None, docs_dir: Optional[Path] = None):
        self._store = vector_store or VectorStore()
        self._docs_dir = docs_dir or DOCS_DIR

    # ── 公开接口 ─────────────────────────────

    def search(self, query: str, top_n: int = COMBINED_RESULT_TOP_N) -> SearchResponse:
        """执行混合搜索，返回合并排序后的结果。"""
        t0 = time.perf_counter()

        # 双路并行搜索
        vec_results = self._vector_search(query)
        kw_results = self._keyword_search(query)

        # 合并：相同 chunk 标记为 BOTH 并加分
        merged = self._merge(vec_results, kw_results)

        # 按得分降序，取 top_n
        merged.sort(key=lambda r: r.score, reverse=True)
        merged = merged[:top_n]

        elapsed = (time.perf_counter() - t0) * 1000
        return SearchResponse(
            query=query,
            results=merged,
            total_chunks_scanned=self._store.count(),
            elapsed_ms=elapsed,
        )

    def stats(self) -> dict:
        return self._store.stats()

    # ── 向量搜索 ─────────────────────────────

    def _vector_search(self, query: str) -> List[SearchResult]:
        """语义向量搜索。"""
        try:
            return self._store.search(query, top_k=VECTOR_SEARCH_TOP_K)
        except Exception as e:
            # 向量库可能为空或模型未就绪
            return []

    # ── 关键词搜索 ─────────────────────────────

    def _keyword_search(self, query: str) -> List[SearchResult]:
        """用 grep 在生成的 .md 索引文件中搜索关键词。"""
        if not self._docs_dir.exists():
            return []

        # 提取关键词：按空格和标点拆分，取有意义的短词
        keywords = self._extract_keywords(query)
        if not keywords:
            return []

        results: List[SearchResult] = []
        seen: Set[str] = set()

        for kw in keywords:
            try:
                output = subprocess.run(
                    [
                        "grep", "-r", "-i", "-n", "-l",
                        "--include", "*.md",
                        kw,
                        str(self._docs_dir),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    encoding="utf-8",
                    errors="replace",
                )
                if output.returncode != 0:
                    continue

                for file_path in output.stdout.strip().split("\n"):
                    if not file_path:
                        continue
                    fp = Path(file_path)
                    source = self._md_path_to_source_name(fp)
                    # 找到匹配行对应的页码
                    page_hits = self._get_page_from_md_line(fp, kw)
                    for pg, line_text in page_hits:
                        uid = f"{source}:{pg}:{kw}"
                        if uid in seen:
                            continue
                        seen.add(uid)

                        chunk = DocumentChunk(
                            chunk_id=uid,
                            text=line_text[:500],
                            context_full=line_text,
                            page_start=pg,
                            page_end=pg,
                            heading_path=[],
                            source_file=source,
                            chunk_type=ChunkType.PARAGRAPH,
                            char_offset=0,
                        )
                        results.append(
                            SearchResult(
                                chunk=chunk,
                                score=0.7,       # 关键词匹配基准分
                                match_type=MatchType.KEYWORD,
                                keyword_matched=True,
                            )
                        )
            except subprocess.TimeoutExpired:
                continue

        return results

    @staticmethod
    def _extract_keywords(query: str) -> List[str]:
        """从查询中提取有意义的关键词。"""
        import re
        # 去掉常见停用词
        stop_words = {"的", "了", "在", "是", "我", "有", "和", "就", "不",
                      "人", "都", "一", "一个", "上", "也", "很", "到", "说",
                      "要", "去", "你", "会", "着", "没有", "看", "好", "自己",
                      "这", "怎么", "什么", "如何", "哪个", "哪里"}
        tokens = re.split(r"[，。！？；、：\s,.\!?\;\:\"\'()（）\[\]【】]", query)
        keywords = [t.strip() for t in tokens if t.strip() and t.strip() not in stop_words]
        # 按长度降序：长词更精确
        keywords.sort(key=len, reverse=True)
        return keywords[:5]  # 最多取5个关键词

    @staticmethod
    def _md_path_to_source_name(md_path: Path) -> str:
        """将 md 路径转为原始源文件名。"""
        stem = md_path.stem
        ext_map = {"产品手册": ".docx", "统计表格": ".xlsx"}
        parent = md_path.parent.name
        ext = ext_map.get(parent, ".docx")
        return f"{stem}{ext}"

    @staticmethod
    def _get_page_from_md_line(md_path: Path, keyword: str) -> List[tuple]:
        """从 md 文件中提取包含关键词的行及所属页码。"""
        hits: List[tuple] = []
        current_page = 1
        try:
            with open(md_path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    # 追踪页码标记: [P9]
                    import re
                    pm = re.match(r"^>\s*\*\*\[P(\d+)\]\*\*", line)
                    if pm:
                        current_page = int(pm.group(1))
                    if keyword.lower() in line.lower():
                        # 截取上下文
                        snippet = line.strip()[:300]
                        hits.append((current_page, snippet))
        except Exception:
            pass
        return hits

    # ── 结果合并与重排序 ───────────────────────

    def _merge(
        self, vec_results: List[SearchResult], kw_results: List[SearchResult]
    ) -> List[SearchResult]:
        """合并双路结果：相同源文件+相同页码视为同一命中，标记为 BOTH 并加分。"""
        by_key: Dict[str, SearchResult] = {}

        # 先放向量结果
        for r in vec_results:
            key = f"{r.chunk.source_file}:{r.chunk.page_start}"
            by_key[key] = r

        # 合并关键词结果
        for kw in kw_results:
            key = f"{kw.chunk.source_file}:{kw.chunk.page_start}"
            if key in by_key:
                # 命中同一页面 → 升级为 BOTH 并加分
                merged = by_key[key]
                merged.match_type = MatchType.BOTH
                merged.keyword_matched = True
                merged.vector_matched = True
                merged.score = min(1.0, merged.score + 0.2)
            else:
                by_key[key] = kw

        return list(by_key.values())
