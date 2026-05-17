# 知识库检索规则

当用户询问产品手册、操作指南、统计表格、内部文档相关内容时，执行以下检索：

## 检索方式

1. **语义搜索**：运行 `python 知识库/search.py "<查询内容>"` 进行向量语义搜索
2. **关键词搜索**：用 Grep 工具在 `知识库/docs/` 目录下搜索 .md 索引文件
3. **合并结果**：综合两路结果，优先展示两者命中的内容，附带页码

## 结果返回格式

每个检索结果必须包含：
- 来源文件（原始 Word/Excel 文件名）
- 页码（P9 或 P9-12）
- 匹配方式（keyword / semantic / both）
- 相关度得分
- 内容片段

## 索引维护

- `python 知识库/ingest.py <file>` — 单个文件入库
- `python 知识库/ingest.py --all` — 批量入库源文件目录
- `python 知识库/ingest.py --stats` — 查看索引状态
- `python 知识库/ingest.py --rebuild` — 重建整个索引
