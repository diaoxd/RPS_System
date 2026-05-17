"""知识库入库工具

用法:
    # 单个文件入库
    python ingest.py 产品手册A.docx

    # 指定目录批量入库（按规则自动分类：产品手册 vs 统计表格）
    python ingest.py --dir ./待入库文档

    # 从源文件目录批量入库
    python ingest.py --all

    # 重建整个索引
    python ingest.py --rebuild

    # 删除某个源文件的索引
    python ingest.py --remove 产品手册A.docx

    # 查看索引统计
    python ingest.py --stats
"""

import sys
import argparse
from pathlib import Path

# 将当前目录加入 sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import (
    SOURCE_DIR, DOCS_DIR,
    MANUAL_SOURCE_DIR, TABLE_SOURCE_DIR,
    MANUAL_DOCS_DIR, TABLE_DOCS_DIR,
)
from core.parser import create_parser
from core.chunker import SemanticChunker
from core.vector_store import VectorStore


class IngestionPipeline:
    """文档入库流水线：解析 → 生成 md 索引 → 语义切 chunk → 写入向量库"""

    def __init__(self):
        self._chunker = SemanticChunker()
        self._vector_store = VectorStore()

    def ingest_file(self, file_path: Path) -> dict:
        """入库单个文件。返回统计 dict。"""
        if not file_path.exists():
            return {"error": f"文件不存在: {file_path}"}

        ext = file_path.suffix.lower()
        if ext not in (".docx", ".xlsx", ".xls"):
            return {"error": f"不支持的文件格式: {ext}"}

        # ── 1. 分类 & 确定输出路径 ──
        if ext == ".docx":
            docs_dir = MANUAL_DOCS_DIR
        else:
            docs_dir = TABLE_DOCS_DIR

        md_path = docs_dir / f"{file_path.stem}.md"

        # ── 2. 解析 ──
        parser = create_parser(file_path)
        blocks = parser.parse(file_path)
        if not blocks:
            return {"error": f"解析结果为空: {file_path.name}"}

        # ── 3. 生成 Markdown 索引 ──
        parser.to_markdown(blocks, md_path)

        # ── 4. 语义切 chunk ──
        chunks = self._chunker.chunk(blocks)

        # ── 5. 删除旧数据 + 写入向量库 ──
        self._vector_store.remove_source(file_path.name)
        n = self._vector_store.add_chunks(chunks)

        return {
            "source": file_path.name,
            "md_output": str(md_path),
            "paragraphs": len(blocks),
            "chunks": n,
        }

    def ingest_directory(self, dir_path: Path) -> list:
        """批量入库目录下所有支持的文件。"""
        results = []
        for ext in ("*.docx", "*.xlsx", "*.xls"):
            for fp in sorted(dir_path.rglob(ext)):
                if fp.name.startswith("~$"):  # 跳过 Word 临时文件
                    continue
                r = self.ingest_file(fp)
                results.append(r)
        return results

    def remove_source(self, source_name: str) -> int:
        """删除指定源文件的索引。"""
        return self._vector_store.remove_source(source_name)

    def rebuild(self) -> dict:
        """清空向量库并重新从源文件目录全量入库。"""
        self._vector_store.clear_all()
        results = []
        for src_dir in (MANUAL_SOURCE_DIR, TABLE_SOURCE_DIR):
            if src_dir.exists():
                results.extend(self.ingest_directory(src_dir))
        return {
            "rebuild": True,
            "total_files": len(results),
            "total_chunks": sum(r.get("chunks", 0) for r in results),
            "details": results,
        }

    @property
    def stats(self) -> dict:
        return self._vector_store.stats()


def main():
    parser = argparse.ArgumentParser(description="知识库入库工具")
    parser.add_argument("files", nargs="*", help="要入库的文件路径")
    parser.add_argument("--dir", help="批量入库目录")
    parser.add_argument("--all", action="store_true", help="从源文件目录全量入库")
    parser.add_argument("--rebuild", action="store_true", help="清空并重建索引")
    parser.add_argument("--remove", help="删除指定源文件的索引")
    parser.add_argument("--stats", action="store_true", help="显示索引统计")
    args = parser.parse_args()

    pipeline = IngestionPipeline()

    if args.stats:
        s = pipeline.stats
        print(f"集合: {s['collection']}")
        print(f"总 chunk 数: {s['total_chunks']}")
        print(f"磁盘占用: {s['db_disk_mb']} MB")
        return

    if args.rebuild:
        print("=== 重建索引 ===")
        r = pipeline.rebuild()
        print(f"完成: {r['total_files']} 个文件, {r['total_chunks']} 个 chunk")
        for d in r["details"]:
            status = "ERROR" if "error" in d else "OK"
            name = d.get("source", d.get("error", "?"))
            ch = d.get("chunks", 0)
            print(f"  [{status}] {name} → {ch} chunks")
        return

    if args.remove:
        n = pipeline.remove_source(args.remove)
        print(f"已删除 '{args.remove}' 的 {n} 个 chunk")
        return

    if args.dir:
        results = pipeline.ingest_directory(Path(args.dir))
        for r in results:
            if "error" in r:
                print(f"[ERROR] {r['error']}")
            else:
                print(f"[OK] {r['source']} → {r['chunks']} chunks | {r['md_output']}")
        return

    if args.all:
        results = []
        for src_dir in (MANUAL_SOURCE_DIR, TABLE_SOURCE_DIR):
            if src_dir.exists():
                results.extend(pipeline.ingest_directory(src_dir))
        for r in results:
            if "error" in r:
                print(f"[ERROR] {r['error']}")
            else:
                print(f"[OK] {r['source']} → {r['chunks']} chunks | {r['md_output']}")
        print(f"\n总计: {len(results)} 个文件, {sum(r.get('chunks', 0) for r in results)} 个 chunk")
        return

    if args.files:
        for fp in args.files:
            r = pipeline.ingest_file(Path(fp))
            if "error" in r:
                print(f"[ERROR] {r['error']}")
            else:
                print(f"[OK] {r['source']} → {r['chunks']} chunks | {r['md_output']}")
        return

    parser.print_help()


if __name__ == "__main__":
    main()
