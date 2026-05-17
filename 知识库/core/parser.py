"""文档解析器：Word (docx) 和 Excel (xlsx) → List[ParagraphBlock] + Markdown 输出"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Iterator, Union
import re
import warnings

import docx
from docx.document import Document as _DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table as DocxTable, _Cell
from docx.text.paragraph import Paragraph as DocxParagraph
from docx.oxml.ns import qn
import pandas as pd

from .models import ParagraphBlock, ChunkType
from ..config import CHUNK_MAX_CHARS


# ── 工具：遍历 Word 文档中的段落和表格（按顺序） ──────────

def _iter_block_elements(parent: _DocxDocument) -> Iterator[Union[DocxParagraph, DocxTable]]:
    """按文档顺序 yield 每个 Paragraph 和 Table。"""
    if isinstance(parent, _DocxDocument):
        parent_elm = parent.element.body
    elif isinstance(parent, _Cell):
        parent_elm = parent._tc
    else:
        raise TypeError(f"Unsupported parent type: {type(parent)}")

    for child in parent_elm.iterchildren():
        if isinstance(child, CT_P):
            yield DocxParagraph(child, parent)
        elif isinstance(child, CT_Tbl):
            yield DocxTable(child, parent)


# ── 基础解析器接口 ─────────────────────────────────

class BaseParser(ABC):
    """解析器基类"""

    @abstractmethod
    def parse(self, file_path: Path) -> List[ParagraphBlock]:
        """解析文件，返回段落块列表。"""
        ...

    def to_markdown(self, blocks: List[ParagraphBlock], output_path: Path) -> Path:
        """将段落块写入 Markdown 文件（带页码标记）。返回输出路径。"""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        last_page = 0
        lines: List[str] = []
        source = blocks[0].source_file if blocks else ""

        for block in blocks:
            if block.page_start != last_page:
                lines.append("")
                lines.append(f"> **[P{block.page_start}]**")
                lines.append("")
                last_page = block.page_start

            if block.block_type == ChunkType.HEADING:
                level = len(block.heading_path)
                prefix = "#" * min(level, 6)
                lines.append(f"{prefix} {block.text}")
            elif block.block_type == ChunkType.TABLE:
                lines.append("")
                lines.append(block.text)
                lines.append("")
            else:
                lines.append(block.text)
                lines.append("")

        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        return output_path


# ── Word 解析器 ───────────────────────────────────

class DocxParser(BaseParser):
    """解析 Word (.docx) 文档，检测显式分页符和分节符来追踪页码。

    支持两种分页检测：
    1. 显式分页符 <w:br w:type="page"/> — 用户手动插入
    2. lastRenderedPageBreak — Word 上次渲染时的软件分页位置（更准确）
    3. 分节符 <w:sectPr> — 节间默认为新页
    """

    def __init__(self):
        self._page: int = 1
        self._source: str = ""
        self._heading_stack: List[str] = []

    # ── 公开接口 ─────────────────────────────

    def parse(self, file_path: Path) -> List[ParagraphBlock]:
        self._page = 1
        self._source = file_path.name
        self._heading_stack = []
        blocks: List[ParagraphBlock] = []

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            document = docx.Document(str(file_path))

        for element in _iter_block_elements(document):
            if self._has_page_break(element):
                self._page += 1

            if isinstance(element, DocxParagraph):
                blocks.extend(self._handle_paragraph(element))
            elif isinstance(element, DocxTable):
                blocks.extend(self._handle_table(element))

        return blocks

    # ── 分页检测 ─────────────────────────────

    def _has_page_break(self, element: Union[DocxParagraph, DocxTable]) -> bool:
        """检测元素中是否包含分页标记。"""
        if isinstance(element, DocxParagraph):
            return self._para_has_page_break(element)
        elif isinstance(element, DocxTable):
            # 表格前的段落可能带分页符，取表格在 body 中的前一个兄弟段落检查
            return self._table_has_section_break(element)
        return False

    def _para_has_page_break(self, para: DocxParagraph) -> bool:
        """检查段落的 XML，查找显式分页符或 lastRenderedPageBreak。"""
        xml_str = para._element.xml

        # 方式 A: 显式分页符 <w:br w:type="page"/>
        if 'w:type="page"' in xml_str or "w:type='page'" in xml_str:
            return True

        # 方式 B: lastRenderedPageBreak（Word 上次保存时的渲染分页位置，更贴近实际）
        if "lastRenderedPageBreak" in xml_str:
            return True

        # 方式 C: 分节符，检查是否指定了新页
        return self._para_has_new_page_section(para._element)

    def _para_has_new_page_section(self, para_elm) -> bool:
        """检查段落属性中是否包含分节符且要求新页开始。"""
        pPr = para_elm.find(qn("w:pPr"))
        if pPr is None:
            return False
        sectPr = pPr.find(qn("w:sectPr"))
        if sectPr is None:
            return False
        type_el = sectPr.find(qn("w:type"))
        # type 不存在 → 默认 nextPage；存在则检查值
        if type_el is None:
            return True
        val = type_el.get(qn("w:val"))
        return val in ("nextPage", "evenPage", "oddPage")

    def _table_has_section_break(self, table: DocxTable) -> bool:
        """检查表格元素自身是否关联了分节符。"""
        tblPr = table._tbl.find(qn("w:tblPr"))
        if tblPr is None:
            return False
        sectPr = tblPr.find(qn("w:sectPr"))
        return sectPr is not None

    # ── 段落处理 ─────────────────────────────

    def _handle_paragraph(self, para: DocxParagraph) -> List[ParagraphBlock]:
        """将单个段落转为 ParagraphBlock 列表。"""
        text = para.text.strip()
        if not text:
            return []

        style = para.style.name if para.style else ""

        if style.startswith("Heading"):
            return self._heading_to_blocks(para, style)
        else:
            return self._body_para_to_blocks(para)

    def _heading_to_blocks(self, para: DocxParagraph, style: str) -> List[ParagraphBlock]:
        """标题段落：更新 heading_stack 并生成 HEADING 类型块。"""
        text = para.text.strip()
        try:
            level = int(style.split()[-1])
        except (ValueError, IndexError):
            level = 2

        # 维护标题栈：当前层级之后的内容弹出，新标题入栈
        if level <= len(self._heading_stack):
            self._heading_stack = self._heading_stack[: level - 1]
        self._heading_stack.append(text)

        return [
            ParagraphBlock(
                text=text,
                page_start=self._page,
                page_end=self._page,
                heading_path=list(self._heading_stack[:-1]),  # 不含自身
                block_type=ChunkType.HEADING,
                source_file=self._source,
            )
        ]

    def _body_para_to_blocks(self, para: DocxParagraph) -> List[ParagraphBlock]:
        """正文段落。"""
        text = para.text.strip()
        if not text:
            return []

        return [
            ParagraphBlock(
                text=text,
                page_start=self._page,
                page_end=self._page,
                heading_path=list(self._heading_stack),
                block_type=ChunkType.PARAGRAPH,
                source_file=self._source,
            )
        ]

    # ── 表格处理 ─────────────────────────────

    def _handle_table(self, table: DocxTable) -> List[ParagraphBlock]:
        """将 Word 表格转为 Markdown 表格格式的 ParagraphBlock。"""
        rows: List[List[str]] = []
        for row in table.rows:
            cells = [self._cell_text(cell) for cell in row.cells]
            rows.append(cells)

        if not rows:
            return []

        md_lines = self._rows_to_md_table(rows)
        md_text = "\n".join(md_lines)

        return [
            ParagraphBlock(
                text=md_text,
                page_start=self._page,
                page_end=self._page,
                heading_path=list(self._heading_stack),
                block_type=ChunkType.TABLE,
                source_file=self._source,
            )
        ]

    @staticmethod
    def _cell_text(cell) -> str:
        """提取单元格内所有段落的合并文本。"""
        parts = []
        for para in cell.paragraphs:
            t = para.text.strip()
            if t:
                parts.append(t)
        return " ".join(parts).replace("|", "\\|")

    @staticmethod
    def _rows_to_md_table(rows: List[List[str]]) -> List[str]:
        """将二维列表转为 Markdown 表格字符串。"""
        col_count = max(len(r) for r in rows)
        # 补齐列数
        padded = [r + [""] * (col_count - len(r)) for r in rows]

        lines = [
            "| " + " | ".join(padded[0]) + " |",
            "| " + " | ".join(["---"] * col_count) + " |",
        ]
        for row in padded[1:]:
            lines.append("| " + " | ".join(row) + " |")

        return lines


# ── Excel 解析器 ──────────────────────────────────

class ExcelParser(BaseParser):
    """解析 Excel (.xlsx) 文件，每个 Sheet 生成一个 TABLE 块。"""

    def parse(self, file_path: Path) -> List[ParagraphBlock]:
        source = file_path.name
        blocks: List[ParagraphBlock] = []

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            xls = pd.ExcelFile(file_path, engine="openpyxl")

        for sheet_name in xls.sheet_names:
            df = pd.read_excel(file_path, sheet_name=sheet_name, engine="openpyxl")
            if df.empty:
                continue

            # DataFrame → Markdown table
            md = df.to_markdown(index=False)

            blocks.append(
                ParagraphBlock(
                    text=md,
                    page_start=0,              # Excel 无页码，用 sheet name 代替
                    page_end=0,
                    heading_path=[sheet_name],
                    block_type=ChunkType.TABLE,
                    source_file=source,
                    metadata={"sheet_name": sheet_name, "row_count": len(df)},
                )
            )

        return blocks

    def to_markdown(self, blocks: List[ParagraphBlock], output_path: Path) -> Path:
        """Excel 的 md 输出：以 sheet 名为标题。"""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        source = blocks[0].source_file if blocks else ""
        lines = [f"# {source}\n"]

        for block in blocks:
            sheet = block.metadata.get("sheet_name", "")
            lines.append(f"## {sheet}\n")
            lines.append(block.text)
            lines.append("")

        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        return output_path


# ── 工厂函数 ──────────────────────────────────────

def create_parser(file_path: Path) -> BaseParser:
    """根据文件后缀返回对应的解析器实例。"""
    ext = file_path.suffix.lower()
    if ext == ".docx":
        return DocxParser()
    elif ext in (".xlsx", ".xls"):
        return ExcelParser()
    else:
        raise ValueError(f"不支持的文件格式: {ext}")
