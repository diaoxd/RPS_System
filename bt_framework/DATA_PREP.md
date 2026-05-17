# 回测数据准备清单

## 一、原始数据（必须存在，无法自动生成）

### 1.1 通达信日线导出

| 项目 | 说明 |
|------|------|
| 路径 | `C:\tool\Tdx MPV V1.24++\T0002\export\1day\` |
| 格式 | TXT (GBK编码)，文件名 `SH#600519.txt` / `SZ#000001.txt` / `BJ#920000.txt` |
| 内容 | date, open, high, low, close, volume, amount |
| 生成方式 | 通达信 → 数据导出 → 日线 → 沪深京全部股票 |
| 数量 | ~5,500 个文件 |
| 使用者 | data_loader.py, export_limit_up_box_for_kline.py, export_prot_adj_for_kline.py |

### 1.2 通达信扩展数据（板块/个股RPS + 换手率）

| 扩展号 | 路径 | 内容 | 大小 |
|--------|------|------|------|
| extdata_1~4,9 | `...\T0002\extdata\` | 板块 RPS (5/10/20/60/120) | ~28 MB |
| extdata_5~8,10 | `...\T0002\extdata\` | 个股 RPS (5/10/20/60/120) | ~322 MB |
| extdata_11 | `...\T0002\extdata\` | 换手率 | ~85 MB |

格式：`.idx`（索引）+ `.dat`（数据），通达信二进制格式。  
使用者：Tdx_ext_data_reader.py → SqlServerUtil.py → block_pool.py

### 1.3 通达信板块定义

| 路径 | 内容 |
|------|------|
| `...\T0002\hq_cache\` + `tdxzs3.ini` | 板块列表及成分股 |

使用者：read_tdx_blocks.py → tdx_blocks.db (SQLite)

### 1.4 SQL Server 数据库

| 库名 | 表名 | 内容 |
|------|------|------|
| tdx | board_rps_daily | 板块 RPS，从 extdata 增量导入 |
| tdx | stock_rps_daily | 个股 RPS，从 extdata 增量导入 |
| tdx | sector_stocks_daily | 板块→成分股映射，每日更新 |

连接配置：`project_config.json` → `sqlserver`  
使用者：SqlServerUtil.py (DBHelper), block_pool.py (BlockPoolSelector)

### 1.5 基础配置文件

| 文件 | 路径 | 内容 |
|------|------|------|
| project_config.json | 项目根目录 | 全局配置（路径、定时、数据库连接） |
| stock_code_name_mapping.csv | 项目根目录 | 股票代码→中文名映射 |

---

## 二、中间计算数据（可预计算并缓存）

### 2.1 涨停箱体模型缓存

| 项目 | 说明 |
|------|------|
| 存储位置 | Redis `limit_up_box:{6位代码}` |
| TTL | 24 小时 |
| 内容 | JSON: `{boxes: [...], largest_idx, second_largest_idx, third_largest_idx}` |
| 计算来源 | TDX 1day TXT → limit_up_box.py → find_models() |
| 按需/预计算 | **可按需**（首次请求时计算并缓存，再次命中直接返回） |
| API | `GET /api/limit-up-box/{code}` (web_app.py:5001) |

首次计算单只股票耗时约 0.3~0.5 秒，命中缓存后 < 5ms。

### 2.2 板块RPS轮询缓存

| 路径 | 说明 |
|------|------|
| `cache/block_meta_cache_*.json` | 板块元数据预加载缓存 |
| `cache/report_v01_dynamic_*.json` | RPS 报告动态数据缓存 |

---

## 三、可视化导出数据（Kline-Web 前端）

### 3.1 静态 JS 数据文件（需预先生成）

| 文件 | 大小 | 生成脚本 | 依赖数据 | 加载方式 |
|------|------|----------|----------|----------|
| `prot-adj-data.js` | 15 MB | export_prot_adj_for_kline.py | TDX 1day TXT + moving_stop_profit.py | `<script defer>` |
| `block-rps-data.js` | 7.9 MB | export_block_rps_for_kline.py | SQL Server + extdata RPS | `<script defer>` |
| `turnover-data.js` | 835 KB | export_turnover_for_kline.py | TDX extdata_11 | `<script defer>` |
| `backtest-trades.js` | 426 KB | export_backtest_for_kline.py | 回测 Excel 结果 | `<script defer>` |
| `stock-name-dictionary.js` | 167 KB | 手动维护 | — | `<script defer>` |

### 3.2 动态 API 数据（按需获取，Redis 缓存）

| 数据 | API 端点 | 说明 |
|------|----------|------|
| 涨停箱体 | `GET /api/limit-up-box/{code}` | 改为按需获取，不再预导出静态 JS |

### 3.3 回测结果 Excel（可视化数据源）

| 文件 | 生成脚本 | 内容 |
|------|----------|------|
| `reports/引擎回测_*.xlsx` | run_pullback_box_2025.py (等) | Sheet1: 交易明细, Sheet2: 每日净值 |

回测运行后导出 Excel，再由 export_backtest_for_kline.py 转为前端 JS。

---

## 四、数据就绪检查清单

运行回测前逐项确认：

- [ ] TDX 日线导出目录存在且包含完整股票文件
- [ ] TDX extdata 1~11 号扩展数据文件完整
- [ ] Redis 服务已启动 (`redis-cli ping` → PONG)
- [ ] SQL Server 可连接（board_rps_daily / stock_rps_daily / sector_stocks_daily 有最新数据）
- [ ] project_config.json 中 SQL Server 连接信息正确
- [ ] web_app.py (Flask) 已启动，`/health` 返回 ok
- [ ] kline-web 静态服务器已启动 (端口 8080)

**可视化专用额外检查：**
- [ ] 回测 Excel 已生成
- [ ] export_backtest_for_kline.py 已运行（生成 backtest-trades.js）
- [ ] export_prot_adj_for_kline.py 已运行（生成 prot-adj-data.js）
- [ ] export_block_rps_for_kline.py 已运行（生成 block-rps-data.js）
- [ ] export_turnover_for_kline.py 已运行（生成 turnover-data.js）
