# -*- coding: utf-8 -*-
"""
个股日线数据合并器
==================
将「扩展数据 (RPS + 换手率)」与「前复权导出 (OHLCV + 成交量)」按股票代码 × 日期
合并为每只股票一个 CSV，供回测直接读取。

==== 数据源说明 ====

【数据源 1 - 扩展数据 (extdata)】
    位置: Tdx_ext_data_reader.py → load_all_stock_rps_merged()
    文件: extdata_5~8,10.dat  → RPS120, RPS60, RPS20, RPS10, RPS5
          extdata_11.dat      → turnover_rate (换手率)
    格式: 二进制 .dat + .idx, 每行 12 字节 (date_int, time, float_value)
    返回: DataFrame[code, date, RPS120, RPS60, RPS20, RPS10, RPS5, turnover_rate]

【数据源 2 - 前复权导出 (T0002/export/1day/*.txt)】
    位置: stock_rps_qfq_merge.py → load_qfq_ohlcv_long_from_export_dir()
    文件名: SH#600030.txt / SZ#000001.txt / BJ#920000.txt
    文件内部格式 (GBK 编码):
        行0 — 元数据 (空格分隔: 代码 名称 日线 前复权)
        行1 — 表头   (逗号分隔: 日期,开盘,最高,最低,收盘,成交量,成交额)
        行2+— 数据   (逗号分隔: 日期,开,高,低,收,量,额)
    返回: DataFrame[code6, date, qfq_open, qfq_high, qfq_low, qfq_close,
                   volume, amount, pct_chg, stock_name_qfq]
    注意: pct_chg 由 close 逐日环比计算 (% )，非文件内字段

【合并流程 (多进程版)】
    ┌─ 主进程 ─────────────────────────────────────────────┐
    │ 1. load_extdata()         → RPS 宽表 (全量)           │
    │ 2. attach_merge_keys()    → _c, date_int, 按日期裁剪  │
    │ 3. 存为临时 parquet (供子进程共享)                     │
    │ 4. 将 stock_code 列表拆成 N 组, 启动 N 个子进程        │
    └──────────────────────────────────────────────────────┘
                              │
         ┌────────────────────┼────────────────────┐
         ▼                    ▼                    ▼
    ┌─ 子进程 0 ──┐   ┌─ 子进程 1 ──┐   ┌─ 子进程 2/3 ──┐
    │ 读 parquet   │   │ 读 parquet   │   │      ...       │
    │ 过滤自己代码  │   │ 过滤自己代码  │   │                │
    │ 扫描 QFQ 文件 │   │ 扫描 QFQ 文件 │   │                │
    │ merge        │   │ merge        │   │                │
    │ 写 CSV       │   │ 写 CSV       │   │                │
    └──────────────┘   └──────────────┘   └────────────────┘

【防重复机制】
    股票代码按索引 i % N 分入不同进程, 每个代码只出现在一个进程中。
    由于文件名由 code_to_filename(code) 唯一确定, 不存在两个进程写同一文件的情况。

==== 输出 CSV 规范 ====
    文件命名: SH.600030.csv / SZ.000001.csv / BJ.920000.csv
    列: stock_code, date, open, high, low, close, volume, pct_chg, turnover_rate

==== 用法 ====
    # 增量追加 (默认, 只追加新日期)
    python -m 回测.data.stock_daily_merger

    # 全量重建 2024-01 至今, 4 进程并行
    python -m 回测.data.stock_daily_merger --all --start-date 20240101 --workers 4

    # 直接运行测试
    python 回测/data/stock_daily_merger.py --all --start-date 20240101
"""

from __future__ import annotations

import multiprocessing
import os
import re
import sys
import time
import traceback
from typing import Dict, List, Optional, Set

import numpy as np
import pandas as pd


# ============================================================================
# 路径工具
# ============================================================================

def _project_root() -> str:
    """返回项目根目录 (RPS市场分析系统) 的绝对路径。

    本文件位于: 回测/data/stock_daily_merger.py
    项目根位于: 回测/../ 即上两级目录
    """
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


def _ensure_project_root() -> str:
    """将项目根目录加入 sys.path, 确保能 import 根目录下的模块。"""
    root = _project_root()
    if root not in sys.path:
        sys.path.insert(0, root)
    return root


# ============================================================================
# 市场前缀 / 文件名 (模块级, 供子进程 pickle 使用)
# ============================================================================

def code_to_market(code: str) -> str:
    """6 位股票代码 → 市场前缀。

    规则:
        - 6xxxxx → SH (上证主板 + 科创板 688)
        - 0xxxxx / 3xxxxx → SZ (深证主板 + 创业板)
        - 其余 → BJ (北交所)
    """
    s = str(code).strip().zfill(6)
    if s.startswith("6"):
        return "SH"
    if s.startswith(("0", "3")):
        return "SZ"
    return "BJ"


def code_to_filename(code: str) -> str:
    """6 位代码 → 文件名 (不含 .csv 后缀)。

    Examples:
        '600030' → 'SH.600030'
        '000001' → 'SZ.000001'
        '920000' → 'BJ.920000'
    """
    prefix = code_to_market(code)
    return f"{prefix}.{str(code).strip().zfill(6)}"


# ============================================================================
# 子进程入口 (必须是模块级函数, multiprocessing spawn 需要 pickle)
# ============================================================================

def _worker(
    worker_id: int,
    code_list: List[str],
    tmp_parquet_path: str,
    output_dir: str,
    qfq_export_dir: str,
    incremental: bool,
    verbose: bool,
) -> Dict[str, int]:
    """单个子进程：负责 code_list 中股票的 QFQ 扫描 + merge + CSV 写盘。

    函数签名中的参数都是可 pickle 的基本类型, 避免传递复杂的类实例。

    Args:
        worker_id: 进程编号 0~N-1 (仅用于日志)
        code_list: 本进程负责的 6 位股票代码列表
        tmp_parquet_path: 主进程保存的 extdata 宽表 parquet 路径
        output_dir: CSV 输出目录
        qfq_export_dir: 前复权导出目录
        incremental: 是否增量追加 (True=已有CSV仅追加新日期)
        verbose: 是否打印日志

    Returns:
        {code: 写入行数} 字典, 由主进程汇总
    """
    # ── 子进程需要重新设置 sys.path ──
    _ensure_project_root()

    from RPS_FINAL_06.stock_rps_qfq_merge import (
        load_qfq_ohlcv_long_from_export_dir,
        merge_stock_rps_with_qfq_ohlcv,
    )

    t_start = time.perf_counter()
    code_set = set(code_list)
    n_codes = len(code_list)

    # ── 1. 读取本进程专属的分组 CSV (已由主进程过滤好, 无需再过滤) ──
    left = pd.read_csv(tmp_parquet_path, dtype={"_c": str, "date_int": np.int64})

    if left.empty:
        if verbose:
            print(f"  [Worker-{worker_id}] 无数据, 退出")
        return {}

    target_dates = {int(x) for x in left["date_int"].unique()}

    if verbose:
        print(f"  [Worker-{worker_id}] 负责 {n_codes} 只股票, "
              f"left={len(left)} 行, dates={len(target_dates)} 个交易日")

    # ── 2. 扫描前复权 OHLCV (只扫描本进程负责的代码) ──
    t_qfq = time.perf_counter()
    qfq = load_qfq_ohlcv_long_from_export_dir(
        qfq_export_dir, code_set, target_dates, code_to_name=None
    )
    t_qfq_elapsed = time.perf_counter() - t_qfq

    # ── 3. merge ──
    t_merge = time.perf_counter()
    merged = merge_stock_rps_with_qfq_ohlcv(left, qfq, how="left")
    t_merge_elapsed = time.perf_counter() - t_merge

    # ── 4. build_output ──
    out = pd.DataFrame()
    out["stock_code"] = merged["_c"].astype(str).str.zfill(6)
    out["date"] = pd.to_datetime(
        merged["date_int"].astype(str), format="%Y%m%d"
    ).dt.date

    _ohlcv_map = {
        "qfq_open": "open", "qfq_high": "high",
        "qfq_low": "low", "qfq_close": "close",
    }
    for src, dst in _ohlcv_map.items():
        out[dst] = (
            pd.to_numeric(merged[src], errors="coerce").round(4)
            if src in merged.columns else None
        )

    out["volume"] = (
        pd.to_numeric(merged["volume"], errors="coerce")
        if "volume" in merged.columns else None
    )
    out["pct_chg"] = (
        pd.to_numeric(merged["pct_chg"], errors="coerce").round(2)
        if "pct_chg" in merged.columns else None
    )
    out["turnover_rate"] = (
        pd.to_numeric(merged["turnover_rate"], errors="coerce").round(4)
        if "turnover_rate" in merged.columns else None
    )
    # market 辅助列用于分文件
    out["market"] = out["stock_code"].apply(code_to_market)

    out = (
        out.sort_values(["stock_code", "date"])
        .drop_duplicates(subset=["stock_code", "date"], keep="last")
        .reset_index(drop=True)
    )

    # ── 5. 按股票存 CSV ──
    save_cols = [c for c in out.columns if c != "market"]
    stats: Dict[str, int] = {}

    for code in code_list:
        sub = out.loc[out["stock_code"] == code, save_cols]
        if sub.empty:
            continue

        filename = f"{code_to_filename(code)}.csv"
        csv_path = os.path.join(output_dir, filename)

        if incremental and os.path.isfile(csv_path):
            # 增量：读取已有日期, 只追加新行
            try:
                existing = pd.read_csv(csv_path, usecols=["date"], dtype={"date": str})
                existing_dates = set(existing["date"].dropna().tolist())
            except Exception:
                existing_dates = set()
            new_rows = sub[~sub["date"].astype(str).isin(existing_dates)]
            if len(new_rows) == 0:
                continue
            new_rows.to_csv(csv_path, mode="a", header=False, index=False)
            stats[code] = len(new_rows)
        else:
            sub.to_csv(csv_path, index=False)
            stats[code] = len(sub)

    t_total = time.perf_counter() - t_start
    total_rows = sum(stats.values())
    if verbose:
        print(f"  [Worker-{worker_id}] 完成: {len(stats)} 个文件, {total_rows} 行, "
              f"QFQ={t_qfq_elapsed:.1f}s merge={t_merge_elapsed:.1f}s 总计={t_total:.1f}s")

    return stats


# ============================================================================
# 合并器主类 (主进程)
# ============================================================================

class StockDailyMerger:
    """个股日线数据合并器。

    职责: 将扩展数据 (extdata) 与前复权导出 (QFQ) 合并, 输出按股拆分的 CSV。

    设计原则:
        - 不重写数据读取逻辑, 全部委托给已有模块
        - 本类只做: 编排流程 → 列重命名 → 按股存盘
        - 多进程并行: 主进程加载 extdata, 子进程并行扫描 QFQ + 写 CSV
    """

    def __init__(
        self,
        extdata_dir: Optional[str] = None,
        qfq_export_dir: Optional[str] = None,
        output_dir: Optional[str] = None,
        start_date: Optional[str] = None,
        verbose: bool = True,
    ):
        """初始化合并器。

        Args:
            extdata_dir: 扩展数据目录, 默认从 Tdx_ext_data_reader 读取
            qfq_export_dir: 前复权导出目录, 默认从 project_config.json 读取
            output_dir: CSV 输出目录, 默认 回测/data/stock_daily/
            start_date: 起始日期 (YYYYMMDD 或 YYYY-MM-DD), 只保留此日期之后的数据
            verbose: 是否打印进度日志
        """
        _ensure_project_root()

        from Tdx_ext_data_reader import DEFAULT_EXTDATA_DIR
        self.extdata_dir = extdata_dir or DEFAULT_EXTDATA_DIR

        self.qfq_export_dir = qfq_export_dir or self._resolve_qfq_dir()

        if output_dir is None:
            output_dir = os.path.join(_project_root(), "回测", "data", "stock_daily")
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)

        # 解析起始日期
        self.start_date_int: Optional[int] = None
        if start_date:
            s = str(start_date).strip().replace("-", "").replace("/", "")
            if len(s) == 8 and s.isdigit():
                self.start_date_int = int(s)

        self.verbose = verbose

        # 懒加载
        self._normalize_fn = None

    # ==================================================================
    # 静态工具
    # ==================================================================

    @staticmethod
    def code_to_market(code: str) -> str:
        """委托到模块级函数。"""
        return code_to_market(code)

    @staticmethod
    def code_to_filename(code: str) -> str:
        """委托到模块级函数。"""
        return code_to_filename(code)

    # ==================================================================
    # 内部辅助
    # ==================================================================

    def _log(self, msg: str) -> None:
        if self.verbose:
            print(msg, flush=True)

    @staticmethod
    def _resolve_qfq_dir() -> str:
        try:
            from project_config import get_cfg, load_project_config
            cfg = load_project_config()
            return get_cfg(
                cfg, "paths", "tdx_day_export_dir",
                default=r"C:\tool\Tdx MPV V1.24++\T0002\export\1day",
            )
        except Exception:
            return r"C:\tool\Tdx MPV V1.24++\T0002\export\1day"

    def _get_normalize_fn(self):
        if self._normalize_fn is None:
            from Tdx_ext_data_reader import normalize_extdata_code_for_merge
            self._normalize_fn = normalize_extdata_code_for_merge
        return self._normalize_fn

    # ==================================================================
    # 步骤 1/4: 加载扩展数据
    # ==================================================================

    def load_extdata(self) -> pd.DataFrame:
        """加载个股扩展数据宽表 (RPS + 换手率)。

        调用已有函数 Tdx_ext_data_reader.load_all_stock_rps_merged(),
        不重写二进制读取逻辑。
        """
        t0 = time.perf_counter()

        from Tdx_ext_data_reader import load_all_stock_rps_merged

        merged = load_all_stock_rps_merged(base_dir=self.extdata_dir, scale_0_100=True)
        if merged is None or merged.empty:
            raise RuntimeError("扩展数据为空, 请检查 extdata 目录")

        n_codes = merged["code"].nunique()
        d_min, d_max = merged["date"].min(), merged["date"].max()
        has_turnover = "turnover_rate" in merged.columns
        n_turnover = merged["turnover_rate"].notna().sum() if has_turnover else 0

        self._log(
            f"[1/4] 扩展数据加载完成\n"
            f"      行数: {len(merged):,}  股票数: {n_codes:,}\n"
            f"      日期范围: {d_min} ~ {d_max}\n"
            f"      换手率列: {'有' if has_turnover else '无'} (非空行数: {n_turnover:,})\n"
            f"      耗时: {time.perf_counter() - t0:.1f}s"
        )
        return merged

    # ==================================================================
    # 步骤 2/4: 附加合并键 + 日期裁剪
    # ==================================================================

    def attach_merge_keys(self, rps_merged: pd.DataFrame) -> pd.DataFrame:
        """为 RPS 宽表附加 _c + date_int 键, 并按起始日期裁剪。

        先调用 stock_rps_qfq_merge.attach_merge_keys_on_stock_rps_merged()
        完成 code 规范化、去重, 再用足够大的 max_days 保留近期数据,
        最后按 start_date_int 做精确过滤。

        注意: max_days 设得足够大以保证覆盖 start_date 之后的全部交易日。
              当前设 max_days=2500 (约10年), 避免因参数过小而截断 2024-01 之后的数据。
        """
        from RPS_FINAL_06.stock_rps_qfq_merge import (
            attach_merge_keys_on_stock_rps_merged,
        )

        normalize = self._get_normalize_fn()
        # 用一个很大的 max_days 保证不会意外裁剪, 精确过滤由下面的 start_date 完成
        max_days_safe = 2500
        left = attach_merge_keys_on_stock_rps_merged(
            rps_merged, normalize, max_days=max_days_safe
        )

        # ── 按起始日期精确过滤 ──
        if self.start_date_int is not None:
            before = len(left)
            left = left[left["date_int"] >= self.start_date_int]
            after = len(left)
            if before > after:
                self._log(f"      起始日期过滤 ({self.start_date_int}): {before:,} → {after:,} 行")

        if left.empty:
            raise RuntimeError("merge keys 裁剪后为空")

        self._log(
            f"[2/4] 附加合并键完成\n"
            f"      行数: {len(left):,}  股票数: {left['_c'].nunique():,}"
            f"  交易日数: {left['date_int'].nunique()}"
        )
        return left

    # ==================================================================
    # 步骤 3~4: 多进程并行 QFQ + merge + 写盘
    # ==================================================================

    def run_parallel(
        self, n_workers: int = 8, incremental: bool = True
    ) -> pd.DataFrame:
        """多进程并行执行：主进程准备 extdata，子进程并行扫描 QFQ + 写 CSV。

        防重复设计:
            - 所有股票代码按索引 i % n_workers 分入不同进程
            - 每个代码只在一个进程中处理, 其 CSV 文件只被一个进程写入
            - 不存在两个进程写同一个文件的可能

        Args:
            n_workers: 并行进程数 (默认 4)
            incremental: True=已有CSV仅追加新日期, False=全量覆写

        Returns:
            空的 DataFrame (子进程各自写盘, 主进程不汇总大表)
        """
        t_all = time.perf_counter()

        # ── 打印配置 ──
        self._log("=" * 60)
        self._log("RPS 个股日线合并器 (多进程版)")
        self._log(f"  扩展数据目录 : {self.extdata_dir}")
        self._log(f"  前复权导出   : {self.qfq_export_dir}")
        self._log(f"  输出目录     : {self.output_dir}")
        self._log(f"  起始日期     : {self.start_date_int or '不限制'}")
        self._log(f"  并行进程数   : {n_workers}")
        self._log(f"  增量模式     : {'开' if incremental else '关 (全量覆写)'}")
        self._log("=" * 60)

        # ── [1/4] 加载扩展数据 (主进程, 只做一次) ──
        self._log("")
        rps_merged = self.load_extdata()

        # ── [2/4] 附加合并键 + 日期裁剪 (主进程) ──
        left = self.attach_merge_keys(rps_merged)
        del rps_merged  # 释放内存

        # ── 获取所有代码列表, 按索引分组 ──
        all_codes = sorted(left["_c"].unique().tolist())
        total_codes = len(all_codes)
        code_groups: List[List[str]] = [[] for _ in range(n_workers)]
        for i, code in enumerate(all_codes):
            code_groups[i % n_workers].append(code)

        for wid in range(n_workers):
            self._log(f"  Worker-{wid}: {len(code_groups[wid])} 只股票")

        # ── 将 extdata 宽表按组拆分为 N 个临时 CSV (每个子进程只读自己的) ──
        tmp_csvs: List[str] = []
        self._log(f"\n  保存 {n_workers} 个分组临时 extdata CSV ...")
        for wid in range(n_workers):
            chunk = left[left["_c"].isin(code_groups[wid])]
            tmp_csv = os.path.join(self.output_dir, f"_tmp_extdata_{wid}.csv")
            chunk.to_csv(tmp_csv, index=False)
            tmp_csvs.append(tmp_csv)
            self._log(f"    Worker-{wid}: {len(chunk):,} 行 → {os.path.basename(tmp_csv)}")
        del left  # 释放内存

        # ── [3~4/4] 启动子进程并行处理 ──
        self._log(f"\n  启动 {n_workers} 个子进程并行扫描 QFQ + merge + 写盘...")
        t_workers = time.perf_counter()

        # 使用 spawn context (Windows 兼容)
        ctx = multiprocessing.get_context("spawn")
        processes = []
        for wid in range(n_workers):
            p = ctx.Process(
                target=_worker,
                kwargs={
                    "worker_id": wid,
                    "code_list": code_groups[wid],
                    "tmp_parquet_path": tmp_csvs[wid],
                    "output_dir": self.output_dir,
                    "qfq_export_dir": self.qfq_export_dir,
                    "incremental": incremental,
                    "verbose": self.verbose,
                },
            )
            p.start()
            processes.append(p)

        # 等待全部子进程完成
        for p in processes:
            p.join()

        t_workers_elapsed = time.perf_counter() - t_workers

        # ── 检查子进程退出状态 ──
        failed = [wid for wid, p in enumerate(processes) if p.exitcode != 0]
        if failed:
            self._log(f"  ⚠ 以下 Worker 异常退出: {failed}")

        # ── 清理临时文件 ──
        for tmp_csv in tmp_csvs:
            try:
                os.remove(tmp_csv)
            except OSError:
                pass

        # ── 汇总 ──
        self._log("")
        self._log("=" * 60)
        self._log(
            f"合并完成\n"
            f"  股票总数     : {total_codes}\n"
            f"  子进程耗时   : {t_workers_elapsed:.1f}s (并行)\n"
            f"  总耗时       : {time.perf_counter() - t_all:.1f}s"
        )
        if failed:
            self._log(f"  ⚠ 失败 Worker: {failed}")
        self._log("=" * 60)

        return pd.DataFrame()  # 子进程各自写盘, 不返回大表

    # ==================================================================
    # 单进程入口 (保留, 用于调试或小批量场景)
    # ==================================================================

    def run(self, incremental: bool = True) -> pd.DataFrame:
        """单进程执行 (保留用于调试)。

        如需全量生产, 推荐使用 run_parallel()。
        """
        t_all = time.perf_counter()

        self._log("=" * 60)
        self._log("RPS 个股日线合并器 (单进程版)")
        self._log(f"  扩展数据目录 : {self.extdata_dir}")
        self._log(f"  前复权导出   : {self.qfq_export_dir}")
        self._log(f"  输出目录     : {self.output_dir}")
        self._log(f"  起始日期     : {self.start_date_int or '不限制'}")
        self._log("=" * 60)

        from RPS_FINAL_06.stock_rps_qfq_merge import (
            load_qfq_ohlcv_long_from_export_dir,
            merge_stock_rps_with_qfq_ohlcv,
        )

        # [1] 扩展数据
        rps_merged = self.load_extdata()

        # [2] 合并键
        left = self.attach_merge_keys(rps_merged)
        target_codes = set(left["_c"].unique().tolist())
        target_dates = {int(x) for x in left["date_int"].unique()}
        self._log(f"  → QFQ 扫描: {len(target_codes)} 只股票, {len(target_dates)} 个交易日")

        # [3] QFQ
        qfq = load_qfq_ohlcv_long_from_export_dir(
            self.qfq_export_dir, target_codes, target_dates, code_to_name=None
        )

        # [4] merge + 输出
        merged = merge_stock_rps_with_qfq_ohlcv(left, qfq, how="left")
        out = self._build_output_df(merged)

        # 写盘
        t_save = time.perf_counter()
        stats = self._save_per_stock(out, incremental=incremental)

        total_written = sum(v for v in stats.values() if v > 0)
        n_files = sum(1 for v in stats.values() if v > 0)

        self._log("")
        self._log("=" * 60)
        self._log(
            f"合并完成\n"
            f"  总行数       : {len(out):,}\n"
            f"  股票数       : {out['stock_code'].nunique():,}\n"
            f"  本次写入     : {total_written:,} 行\n"
            f"  更新文件数   : {n_files}\n"
            f"  保存耗时     : {time.perf_counter() - t_save:.1f}s\n"
            f"  总耗时       : {time.perf_counter() - t_all:.1f}s"
        )
        self._log("=" * 60)
        return out

    # ==================================================================
    # 输出整形 (单进程用, 多进程在 _worker 中内联)
    # ==================================================================

    def _build_output_df(self, merged: pd.DataFrame) -> pd.DataFrame:
        """merge 后的大表 → 目标输出格式。"""
        out = pd.DataFrame()
        out["stock_code"] = merged["_c"].astype(str).str.zfill(6)
        out["date"] = pd.to_datetime(
            merged["date_int"].astype(str), format="%Y%m%d"
        ).dt.date

        _ohlcv_map = {
            "qfq_open": "open", "qfq_high": "high",
            "qfq_low": "low", "qfq_close": "close",
        }
        for src, dst in _ohlcv_map.items():
            out[dst] = (
                pd.to_numeric(merged[src], errors="coerce").round(4)
                if src in merged.columns else None
            )

        out["volume"] = (
            pd.to_numeric(merged["volume"], errors="coerce")
            if "volume" in merged.columns else None
        )
        out["pct_chg"] = (
            pd.to_numeric(merged["pct_chg"], errors="coerce").round(2)
            if "pct_chg" in merged.columns else None
        )
        out["turnover_rate"] = (
            pd.to_numeric(merged["turnover_rate"], errors="coerce").round(4)
            if "turnover_rate" in merged.columns else None
        )
        out["market"] = out["stock_code"].apply(self.code_to_market)

        out = (
            out.sort_values(["stock_code", "date"])
            .drop_duplicates(subset=["stock_code", "date"], keep="last")
            .reset_index(drop=True)
        )
        return out

    def _save_per_stock(
        self, out: pd.DataFrame, incremental: bool = True
    ) -> Dict[str, int]:
        """按股票拆分存 CSV (单进程用)。"""
        save_cols = [c for c in out.columns if c != "market"]
        stats: Dict[str, int] = {}
        codes = sorted(out["stock_code"].unique())

        for i, code in enumerate(codes):
            sub = out.loc[out["stock_code"] == code, save_cols]
            filename = f"{self.code_to_filename(code)}.csv"
            csv_path = os.path.join(self.output_dir, filename)

            if incremental and os.path.isfile(csv_path):
                try:
                    existing = pd.read_csv(csv_path, usecols=["date"], dtype={"date": str})
                    existing_dates = set(existing["date"].dropna().tolist())
                except Exception:
                    existing_dates = set()
                new_rows = sub[~sub["date"].astype(str).isin(existing_dates)]
                if len(new_rows) == 0:
                    continue
                new_rows.to_csv(csv_path, mode="a", header=False, index=False)
                stats[code] = len(new_rows)
            else:
                sub.to_csv(csv_path, index=False)
                stats[code] = len(sub)

            if self.verbose and ((i + 1) % 200 == 0 or i < 3):
                action = "追加" if (incremental and os.path.isfile(csv_path)) else "写入"
                self._log(f"  [{i + 1}/{len(codes)}] {filename}  {action} {stats[code]} 行")

        return stats


# ============================================================================
# main 函数: 命令行入口 + 直接测试
# ============================================================================

def main():
    """StockDailyMerger 命令行入口。

    用法示例:
        # 全量重建 2024-01 至今, 4 进程并行
        python 回测/data/stock_daily_merger.py --all --start-date 20240101 --workers 4

        # 增量追加昨天数据 (默认, 单进程)
        python 回测/data/stock_daily_merger.py --start-date 20240101

        # 使用默认起始日期 20240101
        python 回测/data/stock_daily_merger.py --all
    """
    import argparse

    parser = argparse.ArgumentParser(
        description="RPS 个股日线合并器 — 扩展数据 + 前复权 → 单股 CSV"
    )
    parser.add_argument(
        "--all", action="store_true",
        help="全量覆写所有 CSV (默认增量追加)",
    )
    parser.add_argument(
        "--start-date", type=str, default="20240101",
        help="起始日期 YYYYMMDD (默认 20240101)",
    )
    parser.add_argument(
        "--workers", type=int, default=8,
        help="并行进程数 (默认 8, 多进程版)",
    )
    parser.add_argument(
        "--single", action="store_true",
        help="使用单进程模式 (调试用, 默认多进程)",
    )
    parser.add_argument(
        "-o", "--output-dir", type=str, default=None,
        help="输出目录 (默认 回测/data/stock_daily/)",
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true",
        help="减少日志输出",
    )
    args = parser.parse_args()

    # 创建合并器实例
    merger = StockDailyMerger(
        output_dir=args.output_dir,
        start_date=args.start_date,
        verbose=not args.quiet,
    )

    incremental = not args.all

    if args.single or args.workers <= 1:
        # 单进程模式
        merger.run(incremental=incremental)
    else:
        # 多进程模式
        merger.run_parallel(n_workers=args.workers, incremental=incremental)


if __name__ == "__main__":
    # Windows 下 multiprocessing spawn 需要 __main__ 保护
    multiprocessing.freeze_support()
    main()
