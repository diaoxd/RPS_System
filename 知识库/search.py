"""知识库检索工具

用法:
    # 文本格式输出（默认，方便阅读）
    python search.py "电池怎么更换"

    # JSON 格式输出（便于程序消费）
    python search.py "电池怎么更换" --format json

    # 指定返回条数
    python search.py "电池怎么更换" --top-n 10

    # 查看索引统计
    python search.py --stats
"""

import sys
import argparse
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.searcher import HybridSearcher


def main():
    arg_parser = argparse.ArgumentParser(description="知识库检索工具")
    arg_parser.add_argument("query", nargs="?", help="搜索查询")
    arg_parser.add_argument("--top-n", type=int, default=5, help="返回结果数（默认 5）")
    arg_parser.add_argument("--format", choices=["text", "json"], default="text", help="输出格式（默认 text）")
    arg_parser.add_argument("--stats", action="store_true", help="显示索引统计")
    args = arg_parser.parse_args()

    searcher = HybridSearcher()

    if args.stats:
        s = searcher.stats()
        print(f"集合: {s['collection']}")
        print(f"总 chunk 数: {s['total_chunks']}")
        print(f"磁盘占用: {s['db_disk_mb']} MB")
        return

    if not args.query:
        arg_parser.print_help()
        return

    response = searcher.search(args.query, top_n=args.top_n)

    if args.format == "json":
        print(json.dumps(response.to_json(), ensure_ascii=False, indent=2))
    else:
        print(response.to_text())


if __name__ == "__main__":
    main()
