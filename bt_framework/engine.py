# -*- coding: utf-8 -*-
"""
回测引擎 —— 风控 + 交易执行 + 统计输出。
"""

import os
import sys
from dataclasses import dataclass, field
from typing import List, Optional

import pandas as pd

from .data_loader import load_all_stock_data, _POOL_SNAPSHOT_PATH


def _sell_pct_of_original(pos, target_pct):
    """将"原始仓位的 target_pct%" 转换为 _sell() 的 sell_pct 参数。"""
    original = pos.get("original_shares", pos["shares"])
    if original <= 0 or pos["shares"] <= 0:
        return 1.0
    pct = target_pct * original / pos["shares"]
    return min(pct, 1.0)


def _get_prev_row(signals_df, current_date):
    """获取 signal DataFrame 中当前日期之前最近一个交易日的行。"""
    prev_dates = signals_df.index[signals_df.index < current_date]
    if len(prev_dates) == 0:
        return None
    return signals_df.loc[prev_dates[-1]]


def _compute_single_stock(args):
    """
    多进程 worker：对单只股票执行策略计算。
    参数: (code, df_dict, strategy)
    返回: (code, df_out)
    """
    code, df_dict, strategy = args

    # Windows spawn 模式下需恢复项目路径
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _PROJECT_ROOT not in sys.path:
        sys.path.insert(0, _PROJECT_ROOT)

    df = pd.DataFrame(df_dict)
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
        df.set_index("date", inplace=True)

    df_out = strategy.compute(df.copy())
    return code, df_out


# ============================================================
# 数据结构
# ============================================================
@dataclass
class TradeRecord:
    """一笔交易的记录（买入或卖出）"""

    date: str
    code: str
    action: str  # 'buy' | 'sell'
    price: float
    shares: int
    amount: float
    commission: float
    pnl: float = 0.0  # 卖出时的净利润
    hold_days: int = 0  # 卖出时的持仓天数
    reason: str = "signal"  # 买入原因或卖出原因
    reason_detail: any = None  # 买入原因详解（dict）或卖出原因说明（str）


@dataclass
class BacktestResult:
    """回测结果"""

    start_cash: float
    end_value: float
    total_return_pct: float
    annual_return_pct: float
    win_rate: float
    total_trades: int
    max_drawdown_pct: float
    max_drawdown_days: int
    total_commission: float
    trades: List[TradeRecord] = field(default_factory=list)
    daily_equity: list = field(default_factory=list)

    def __str__(self):
        lines = [
            f"\n{'=' * 42}",
            f"  回测结果",
            f"{'=' * 42}",
            f"  初始资金:     {self.start_cash:>12,.2f}",
            f"  期末总资产:   {self.end_value:>12,.2f}",
            f"  总收益率:     {self.total_return_pct:>11.2f}%",
            f"  年化收益率:   {self.annual_return_pct:>11.2f}%",
            f"  总交易次数:   {self.total_trades:>12}",
            f"  胜率:         {self.win_rate:>11.2f}%",
            f"  最大回撤:     {self.max_drawdown_pct:>11.2f}%",
            f"  回撤天数:     {self.max_drawdown_days:>12}",
            f"  总手续费:     {self.total_commission:>12,.2f}",
            f"{'=' * 42}",
        ]
        return "\n".join(lines)


# ============================================================
# 回测引擎
# ============================================================
# 回测引擎：加载数据→策略计算信号→逐日模拟交易（含风控止损止盈）→输出结果
class BacktestEngine:
    """回测引擎"""

    def __init__(self, verbose=True, n_jobs=1, log_file=None):
        # ----- 用户配置 -----
        self.stock_codes = []
        self.strategy = None
        self.block_pool = None  # BlockPoolSelector 实例（动态股票池）
        self.tdx_dir = r"C:\tool\Tdx MPV V1.24++\T0002\export\1day"
        self._date_start = None  # 回测起始日期（可选）
        self._date_end = None    # 回测结束日期（可选）
        self._verbose = verbose
        self._n_jobs = n_jobs    # 多进程并行数（1=单进程）
        self._log_file = log_file  # 进度日志文件路径
        self._pool_lookback_days = 0  # 买入池回溯天数（0=仅当天）

        # ----- 资金 & 风控参数 -----
        self.risk = {
            "cash": 1_000_000,  # 初始资金
            "max_per_stock": 0.1,  # 单只股票最大仓位（占总资产比例）
            "fixed_per_stock": None,  # 单只股票固定金额（设为数值时覆盖max_per_stock）
            "commission": 0.001,  # 手续费率
            "trailing_stop": None,  # 移动止损（从最高点回落 %）
            "stop_loss": None,  # 固定止损（亏损 %）
            "take_profit": None,  # 固定止盈（盈利 %）
            "profit_protection": False,  # 分层利润保护（基于PROT_ADJ）
            "v4_conditional_sell": False,  # V4: 盈利→PROT_ADJ, 亏损→-10%止损
        }

        # ----- 运行时状态 -----
        self.data = {}  # {code: DataFrame} 原始日线
        self.signals = {}  # {code: DataFrame} 含 signal, price 列
        self.cash = 0.0
        self.positions = {}  # {code: {shares, avg_cost, high_water, buy_date}}
        self.trades: List[TradeRecord] = []
        self.daily_equity = []  # [(date, total_equity)]
        self._risk_trade_count = 0  # 风控触发的卖出次数（用于胜率排除）

    # ---- 配置接口 ----

    def add_stocks(self, codes):
        """指定要回测的股票代码列表"""
        self.stock_codes = list(codes)
        return self

    def set_strategy(self, strategy):
        """设置策略实例"""
        self.strategy = strategy
        return self

    def set_cash(self, cash: float):
        self.risk["cash"] = cash
        return self

    def set_commission(self, rate: float):
        self.risk["commission"] = rate
        return self

    def set_max_per_stock(self, pct: float):
        """单只股票最大仓位，如 0.1 = 10%"""
        self.risk["max_per_stock"] = pct
        return self

    def set_fixed_per_stock(self, amount: float):
        """单只股票固定买入金额（设为0或None则恢复百分比模式）"""
        self.risk["fixed_per_stock"] = amount if amount > 0 else None
        return self

    def set_trailing_stop(self, pct: float):
        """移动止损，如 0.08 = 从最高点回落 8% 卖出"""
        self.risk["trailing_stop"] = pct
        return self

    def set_stop_loss(self, pct: float):
        """固定止损，如 0.07 = 亏损 7% 卖出"""
        self.risk["stop_loss"] = pct
        return self

    def set_take_profit(self, pct: float):
        """固定止盈，如 0.15 = 盈利 15% 卖出"""
        self.risk["take_profit"] = pct
        return self

    def set_profit_protection(self, enable=True):
        """启用分层利润保护（需策略输出 prot_adj 列）"""
        self.risk["profit_protection"] = enable
        return self

    def set_v4_conditional_sell(self, enable=True):
        """V4条件卖出：盈利时用PROT_ADJ信号，亏损时用-10%止损"""
        self.risk["v4_conditional_sell"] = enable
        return self

    def set_position_mgmt(self, enable=True):
        """启用分层仓位管理（替代传统止损/止盈）"""
        self.risk["position_mgmt"] = enable
        return self

    def set_block_pool(self, block_pool, tags=None, lookback_days=0):
        """设置动态板块池过滤器。tags 如 ['核心', '新兴', '趋势']。
        lookback_days: 买入池回溯天数，0=仅当天，15=近15天曾入池的股票也可买"""
        self.block_pool = block_pool
        self._pool_tags = tags
        self._pool_lookback_days = lookback_days
        return self

    def set_date_range(self, start=None, end=None):
        """限制回测日期范围，start/end 为 'YYYY-MM-DD' 或 datetime"""
        self._date_start = pd.Timestamp(start) if start else None
        self._date_end = pd.Timestamp(end) if end else None
        return self

    def set_tdx_dir(self, path: str):
        self.tdx_dir = path
        return self

    # ---- 运行回测 ----

    def run(self):
        """执行回测"""
        import time

        if not self.strategy:
            raise ValueError("请先通过 set_strategy() 设置策略")

        if self._verbose:
            print(f"\n策略: {self.strategy.name}")
            print(f"参数: {self.strategy.params}\n")

        timings = {}

        # 1. 加载数据（池快照 + 日线，只加载池内出现过的股票）
        self._log_progress("[阶段] 开始加载数据(快照+日线)...")
        t0 = time.time()
        self._load_data()
        timings["1.数据加载(快照+日线)"] = time.time() - t0

        # 2. 并行计算所有候选股票的信号（只算池内股票，8进程）
        self._log_progress(f"[阶段] 开始信号计算(并行{self._n_jobs}进程)...")
        t0 = time.time()
        self._compute_signals()
        timings["2.信号计算(并行)"] = time.time() - t0

        # 3. 逐日回测（池查询用快照，买卖只检查池内+持仓）
        self._log_progress("[阶段] 开始逐日回测...")
        t0 = time.time()
        self._run_loop()
        timings["3.逐日回测"] = time.time() - t0

        # 4. 构建结果
        t0 = time.time()
        result = self._build_result()
        timings["4.结果构建"] = time.time() - t0

        if self._verbose:
            print(f"\n{'=' * 42}")
            print("  各阶段耗时统计")
            print(f"{'=' * 42}")
            total = 0
            for phase, sec in timings.items():
                print(f"  {phase}: {sec:.1f}s")
                total += sec
            print(f"  {'─' * 30}")
            print(f"  总耗时: {total:.1f}s")

        return result

    def _load_data(self):
        """加载池快照 + 日线数据（只加载池内出现过的股票）"""
        import pickle

        # 如果 stock_codes 已预设（如单股测试），跳过池发现，直接加载
        if self.stock_codes:
            self._pool_snapshots = None
            print(f"  预设股票: {len(self.stock_codes)} 只")
            print("加载股票数据...")
            self.data = load_all_stock_data(
                self.stock_codes, self.tdx_dir, verbose=self._verbose,
                n_jobs=self._n_jobs
            )
            if not self.data:
                raise RuntimeError("没有成功加载任何股票数据")
            # rps_signal 标注在无池快照时全为 1（所有日期都允许买入）
            for code, df in self.data.items():
                df["rps_signal"] = 1
            return

        # 加载预计算的池快照
        if os.path.exists(_POOL_SNAPSHOT_PATH):
            print(f"加载池快照 ({os.path.getsize(_POOL_SNAPSHOT_PATH)/1024/1024:.0f} MB)...")
            with open(_POOL_SNAPSHOT_PATH, "rb") as f:
                self._pool_snapshots = pickle.load(f)

            # 从快照提取候选股票（回测区间内去重）
            all_stocks = set()
            for date_str, stocks in self._pool_snapshots.items():
                date = pd.Timestamp(date_str)
                if self._date_start and date < self._date_start:
                    continue
                if self._date_end and date > self._date_end:
                    continue
                all_stocks.update(stocks)
            self.stock_codes = sorted(all_stocks)
            print(f"  候选股票: {len(self.stock_codes)} 只 (池快照)")
        elif self.block_pool is not None:
            # fallback: 逐日查DB
            print("收集动态池候选股票...")
            all_stocks = set()
            for date in self.block_pool.get_all_dates():
                if self._date_start and date < self._date_start:
                    continue
                if self._date_end and date > self._date_end:
                    continue
                stocks = self.block_pool.get_pool_stocks(date, self._pool_tags)
                all_stocks.update(stocks)
            self.stock_codes = sorted(all_stocks)
            print(f"  候选股票: {len(self.stock_codes)} 只 (DB查询)")
        else:
            self._pool_snapshots = None

        print("加载股票数据...")
        self.data = load_all_stock_data(
            self.stock_codes, self.tdx_dir, verbose=self._verbose,
            n_jobs=self._n_jobs
        )
        if not self.data:
            raise RuntimeError("没有成功加载任何股票数据")

        # 为每只股票的DataFrame标注rps_signal列（当天是否在板块池内）
        if self._pool_snapshots:
            print("标注rps_signal...")
            snapshots = self._pool_snapshots
            for code, df in self.data.items():
                code_dates = set()
                for date_str, stocks in snapshots.items():
                    if code in stocks:
                        code_dates.add(date_str)
                df["rps_signal"] = 0
                for idx in df.index:
                    date_str = idx.strftime("%Y%m%d") if hasattr(idx, "strftime") else str(idx)[:10].replace("-", "")
                    if date_str in code_dates:
                        df.loc[idx, "rps_signal"] = 1

    def _compute_signals(self):
        """对每只股票调用策略的 compute()，支持多进程并行"""
        if self._verbose:
            print(f"\n策略计算信号...  (并行进程: {self._n_jobs})")

        if self._n_jobs > 1:
            self._compute_signals_parallel()
        else:
            self._compute_signals_sequential()

        if self._verbose:
            total_signals = sum(
                (df["signal"] != 0).sum() for df in self.signals.values()
            )
            print(f"  [OK] 共 {len(self.signals)} 只股票, {total_signals} 条信号")

    def _log_progress(self, msg):
        """写进度日志（stdout + 可选的日志文件）"""
        from datetime import datetime
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        print(line)
        if self._log_file:
            with open(self._log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def _compute_signals_sequential(self):
        """单进程顺序计算（带日志）"""
        total = len(self.data)
        for i, (code, df) in enumerate(self.data.items()):
            try:
                df_out = self.strategy.compute(df.copy())
                self._validate_and_store(code, df_out)
            except Exception:
                pass
            if (i + 1) % 100 == 0:
                self._log_progress(f"[信号] {i+1}/{total} ({(i+1)/total*100:.0f}%)")

    def _compute_signals_parallel(self):
        """多进程并行计算（分批提交，避免内存溢出）"""
        from concurrent.futures import ProcessPoolExecutor, as_completed

        tasks = []
        for code, df in self.data.items():
            df_dict = df.reset_index().to_dict("list")
            tasks.append((code, df_dict, self.strategy))

        total = len(tasks)
        done = 0
        last_log = 0
        BATCH = 500  # 每批500只，避免一次提交过多任务

        with ProcessPoolExecutor(max_workers=self._n_jobs) as executor:
            for batch_start in range(0, total, BATCH):
                batch = tasks[batch_start:batch_start + BATCH]
                futures = {executor.submit(_compute_single_stock, t): t[0] for t in batch}

                for future in as_completed(futures):
                    code = futures[future]
                    try:
                        code_out, df_out = future.result()
                        self._validate_and_store(code_out, df_out)
                    except Exception:
                        pass  # 单只失败不影响整体
                    done += 1
                    if done - last_log >= 100:
                        self._log_progress(f"[信号] {done}/{total} ({done/total*100:.0f}%)")
                        last_log = done

    def _validate_and_store(self, code, df_out):
        """验证策略输出并存储"""
        required = {"signal", "price"}
        missing = required - set(df_out.columns)
        if missing:
            raise ValueError(
                f"策略 compute() 返回缺少列: {missing} (股票: {code})"
            )
        self.signals[code] = df_out

    def _run_loop(self):
        """逐日回测主循环 —— 用池快照代替DB查询，只遍历池内+持仓"""
        # 收集所有日期并排序（从信号数据）
        all_dates = sorted(
            set().union(*[set(df.index) for df in self.signals.values()])
        )
        if not all_dates:
            raise RuntimeError("信号数据为空，无法回测")

        if self._date_start:
            all_dates = [d for d in all_dates if d >= self._date_start]
        if self._date_end:
            all_dates = [d for d in all_dates if d <= self._date_end]
        if not all_dates:
            raise RuntimeError("指定日期范围内无交易日")

        self.cash = self.risk["cash"]
        self.positions = {}
        self.trades = []
        self.daily_equity = []
        self._risk_trade_count = 0

        # 快照字典：date_str → set(stock_codes)
        snapshots = getattr(self, "_pool_snapshots", None)

        if self._verbose:
            print(f"\n开始回测...  ({all_dates[0].date()} ~ {all_dates[-1].date()})")
            print(f"初始资金: {self.cash:,.2f}")
            print(f"信号股票: {len(self.signals)} 只")
            print(f"池快照:   {'有' if snapshots else '无(查DB)'}")

        bar_interval = 20  # 每20个交易日打一次进度

        for t, date in enumerate(all_dates):
            # ---- 第0遍：池内股票（快照或DB查询，支持回溯N天） ----
            date_str = date.strftime("%Y%m%d")
            pool_stocks_today = None
            lookback = getattr(self, "_pool_lookback_days", 0) or 0
            if snapshots is not None:
                pool_stocks_today = set()
                from datetime import timedelta
                for offset in range(lookback + 1):
                    d = date - timedelta(days=offset)
                    ds = d.strftime("%Y%m%d")
                    if ds in snapshots:
                        pool_stocks_today.update(snapshots[ds])
            elif self.block_pool is not None:
                pool_stocks_today = set()
                if lookback > 0:
                    from datetime import timedelta
                    for d_offset in range(lookback + 1):
                        d = date - timedelta(days=d_offset)
                        pool_stocks_today.update(
                            self.block_pool.get_pool_stocks(d, self._pool_tags)
                        )
                else:
                    pool_stocks_today = set(
                        self.block_pool.get_pool_stocks(date, self._pool_tags)
                    )

            # ---- 第一遍：风控卖出（仅检查持仓） ----
            risk_sells_today = []
            use_position_mgmt = self.risk.get("position_mgmt")
            for code, pos in list(self.positions.items()):
                if code not in self.signals or date not in self.signals[code].index:
                    continue
                row = self.signals[code].loc[date]
                if use_position_mgmt:
                    if self._check_position_mgmt(code, row, date):
                        risk_sells_today.append(code)
                elif self._check_stops(code, row, date):
                    risk_sells_today.append(code)

            # ---- 第二遍：卖出信号（仅检查持仓）→ 买入信号（仅检查池内未持仓） ----
            # 卖出：只遍历持仓
            for code in list(self.positions.keys()):
                if code in risk_sells_today:
                    continue
                if code not in self.signals or date not in self.signals[code].index:
                    continue
                row = self.signals[code].loc[date]
                if int(row["signal"]) == -1:
                    self._sell(code, row, date, reason="signal")

            # 买入：只遍历池内未持仓股票
            if pool_stocks_today is not None:
                for code in pool_stocks_today:
                    if code in self.positions:
                        continue
                    if code not in self.signals or date not in self.signals[code].index:
                        continue
                    row = self.signals[code].loc[date]
                    if int(row["signal"]) == 1:
                        self._buy(code, row, date)
            else:
                # 无板块池（如单股测试），遍历全部有信号的股票
                for code in list(self.signals.keys()):
                    if code in self.positions:
                        continue
                    if date not in self.signals[code].index:
                        continue
                    row = self.signals[code].loc[date]
                    if int(row["signal"]) == 1:
                        self._buy(code, row, date)

            # ---- 第三遍：更新持仓最高价和最大浮盈 ----
            for code, pos in self.positions.items():
                if date in self.signals[code].index:
                    row = self.signals[code].loc[date]
                    pos["high_water"] = max(pos["high_water"], row["High"])
                    high_profit = (row["High"] - pos["avg_cost"]) / pos["avg_cost"]
                    pos["max_profit"] = max(pos.get("max_profit", 0.0), high_profit)

            # ---- 记录每日总资产 ----
            self._record_equity(date)

            # 进度
            if t % bar_interval == 0 and t > 0:
                pct = t / len(all_dates) * 100
                self._log_progress(f"[回测] {t}/{len(all_dates)}天 ({pct:.0f}%)")

        self._log_progress(f"[回测] {len(all_dates)}/{len(all_dates)}天 (100%) — 回测完成")

    # ---- 风控检查 ----

    def _check_stops(self, code, row, date) -> bool:
        """
        检查是否触发止损/止盈/分层利润保护。
        返回 True 表示已卖出。
        """
        pos = self.positions.get(code)
        if not pos or pos["shares"] <= 0:
            return False

        high_water = pos["high_water"]
        close_price = row["Close"]
        avg_cost = pos["avg_cost"]
        current_profit = (close_price - avg_cost) / avg_cost

        # 更新最大浮盈（基于收盘价）
        pos["max_profit"] = max(pos.get("max_profit", current_profit), current_profit)
        max_profit = pos["max_profit"]

        # 移动止损：从最高点回落 X%
        if self.risk["trailing_stop"] is not None:
            if high_water > 0:
                drawdown = (high_water - close_price) / high_water
                if drawdown >= self.risk["trailing_stop"]:
                    self._sell(code, row, date, reason="trailing_stop")
                    return True

        # 固定止损：亏损 X%
        if self.risk["stop_loss"] is not None:
            loss_pct = (close_price - avg_cost) / avg_cost
            # V4模式：盈利时跳过固定止损（用PROT_ADJ保护），亏损时止损
            if self.risk.get("v4_conditional_sell"):
                if current_profit > 0:
                    pass  # 盈利中，不检查固定止损
                elif loss_pct <= -self.risk["stop_loss"]:
                    self._sell(code, row, date, reason="stop_loss")
                    return True
            else:
                if loss_pct <= -self.risk["stop_loss"]:
                    self._sell(code, row, date, reason="stop_loss")
                    return True

        # 买入日最低价止损（entry_low_stop）：仅在亏损时生效
        if self.risk.get("entry_low_stop"):
            if current_profit <= 0:  # 盈利时由PROT_ADJ保护
                entry_low = pos.get("entry_low")
                if entry_low is not None and close_price < entry_low:
                    self._sell(code, row, date, reason="entry_low_stop")
                    return True

        # 固定止盈：盈利 X%
        if self.risk["take_profit"] is not None:
            profit_pct = (close_price - avg_cost) / avg_cost
            if profit_pct >= self.risk["take_profit"]:
                self._sell(code, row, date, reason="take_profit")
                return True

        # 分层利润保护（基于PROT_ADJ移动止盈线）
        if self.risk.get("profit_protection"):
            prot_adj = row.get("prot_adj")
            if prot_adj is not None and not pd.isna(prot_adj) and prot_adj > 0:
                prot_adj_profit = (prot_adj - avg_cost) / avg_cost
                low_price = row["Low"]

                # 规则1: 浮盈曾≥10%, 盘中最低价跌破10%利润线, 但未破PROT_ADJ → 保10%
                if max_profit >= 0.10:
                    low_profit = (low_price - avg_cost) / avg_cost
                    if low_profit < 0.10 and low_price > prot_adj:
                        self._sell(code, row, date, reason="profit_lock_10pct")
                        return True

                # 规则2: 浮盈曾≥10%, PROT_ADJ已高于10%利润线, 收盘跌破PROT_ADJ → 更大获利
                if max_profit >= 0.10 and prot_adj_profit > 0.10:
                    if close_price < prot_adj:
                        self._sell(code, row, date, reason="prot_adj_10pct")
                        return True

                # 规则3: 浮盈曾≥5%, PROT_ADJ利润不足5%, 收盘利润≤5% → 保5%
                if max_profit >= 0.05 and prot_adj_profit < 0.05:
                    if current_profit <= 0.05:
                        self._sell(code, row, date, reason="profit_lock_5pct")
                        return True

        return False

    def _check_position_mgmt(self, code, row, date) -> bool:
        """
        分层仓位管理：
          1. 利润达标减仓（+10/20/30%各减10%）
          2. K线风险减仓（长上影/大阴包阳互斥，30%）
          3. MA5破位(30%) / 回补(30%，需MA5上翘)
          4. MA20收复加仓(4成/1w，需均线上翘)
          5. MA20最终清仓
        返回 True 表示已全部清仓（应从 positions 中删除）。
        """
        pos = self.positions.get(code)
        if not pos or pos["shares"] <= 0:
            return False

        close_price = float(row["Close"])
        avg_cost = pos["avg_cost"]
        original_shares = pos.get("original_shares", pos["shares"])
        current_profit = (close_price - avg_cost) / avg_cost

        # 更新最大浮盈
        pos["max_profit"] = max(pos.get("max_profit", current_profit), current_profit)

        # ---- 1. 利润达标减仓（每层10%原始仓位） ----
        profit_level = pos.get("profit_level", 0)
        if profit_level < 1 and close_price >= avg_cost * 1.10:
            self._sell(code, row, date, reason="profit_10pct", sell_pct=_sell_pct_of_original(pos, 0.10))
            pos["profit_level"] = 1
            if code not in self.positions:
                return True
        if pos.get("profit_level", 0) < 2 and close_price >= avg_cost * 1.20:
            self._sell(code, row, date, reason="profit_20pct", sell_pct=_sell_pct_of_original(pos, 0.10))
            pos["profit_level"] = 2
            if code not in self.positions:
                return True
        if pos.get("profit_level", 0) < 3 and close_price >= avg_cost * 1.30:
            self._sell(code, row, date, reason="profit_30pct", sell_pct=_sell_pct_of_original(pos, 0.10))
            pos["profit_level"] = 3
            if code not in self.positions:
                return True

        # ---- 2. K线风险减仓（互斥，只触发一次，30%原始仓位） ----
        if not pos.get("risk_triggered"):
            remaining_pct = pos["shares"] / original_shares if original_shares > 0 else 0
            if remaining_pct >= 0.30:
                row_has = lambda col: col in row.index and bool(row[col])
                if row_has("long_upper_shadow"):
                    self._sell(code, row, date, reason="long_upper_shadow", sell_pct=_sell_pct_of_original(pos, 0.30))
                    pos["risk_triggered"] = True
                    if code not in self.positions:
                        return True
                elif row_has("bearish_engulfing"):
                    self._sell(code, row, date, reason="bearish_engulfing", sell_pct=_sell_pct_of_original(pos, 0.30))
                    pos["risk_triggered"] = True
                    if code not in self.positions:
                        return True

        # ---- 3. MA5 破位 ----
        ma5 = row.get("ma5")
        if ma5 is not None and not pd.isna(ma5) and ma5 > 0:
            if close_price < ma5 and not pos.get("ma5_sold"):
                remaining_pct = pos["shares"] / original_shares if original_shares > 0 else 0
                sell_target = min(0.30, remaining_pct)
                if sell_target > 0:
                    self._sell(code, row, date, reason="ma5_break", sell_pct=_sell_pct_of_original(pos, sell_target))
                    pos["ma5_sold"] = True
                    pos["ma5_breach_date"] = date
                    pos["ma5_pending"] = True  # 第二天检查回补
                    if code not in self.positions:
                        return True

        # ---- 4. MA5 回补（仅破位后第二天一次机会） ----
        if pos.get("ma5_pending") and pos.get("ma5_sold"):
            breach_date = pos.get("ma5_breach_date")
            prev_row = _get_prev_row(self.signals[code], date)
            is_next_day = (prev_row is not None
                           and breach_date is not None
                           and prev_row.name == breach_date)
            if is_next_day:
                ma5 = row.get("ma5")
                if ma5 is not None and not pd.isna(ma5) and ma5 > 0:
                    prev_ma5 = prev_row.get("ma5")
                    ma5_up = (prev_ma5 is not None and not pd.isna(prev_ma5)
                              and ma5 > prev_ma5)
                    if close_price > ma5 and ma5_up:
                        self._buy_back(code, row, date, target_pct=0.30)
                    pos["ma5_pending"] = False  # 无论成败，只给一次机会

        # ---- 5. MA20 收复加仓（仅跌破后第二天一次机会） ----
        if not pos.get("ma20_blocked"):
            ma20 = row.get("ma20")
            if ma20 is not None and not pd.isna(ma20) and ma20 > 0:
                prev_row = _get_prev_row(self.signals[code], date)
                if prev_row is not None:
                    prev_close = float(prev_row["Close"])
                    prev_ma20 = prev_row.get("ma20")

                    # 检测前日跌破 MA20 → 标记待恢复
                    if (prev_ma20 is not None and not pd.isna(prev_ma20)
                            and prev_close < prev_ma20
                            and not pos.get("ma20_pending")):
                        pos["ma20_breach_date"] = prev_row.name  # 跌破日期 = 前日
                        pos["ma20_pending"] = True

                    # 第二天检查
                    if pos.get("ma20_pending"):
                        breach_date = pos.get("ma20_breach_date")
                        is_next_day = (breach_date is not None
                                       and prev_row.name == breach_date)
                        if is_next_day:
                            yang_bao = (row.get("yang_bao") is not None
                                        and int(row["yang_bao"]) == 1)
                            ma20_up = ma20 > prev_ma20 if (prev_ma20 is not None
                                        and not pd.isna(prev_ma20)) else False
                            if yang_bao and ma20_up:
                                # 优先判断4成：站上MA5 + MA5上翘
                                ma5_val = row.get("ma5")
                                if (ma5_val is not None and not pd.isna(ma5_val)
                                        and ma5_val > 0 and close_price > ma5_val):
                                    prev_ma5 = prev_row.get("ma5")
                                    ma5_up = (prev_ma5 is not None
                                              and not pd.isna(prev_ma5)
                                              and ma5_val > prev_ma5)
                                    if ma5_up:
                                        self._buy_back(code, row, date, target_pct=0.40)
                                    else:
                                        self._buy_back(code, row, date, target_pct=0.10)
                                else:
                                    self._buy_back(code, row, date, target_pct=0.10)
                            pos["ma20_pending"] = False
                            if not yang_bao or not ma20_up:
                                pos["ma20_blocked"] = True  # 没收复，封锁

        # ---- 6. MA20 最终清仓 ----
        ma20 = row.get("ma20")
        if ma20 is not None and not pd.isna(ma20) and ma20 > 0:
            remaining_pct = pos["shares"] / original_shares if original_shares > 0 else 0
            if remaining_pct <= 0.11 and close_price < ma20:
                self._sell(code, row, date, reason="ma20_clear", sell_pct=1.0)
                return True

        return False

    # ---- 交易执行 ----

    def _can_buy(self, row) -> bool:
        """检查能否买入（涨停检查）"""
        prev_close = row.get("prev_close")
        if pd.isna(prev_close):
            return True  # 第一天数据，不判断
        limit_up = round(prev_close * 1.10, 2)
        # 全天最低价 >= 涨停价 → 封死涨停，买不进
        return row["Low"] < limit_up

    def _can_sell(self, row) -> bool:
        """检查能否卖出（跌停检查）"""
        prev_close = row.get("prev_close")
        if pd.isna(prev_close):
            return True
        limit_down = round(prev_close * 0.90, 2)
        # 全天最高价 <= 跌停价 → 封死跌停，卖不出
        return row["High"] > limit_down

    def _buy(self, code, row, date, reason="signal"):
        """执行买入"""
        if not self._can_buy(row):
            return

        price = float(row["price"])
        if price <= 0:
            return

        # 策略可以输出 _buy_reason / _buy_reason_detail 覆盖默认买入原因
        if "_buy_reason" in row.index and row["_buy_reason"]:
            reason = str(row["_buy_reason"])
        detail = None
        if "_buy_reason_detail" in row.index and row["_buy_reason_detail"]:
            detail = row["_buy_reason_detail"]
            if hasattr(detail, "item"):  # numpy/scalar
                detail = detail.item()

        # 计算总资产 = 现金 + 持仓市值
        total_equity = self._current_equity(date)

        # 预算 = min(总资产×单股上限, 可用现金)
        # 如果设置了固定金额，则用固定金额代替百分比
        fixed_amount = self.risk.get("fixed_per_stock")
        if fixed_amount and fixed_amount > 0:
            budget = min(fixed_amount, self.cash)
        else:
            budget = min(
                total_equity * self.risk["max_per_stock"], self.cash
            )
        if budget <= 0:
            return

        # 预留手续费
        shares = int(budget / (price * (1 + self.risk["commission"])))
        if shares <= 0:
            return

        amount = shares * price
        commission = amount * self.risk["commission"]
        self.cash -= amount + commission

        entry_low = float(row["Low"]) if hasattr(row, "__getitem__") else price * 0.98
        self.positions[code] = {
            "shares": shares,
            "avg_cost": price,
            "high_water": price,  # 初始最高价 = 买入价
            "max_profit": 0.0,  # 最大浮盈比例
            "buy_date": date,
            "entry_low": entry_low,  # 买入当日最低价，作为止损线
            # 分层仓位管理字段
            "original_shares": shares,  # 初始股数（不变，用于百分比计算）
            "profit_level": 0,          # 0-3，已触发的利润层级
            "ma5_sold": False,          # MA5 破位的30%是否已卖出
            "ma5_pending": False,       # 等待第二天MA5回补检查
            "ma5_breach_date": None,    # MA5破位日期
            "risk_triggered": False,    # K线风险信号是否已触发
            "ma20_pending": False,      # 等待第二天MA20收复检查
            "ma20_breach_date": None,   # MA20跌破日期（前日）
            "ma20_blocked": False,      # MA20收复是否已封锁
        }

        self.trades.append(
            TradeRecord(
                date=str(date.date()),
                code=code,
                action="buy",
                price=price,
                shares=shares,
                amount=amount,
                commission=commission,
                reason=reason,
                reason_detail=detail,
            )
        )

    def _sell(self, code, row, date, reason="signal", sell_pct=1.0):
        """执行卖出。sell_pct < 1.0 时为部分平仓，不删除 position。"""
        pos = self.positions.get(code)
        if not pos or pos["shares"] <= 0:
            return

        if not self._can_sell(row):
            # 跌停卖不掉，继续持有
            return

        price = float(row["price"])
        shares = int(pos["shares"] * sell_pct) if sell_pct < 1.0 else pos["shares"]
        if shares <= 0:
            return
        amount = shares * price
        commission = amount * self.risk["commission"]
        self.cash += amount - commission

        # 计算盈亏（基于 avg_cost）
        cost_total = pos["avg_cost"] * shares
        pnl = amount - cost_total - commission

        buy_date = pos.get("buy_date", date)
        if pd.isna(buy_date):
            hold_days = 0
        else:
            hold_days = (pd.to_datetime(date) - pd.to_datetime(buy_date)).days

        self.trades.append(
            TradeRecord(
                date=str(date.date()),
                code=code,
                action="sell",
                price=price,
                shares=shares,
                amount=amount,
                commission=commission,
                pnl=pnl,
                hold_days=hold_days,
                reason=reason,
            )
        )

        if sell_pct >= 1.0:
            del self.positions[code]
        else:
            pos["shares"] -= shares
            # 部分卖出后若剩余为0也删除
            if pos["shares"] <= 0:
                del self.positions[code]

        if reason != "signal":
            self._risk_trade_count += 1

    def _buy_back(self, code, row, date, target_pct=None, fixed_amount=None):
        """回补/加仓：target_pct=原始仓位的百分比, fixed_amount=固定金额。
        若两者都为 None 则默认 target_pct=0.30（兼容旧调用）。"""
        pos = self.positions.get(code)
        if not pos:
            return

        original_shares = pos.get("original_shares", pos["shares"])
        price = float(row["price"])
        if price <= 0:
            return

        commission_rate = self.risk["commission"]

        if fixed_amount and fixed_amount > 0:
            budget = min(fixed_amount, self.cash)
            buy_back_shares = int(budget / (price * (1 + commission_rate)))
            if buy_back_shares <= 0:
                return
            amount = buy_back_shares * price
            commission = amount * commission_rate
            reason = "ma20_add_1pct"
        else:
            pct = target_pct or 0.30
            buy_back_shares = int(original_shares * pct)
            if buy_back_shares <= 0:
                return
            amount = buy_back_shares * price
            commission = amount * commission_rate
            if amount + commission > self.cash:
                buy_back_shares = int(self.cash / (price * (1 + commission_rate)))
                if buy_back_shares <= 0:
                    return
                amount = buy_back_shares * price
                commission = amount * commission_rate
            if target_pct is None or target_pct == 0.30:
                reason = "ma5_recovery"
            elif target_pct >= 0.40:
                reason = "ma20_recovery_4pct"
            else:
                reason = "ma20_recovery_1pct"

        total_cost = amount + commission
        if total_cost > self.cash:
            return

        self.cash -= total_cost

        # 加权平均更新成本
        old_total = pos["shares"] * pos["avg_cost"]
        new_total = old_total + amount
        pos["shares"] += buy_back_shares
        pos["avg_cost"] = new_total / pos["shares"] if pos["shares"] > 0 else price

        self.trades.append(
            TradeRecord(
                date=str(date.date()),
                code=code,
                action="buy",
                price=price,
                shares=buy_back_shares,
                amount=amount,
                commission=commission,
                reason=reason,
            )
        )

    # ---- 辅助 ----

    def _current_equity(self, date) -> float:
        """计算当天总资产（现金 + 持仓市值）"""
        equity = self.cash
        for code, pos in self.positions.items():
            if pos["shares"] <= 0:
                continue
            if date in self.signals[code].index:
                mkt_price = float(self.signals[code].loc[date]["price"])
            else:
                mkt_price = pos["avg_cost"]
            equity += pos["shares"] * mkt_price
        return equity

    def _record_equity(self, date):
        """记录每日总资产"""
        equity = self._current_equity(date)
        self.daily_equity.append((pd.Timestamp(date), equity))

    def _calc_max_drawdown(self):
        """从每日净值曲线计算最大回撤"""
        if len(self.daily_equity) < 2:
            return 0.0, 0
        peak = self.daily_equity[0][1]
        max_dd = 0.0
        max_dd_days = 0
        peak_date = self.daily_equity[0][0]

        for date, equity in self.daily_equity:
            if equity > peak:
                peak = equity
                peak_date = date
            dd = (peak - equity) / peak * 100 if peak > 0 else 0
            if dd > max_dd:
                max_dd = dd
                max_dd_days = (date - peak_date).days if peak_date else 0

        return max_dd, max_dd_days

    # ---- 结果 ----

    def _build_result(self) -> BacktestResult:
        """构建回测结果"""
        end_value = self._current_equity(
            self.daily_equity[-1][0] if self.daily_equity else None
        )

        total_return = (end_value / self.risk["cash"] - 1) * 100

        # 胜率（只统计策略信号产生的完整买卖）
        sell_trades = [
            t for t in self.trades if t.action == "sell"
        ]
        total_trades = len(sell_trades)
        win_trades = sum(1 for t in sell_trades if t.pnl > 0)
        win_rate = (win_trades / total_trades * 100) if total_trades > 0 else 0.0

        # 年化收益率
        if len(self.daily_equity) >= 2:
            start = self.daily_equity[0][0]
            end = self.daily_equity[-1][0]
            days = (end - start).days
            years = days / 365.0 if days > 0 else 1.0
            annual_return = ((1 + total_return / 100) ** (1 / years) - 1) * 100
        else:
            annual_return = 0.0

        max_dd, max_dd_days = self._calc_max_drawdown()

        total_commission = sum(t.commission for t in self.trades)

        return BacktestResult(
            start_cash=self.risk["cash"],
            end_value=round(end_value, 2),
            total_return_pct=round(total_return, 2),
            annual_return_pct=round(annual_return, 2),
            win_rate=round(win_rate, 2),
            total_trades=total_trades,
            max_drawdown_pct=round(max_dd, 2),
            max_drawdown_days=max_dd_days,
            total_commission=round(total_commission, 2),
            trades=self.trades,
            daily_equity=self.daily_equity,
        )
