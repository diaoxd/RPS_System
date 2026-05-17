"""数据模型"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from enum import Enum


class MatchType(str, Enum):
    KEYWORD = "keyword"
    SEMANTIC = "semantic"
    BOTH = "both"


class ChunkType(str, Enum):
    PARAGRAPH = "paragraph"
    TABLE = "table"
    HEADING = "heading"


@dataclass
class ParagraphBlock:
    """从 Word/Excel 解析出的原始段落块，还未切 chunk。"""
    text: str                          # 段落文本
    page_start: int                    # 所在页码起始
    page_end: int                      # 所在页码结束（跨页时 > page_start）
    heading_path: List[str]            # 所属标题层级 ["第三章", "3.1 电池"]
    block_type: ChunkType = ChunkType.PARAGRAPH
    source_file: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentChunk:
    """存入向量库的最小语义单元。"""
    chunk_id: str                      # 唯一 ID: "{source_file}:{page_start}:{seq}"
    text: str                          # 用于 Embedding 的文本（截取后，<= CHUNK_MAX_CHARS）
    context_full: str                  # 所属段落的完整内容（返回给用户时用这个）
    page_start: int
    page_end: int
    heading_path: List[str]
    source_file: str
    chunk_type: ChunkType
    char_offset: int                   # 在 context_full 中的起始位置

    @property
    def page_label(self) -> str:
        """页码标签，如 'P9' 或 'P9-10'"""
        if self.page_start == self.page_end:
            return f"P{self.page_start}"
        return f"P{self.page_start}-{self.page_end}"

    @property
    def heading_label(self) -> str:
        """层级标题路径，如 '第三章 > 3.1 电池更换'"""
        return " > ".join(self.heading_path) if self.heading_path else "（无标题）"


@dataclass
class SearchResult:
    """单条检索结果。"""
    chunk: DocumentChunk
    score: float                       # 0-1 归一化得分
    match_type: MatchType
    keyword_matched: bool = False
    vector_matched: bool = False

    def boost(self, extra: float) -> "SearchResult":
        self.score = min(1.0, self.score + extra)
        return self


@dataclass
class SearchResponse:
    """一次检索的完整响应。"""
    query: str
    results: List[SearchResult]
    total_chunks_scanned: int
    elapsed_ms: float

    def to_text(self) -> str:
        """格式化为人类可读文本。"""
        lines = [
            f'搜索: "{self.query}"',
            f"命中 {len(self.results)} 条（共检索 {self.total_chunks_scanned} 个片段，耗时 {self.elapsed_ms:.0f}ms）",
            "─" * 60,
        ]
        for i, r in enumerate(self.results, 1):
            c = r.chunk
            match_mark = {
                MatchType.BOTH: "●",
                MatchType.SEMANTIC: "◇",
                MatchType.KEYWORD: "○",
            }.get(r.match_type, " ")
            lines.append(
                f"\n{i}. {match_mark} [{r.match_type.value}] "
                f"{c.source_file} | {c.page_label} | 得分 {r.score:.2f}"
            )
            if c.heading_path:
                lines.append(f"   章节: {c.heading_label}")
            preview = c.context_full[:200].replace("\n", " ")
            lines.append(f"   {preview}...")
        return "\n".join(lines)

    def to_json(self) -> list:
        """格式化为 JSON 可序列化列表。"""
        return [
            {
                "rank": i,
                "match_type": r.match_type.value,
                "score": round(r.score, 4),
                "source_file": r.chunk.source_file,
                "page_start": r.chunk.page_start,
                "page_end": r.chunk.page_end,
                "heading_path": r.chunk.heading_path,
                "snippet": r.chunk.context_full[:300],
            }
            for i, r in enumerate(self.results, 1)
        ]
