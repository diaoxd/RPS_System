"""语义切分器：将 ParagraphBlock 切分为适合 Embedding 的小块"""

from typing import List, Dict, Tuple
import re

from .models import ParagraphBlock, DocumentChunk, ChunkType
from ..config import CHUNK_MAX_CHARS, CHUNK_MIN_CHARS, CHUNK_CHAR_OVERLAP


class SemanticChunker:
    """按语义边界切分段落，保持标题层级上下文。

    切分策略（优先级递减）：
    1. 按标题切换产生硬边界
    2. 段落间双换行（自然段落分组）
    3. 长度超过 CHUNK_MAX_CHARS 时按句子 / 单换行切分
    4. 切分后不足 CHUNK_MIN_CHARS 的尾部合并到前一块
    """

    _SENTENCE_END_RE = re.compile(r"[。！？!?\n]")

    def __init__(
        self,
        max_chars: int = CHUNK_MAX_CHARS,
        min_chars: int = CHUNK_MIN_CHARS,
        overlap: int = CHUNK_CHAR_OVERLAP,
    ):
        self.max_chars = max_chars
        self.min_chars = min_chars
        self.overlap = overlap

    def chunk(self, blocks: List[ParagraphBlock]) -> List[DocumentChunk]:
        """入口：将段落块列表转为语义 chunk 列表。"""
        if not blocks:
            return []

        # 第一步：按标题边界分组
        groups = self._group_by_heading(blocks)

        # 第二步：每组内按段落边界 / 长度切分
        chunks: List[DocumentChunk] = []
        for group_blocks in groups:
            chunks.extend(self._chunk_group(group_blocks))

        # 第三步：合并过短的尾部 chunk
        chunks = self._merge_short_tails(chunks)

        # 第四步：分配唯一 ID
        self._assign_ids(chunks)

        return chunks

    # ── 分组 ─────────────────────────────────

    def _group_by_heading(self, blocks: List[ParagraphBlock]) -> List[List[ParagraphBlock]]:
        """将 blocks 按标题切换分入不同组。每个标题及其下属内容为一组。"""
        groups: List[List[ParagraphBlock]] = []
        current: List[ParagraphBlock] = []

        for block in blocks:
            if block.block_type == ChunkType.HEADING:
                if current:
                    groups.append(current)
                current = [block]
            else:
                current.append(block)

        if current:
            groups.append(current)

        return groups

    # ── 组内切分 ─────────────────────────────

    def _chunk_group(self, blocks: List[ParagraphBlock]) -> List[DocumentChunk]:
        """对一组共享相同标题层级的 blocks 做语义切分。"""
        heading_path = blocks[0].heading_path if blocks else []
        # 如果第一个块是标题，标题路径要包含它自身
        if blocks and blocks[0].block_type == ChunkType.HEADING:
            title_text = blocks[0].text
            heading_path = heading_path + [title_text] if heading_path else [title_text]

        # 将正文块拼接，记录每个块的起始位置
        body_text, block_map = self._flatten_body_blocks(blocks)
        if not body_text.strip():
            # 纯标题组：单 chunk
            if blocks and blocks[0].block_type == ChunkType.HEADING:
                b = blocks[0]
                return [
                    DocumentChunk(
                        chunk_id="",
                        text=b.text,
                        context_full=b.text,
                        page_start=b.page_start,
                        page_end=b.page_end,
                        heading_path=b.heading_path,
                        source_file=b.source_file,
                        chunk_type=ChunkType.HEADING,
                        char_offset=0,
                    )
                ]
            return []

        # 按最大长度切分 body_text
        segments = self._split_text_by_semantic_boundary(body_text)
        chunks: List[DocumentChunk] = []

        for seg_start, seg_end in segments:
            seg_text = body_text[seg_start:seg_end]
            # 找到覆盖这个区间的所有 block
            seg_page_start, seg_page_end = self._find_page_range(seg_start, seg_end, block_map)
            context = self._build_context(seg_start, seg_end, body_text, block_map)

            chunks.append(
                DocumentChunk(
                    chunk_id="",
                    text=seg_text,
                    context_full=context,
                    page_start=seg_page_start,
                    page_end=seg_page_end,
                    heading_path=heading_path,
                    source_file=block_map[0][2].source_file if block_map else "",
                    chunk_type=ChunkType.PARAGRAPH,
                    char_offset=seg_start,
                )
            )

        return chunks

    def _flatten_body_blocks(
        self, blocks: List[ParagraphBlock]
    ) -> Tuple[str, List[Tuple[int, int, ParagraphBlock]]]:
        """将 blocks 拼成一个大字符串，返回 (text, [(start, end, block), ...])。"""
        parts: List[str] = []
        block_map: List[Tuple[int, int, ParagraphBlock]] = []
        offset = 0

        for block in blocks:
            if block.block_type == ChunkType.HEADING:
                continue  # 标题已做分组边界，正文中跳过

            text = block.text
            start = offset
            end = offset + len(text)
            parts.append(text)
            parts.append("\n\n")  # 段落间双换行
            block_map.append((start, end, block))
            offset = end + 2  # +2 for \n\n

        full_text = "".join(parts)
        return full_text, block_map

    def _split_text_by_semantic_boundary(self, text: str) -> List[Tuple[int, int]]:
        """按语义边界切分长文本，返回 [(start, end), ...] 列表。"""
        if len(text) <= self.max_chars:
            return [(0, len(text))]

        segments: List[Tuple[int, int]] = []
        pos = 0

        while pos < len(text):
            end = pos + self.max_chars
            if end >= len(text):
                segments.append((pos, len(text)))
                break

            # 向前找最佳切分点：优先双换行，其次句末，再次单换行
            window = text[pos:end]
            best = self._find_best_split_pos(window, pos)
            split_at = best if best is not None else end

            segments.append((pos, split_at))
            pos = max(pos + 1, split_at - self.overlap)  # 重叠区域

        return segments

    def _find_best_split_pos(self, window: str, base_pos: int) -> int | None:
        """在 window 中寻找最佳切分位置，返回全局坐标。离末尾越近越好。"""
        # 优先级 1: 后 1/3 窗口内的双换行
        search_start = len(window) * 2 // 3
        tail = window[search_start:]
        match = re.search(r"\n\n", tail)
        if match:
            return base_pos + search_start + match.start()

        # 优先级 2: 后 1/3 窗口内的句末
        for m in re.finditer(r"[。！？](?=\S)", tail):
            return base_pos + search_start + m.end()

        # 优先级 3: 后半段的单换行
        match = re.search(r"\n", tail)
        if match:
            return base_pos + search_start + match.start()

        return None

    # ── 辅助 ─────────────────────────────────

    def _find_page_range(
        self, start: int, end: int, block_map: List[Tuple[int, int, ParagraphBlock]]
    ) -> Tuple[int, int]:
        """根据字符区间找到对应页码范围。"""
        pages = set()
        for bs, be, block in block_map:
            if end > bs and start < be:
                pages.add(block.page_start)
                pages.add(block.page_end)
        pages.discard(0)
        if not pages:
            return 0, 0
        return min(pages), max(pages)

    def _build_context(
        self, start: int, end: int, full_text: str, block_map: List[Tuple[int, int, ParagraphBlock]]
    ) -> str:
        """构建 context_full：扩展到覆盖的完整 block 范围。"""
        ctx_start, ctx_end = start, end
        for bs, be, _ in block_map:
            if end > bs and start < be:
                ctx_start = min(ctx_start, bs)
                ctx_end = max(ctx_end, be)
        # 前后稍微扩展一点
        ctx_start = max(0, ctx_start - 20)
        ctx_end = min(len(full_text), ctx_end + 20)
        return full_text[ctx_start:ctx_end].strip()

    # ── 合并 / ID 分配 ────────────────────────

    def _merge_short_tails(self, chunks: List[DocumentChunk]) -> List[DocumentChunk]:
        """尾部不足 min_chars 的 chunk 合并到前一个。"""
        if not chunks or len(chunks) == 1:
            return chunks

        result: List[DocumentChunk] = []
        for ch in chunks:
            if result and len(ch.text) < self.min_chars:
                prev = result[-1]
                # 合并 text 和 context
                merged_text = prev.text + " " + ch.text
                merged_context = prev.context_full + " " + ch.context_full
                result[-1] = DocumentChunk(
                    chunk_id="",
                    text=merged_text[: self.max_chars],
                    context_full=merged_context,
                    page_start=min(prev.page_start, ch.page_start) if prev.page_start and ch.page_start else max(prev.page_start, ch.page_start),
                    page_end=max(prev.page_end, ch.page_end),
                    heading_path=prev.heading_path,
                    source_file=prev.source_file,
                    chunk_type=prev.chunk_type,
                    char_offset=prev.char_offset,
                )
            else:
                result.append(ch)

        return result

    def _assign_ids(self, chunks: List[DocumentChunk]) -> None:
        """为每个 chunk 分配唯一 ID。"""
        counter: Dict[str, int] = {}
        for ch in chunks:
            key = f"{ch.source_file}:{ch.page_start}"
            seq = counter.get(key, 0)
            ch.chunk_id = f"{ch.source_file}:p{ch.page_start}:{seq}"
            counter[key] = seq + 1
