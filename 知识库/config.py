"""知识库全局配置"""

from pathlib import Path

# ── 目录 ──────────────────────────────────────────
ROOT_DIR = Path(__file__).resolve().parent
SOURCE_DIR = ROOT_DIR / "源文件"
DOCS_DIR = ROOT_DIR / "docs"
VECTOR_DB_DIR = ROOT_DIR / "vector_db"

MANUAL_SOURCE_DIR = SOURCE_DIR / "产品手册"
TABLE_SOURCE_DIR = SOURCE_DIR / "统计表格"
MANUAL_DOCS_DIR = DOCS_DIR / "产品手册"
TABLE_DOCS_DIR = DOCS_DIR / "统计表格"

# ── 模型 ──────────────────────────────────────────
EMBEDDING_MODEL_NAME = "BAAI/bge-large-zh-v1.5"
# 若网络受限，可替换为本地路径
# EMBEDDING_MODEL_NAME = "/path/to/bge-large-zh-v1.5"

# ── 语义切分参数 ──────────────────────────────────
CHUNK_MAX_CHARS = 500       # 单个 chunk 最大字符数（超过则切分）
CHUNK_MIN_CHARS = 80        # 单个 chunk 最小字符数（不足则合并到前一个）
CHUNK_CHAR_OVERLAP = 40     # chunk 间重叠字符数

# ── 向量搜索参数 ──────────────────────────────────
VECTOR_COLLECTION_NAME = "kb_docs_v1"
VECTOR_SEARCH_TOP_K = 10      # 向量搜索候选数
COMBINED_RESULT_TOP_N = 5     # 合并后最终返回数

# ── 自动创建所需目录 ──────────────────────────────
for _d in (MANUAL_SOURCE_DIR, TABLE_SOURCE_DIR, MANUAL_DOCS_DIR, TABLE_DOCS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
