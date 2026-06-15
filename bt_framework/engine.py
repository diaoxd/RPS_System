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

_DAILY_ENHANCED_PATH = os.path.join(os.path.dirname(__file__), "data", "stock_daily_enhanced.pkl")



def _compute_ma60_deviation(row):
    """计算 MA60 偏离度 (close - ma60) / ma60 * 100，无 ma60 返回 None"""
    ma60 = row.get("ma60")
    if ma60 is None:
        return None
    import pandas as pd
    if pd.isna(ma60) or ma60 <= 0:
        return None
    return (float(row["Close"]) - float(ma60)) / float(ma60) * 100


def _get_prev_row(signals_df, current_date):
    """获取 signal DataFrame 中当前日期之前最近一个交易日的行。"""
    prev_dates = signals_df.index[signals_df.index < current_date]
    if len(prev_dates) == 0:
        return None
    return signals_df.loc[prev_dates[-1]]


# 模块级全局：由 worker 进程初始化时注入，避免每个任务都序列化 strategy
_GLOBAL_STRATEGY = None


def _init_worker(strategy):
    """ProcessPoolExecutor initializer — 每个 worker 只序列化一次 strategy"""
    global _GLOBAL_STRATEGY
    _GLOBAL_STRATEGY = strategy
    # Windows spawn 模式下需恢复项目路径
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _PROJECT_ROOT not in sys.path:
        sys.path.insert(0, _PROJECT_ROOT)


def _compute_single_stock(args):
    """
    多进程 worker：对单只股票执行策略计算。
    参数: (code, df_bytes)
    返回: (code, df_out)
    """
    import pickle as _pickle
    code, df_bytes = args

    df = _pickle.loads(df_bytes)
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
        df.set_index("date", inplace=True)

    df_out = _GLOBAL_STRATEGY.compute(df.copy())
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
    lot_buy_date: str = ""  # lot 级买入日期（_sell_from_lot 填写，避免 FIFO 配对错位）
    lot_buy_price: float = 0.0  # lot 级买入价格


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
        self._failed_codes = []  # 记录并行计算失败的股票
        self._log_file = log_file  # 进度日志文件路径
        self._pool_lookback_days = 0  # 买入池回溯天数（0=仅当天）
        self._lot_stop_enabled = True  # 逐笔-10%止损开关
        self._weekly_risk_mode = False  # 周线风控模式：仅在每周最后交易日检查风控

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
        self._virtual_buys = []
        self._deviation_stats = []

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

    def set_min_cash_to_buy(self, amount: float):
        """剩余现金低于此金额时不买入（集中力量办大事，避免小额分散）"""
        self.risk["min_cash_to_buy"] = amount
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

    def set_lot_stop(self, enable=True):
        """启用/禁用逐笔-10%止损。默认开启，设为 False 则跳过 lot_stop 检查。"""
        self._lot_stop_enabled = enable
        return self

    def set_weekly_risk_mode(self, enable=True):
        """启用周线风控模式：止损/止盈/风控规则仅在每周最后交易日执行，
        避免日内震仓触发过早卖出。用于周线级别策略。"""
        self._weekly_risk_mode = enable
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

            # 优先加载增强日线缓存（含预计算的指标列）
            if os.path.exists(_DAILY_ENHANCED_PATH):
                import pickle
                import pandas as pd
                print(f"加载增强日线缓存 ({os.path.getsize(_DAILY_ENHANCED_PATH)/1024/1024:.0f} MB)...")
                full_df = pd.read_pickle(_DAILY_ENHANCED_PATH)

                # 构建 code→DataFrame 字典（过滤日期范围）
                # full_df["code"] 格式: "SZ300570"，stock_codes 为6位代码
                code_set = set(self.stock_codes)
                self.data = {}
                for full_code, group in full_df.groupby("code"):
                    short = full_code[-6:] if len(full_code) > 6 else full_code
                    if short not in code_set:
                        continue
                    group = group.sort_values("date").set_index("date")
                    if self._date_start:
                        group = group[group.index >= pd.Timestamp(self._date_start)]
                    if self._date_end:
                        group = group[group.index <= pd.Timestamp(self._date_end)]
                    if len(group) > 0:
                        group["rps_signal"] = 1
                        group["_code"] = short
                        self.data[short] = group

                print(f"  成功加载: {len(self.data)} 只 (增强缓存)")
                # 对缺失的股票回退到 TDX 加载
                missing = code_set - set(self.data.keys())
                if missing:
                    print(f"  缺失 {len(missing)} 只, 回退TDX加载...")
                    fallback = load_all_stock_data(
                        list(missing), self.tdx_dir, verbose=False, n_jobs=self._n_jobs
                    )
                    for code, fb_df in fallback.items():
                        fb_df["rps_signal"] = 1
                        self.data[code] = fb_df
                return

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
            # 预建反向索引: code → {date_str1, date_str2, ...}
            code_dates_map = {}
            for date_str, stocks in snapshots.items():
                for code in stocks:
                    if code not in code_dates_map:
                        code_dates_map[code] = set()
                    code_dates_map[code].add(date_str)
            for code, df in self.data.items():
                dates_set = code_dates_map.get(code)
                if dates_set:
                    idx_dates = df.index
                    def _to_str(d):
                        return d.strftime("%Y%m%d") if hasattr(d, "strftime") else str(d)[:10].replace("-", "")
                    df["rps_signal"] = [_to_str(d) in dates_set for d in idx_dates]
                else:
                    df["rps_signal"] = 0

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
                df["_code"] = code  # 供子策略（如板块RPS过滤）获取股票代码
                df_out = self.strategy.compute(df.copy())
                self._validate_and_store(code, df_out)
            except Exception:
                pass
            if (i + 1) % 100 == 0:
                self._log_progress(f"[信号] {i+1}/{total} ({(i+1)/total*100:.0f}%)")

    def _compute_signals_parallel(self):
        """多进程并行计算（分批提交，避免内存溢出；strategy 通过 initializer 一次注入）"""
        from concurrent.futures import ProcessPoolExecutor, as_completed
        import pickle as _pickle

        tasks = []
        for code, df in self.data.items():
            df["_code"] = code
            tasks.append((code, _pickle.dumps(df, protocol=_pickle.HIGHEST_PROTOCOL)))

        total = len(tasks)
        done = 0
        last_log = 0
        BATCH = 500  # 每批500只，避免一次提交过多任务

        with ProcessPoolExecutor(
            max_workers=self._n_jobs,
            initializer=_init_worker,
            initargs=(self.strategy,)
        ) as executor:
            for batch_start in range(0, total, BATCH):
                batch = tasks[batch_start:batch_start + BATCH]
                futures = {executor.submit(_compute_single_stock, t): t[0] for t in batch}

                for future in as_completed(futures):
                    code = futures[future]
                    try:
                        code_out, df_out = future.result(timeout=120)
                        self._validate_and_store(code_out, df_out)
                    except Exception as ex:
                        self._failed_codes.append((code, str(ex)))
                        self._log_progress(f"[失败] {code}: {ex}")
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
        self._virtual_buys = []  # 资金不足无法买入的记录
        self._deviation_stats = []  # 偏离度统计: [(buy_deviation%, pnl, is_win)]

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

            # ---- 第一遍：逐笔止损(每日) + 风控卖出(周线模式仅周末) ----
            weekly_skip_risk = self._weekly_risk_mode and not self._is_week_end(date, all_dates, t)
            risk_sells_today = []
            use_position_mgmt = self.risk.get("position_mgmt")

            # lot_stop 硬止损每天执行，不受周线风控限制
            if self._lot_stop_enabled:
                for code, pos in list(self.positions.items()):
                    if code not in self.signals or date not in self.signals[code].index:
                        continue
                    row = self.signals[code].loc[date]
                    if self._check_lot_stops(code, row, date):
                        risk_sells_today.append(code)

            if not weekly_skip_risk:
                for code, pos in list(self.positions.items()):
                    if code in risk_sells_today:
                        continue
                    if code not in self.signals or date not in self.signals[code].index:
                        continue
                    row = self.signals[code].loc[date]
                    if use_position_mgmt:
                        if self._check_position_mgmt(code, row, date):
                            risk_sells_today.append(code)
                            continue
                    if self._check_stops(code, row, date):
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

    def _is_week_end(self, date, all_dates, t):
        """判断 date 是否为本周最后一个交易日（用于周线风控模式）。"""
        next_date = all_dates[t + 1] if t + 1 < len(all_dates) else None
        if next_date is None:
            return True
        return date.isocalendar()[1] != next_date.isocalendar()[1]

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

    def _check_lot_stops(self, code, row, date) -> bool:
        """
        逐笔-6%止损：遍历每笔买入 lot，收盘价 ≤ 成本×0.94 则卖出该笔的50%。
        每笔 lot 仅触发一次（标记 lot_stopped），不重复。
        返回 True 表示所有 lots 已清仓。
        """
        pos = self.positions.get(code)
        if not pos:
            return False

        lots = pos.get("_lots", [])
        if not lots:
            return False

        if not self._can_sell(row):
            return False

        close_price = float(row["Close"])
        price = float(row["price"])
        sold_any = False

        for lot in list(lots):
            if lot["shares"] <= 0:
                continue
            if lot.get("lot_stopped"):
                continue
            loss_pct = (close_price - lot["cost"]) / lot["cost"]
            if loss_pct > -0.06:
                continue

            # 触发 -6% 止损，该笔全清
            sell_shares = lot["shares"]

            amount = sell_shares * price
            commission = amount * self.risk["commission"]
            self.cash += amount - commission

            cost_total = lot["cost"] * sell_shares
            pnl = amount - cost_total - commission

            buy_date = lot.get("buy_date", date)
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
                    shares=sell_shares,
                    amount=amount,
                    commission=commission,
                    pnl=pnl,
                    hold_days=hold_days,
                    reason="lot_stop_-6%",
                )
            )

            # 偏离度统计
            buy_dev = pos.get("_buy_deviation")
            if buy_dev is not None:
                self._deviation_stats.append({
                    "code": code,
                    "buy_date": str(buy_date.date()) if hasattr(buy_date, "date") else str(buy_date),
                    "sell_date": str(date.date()),
                    "buy_deviation_pct": round(buy_dev, 2),
                    "pnl": round(pnl, 2),
                    "is_win": pnl > 0,
                })

            lot["shares"] -= sell_shares
            lot["lot_stopped"] = True
            sold_any = True

        if not sold_any:
            return False

        # 清理已清空 lot，重算汇总
        remaining = [l for l in lots if l["shares"] > 0]
        pos["_lots"] = remaining

        if not remaining:
            del self.positions[code]
            return True

        total_shares = sum(l["shares"] for l in remaining)
        total_cost = sum(l["shares"] * l["cost"] for l in remaining)
        pos["shares"] = total_shares
        pos["avg_cost"] = total_cost / total_shares if total_shares > 0 else 0
        return False

    def _check_position_mgmt(self, code, row, date) -> bool:
        """
        分层仓位管理 — 遍历策略提供的 RiskRule 子策略列表。

        每个 RiskRule.check(ctx) 独立判断并执行卖出/回补，
        返回 True 表示仓位已清（停止后续规则）。
        """
        pos = self.positions.get(code)
        if not pos or pos["shares"] <= 0:
            return False

        # 更新最大浮盈（引擎维护，非规则职责）
        close_price = float(row["Close"])
        avg_cost = pos["avg_cost"]
        current_profit = (close_price - avg_cost) / avg_cost
        pos["max_profit"] = max(pos.get("max_profit", current_profit), current_profit)

        # 构建 ctx 传给各规则
        ctx = {
            "code": code,
            "row": row,
            "date": date,
            "pos": pos,
            "engine": self,
            "sell": self._sell,
            "sell_from_lot": self._sell_from_lot,
            "buy_back": self._buy_back,
            "get_prev_row": _get_prev_row,
        }

        rules = getattr(self.strategy, "risk_rules", None) or []
        for rule in rules:
            if not rule.required_columns_ok(row):
                continue
            if rule.check(ctx):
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
        # 剩余现金不足最低买入门槛 → 不买（集中力量办大事）
        min_cash = self.risk.get("min_cash_to_buy", 0)
        if min_cash > 0 and self.cash < min_cash:
            return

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
        fixed_amount = self.risk.get("first_entry_amount") or self.risk.get("fixed_per_stock")
        if fixed_amount and fixed_amount > 0:
            budget = min(fixed_amount, self.cash)
        else:
            budget = min(
                total_equity * self.risk["max_per_stock"], self.cash
            )
        if budget <= 0:
            return

        # 应用仓位调节器（如MA60偏离度限制）
        sizers = getattr(self.strategy, "position_sizers", None) or []
        for sizer in sizers:
            if sizer.required_columns_ok(row):
                max_budget = sizer.get_max_budget({
                    "code": code, "row": row, "date": date,
                    "price": price, "default_budget": budget, "engine": self,
                })
                if max_budget < budget:
                    budget = max_budget
                    if budget <= 0:
                        return

        # 预留手续费，取整到100股（1手）
        shares = int(budget / (price * (1 + self.risk["commission"])))
        shares = (shares // 100) * 100
        if shares <= 0:
            return

        # 资金不够1手(100股)，记录虚拟买入
        if shares < 100:
            self._virtual_buys.append({
                "date": str(date.date()),
                "code": code,
                "price": price,
                "affordable_shares": shares,
                "reason": "资金不足1手(100股)",
                "budget": budget,
            })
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
            # 每笔买入的独立 lot 记录（用于逐笔-10%止损）
            "_lots": [{"shares": shares, "cost": price, "buy_date": date, "original_shares": shares, "profit_level": 0}],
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
            "_buy_deviation": _compute_ma60_deviation(row),  # 买入时MA60偏离度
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

    def _sell(self, code, row, date, reason="signal", sell_pct=1.0, price_override=None):
        """执行卖出。sell_pct < 1.0 时为部分平仓，不删除 position。"""
        pos = self.positions.get(code)
        if not pos or pos["shares"] <= 0:
            return

        if not self._can_sell(row):
            # 跌停卖不掉，继续持有
            return

        price = price_override if price_override is not None else float(row["price"])
        raw_shares = int(pos["shares"] * sell_pct) if sell_pct < 1.0 else pos["shares"]
        # 取整到100股（1手）
        shares = (raw_shares // 100) * 100
        # 如果剩余持仓 ≤ 100股，直接全卖
        if pos["shares"] <= 100:
            shares = pos["shares"]
        elif shares <= 0:
            return
        # 卖出后剩余不足100股 → 全卖
        elif 0 < pos["shares"] - shares < 100:
            shares = pos["shares"]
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

        # 记录偏离度统计（买入时偏离度 → 卖出盈亏）
        buy_dev = pos.get("_buy_deviation")
        if buy_dev is not None:
            self._deviation_stats.append({
                "code": code,
                "buy_date": str(buy_date) if hasattr(buy_date, "date") else str(buy_date),
                "sell_date": str(date.date()),
                "buy_deviation_pct": round(buy_dev, 2),
                "pnl": round(pnl, 2),
                "is_win": pnl > 0,
            })

        # 同步 lots：全卖则清空，部分卖则 FIFO 扣减
        lots = pos.get("_lots", [])
        if sell_pct >= 1.0:
            del self.positions[code]
        else:
            pos["shares"] -= shares
            # FIFO 扣减 lots
            remaining_to_sell = shares
            for lot in lots:
                if remaining_to_sell <= 0:
                    break
                if lot["shares"] <= 0:
                    continue
                deduct = min(lot["shares"], remaining_to_sell)
                lot["shares"] -= deduct
                remaining_to_sell -= deduct
            # 清理已清空的 lot
            pos["_lots"] = [l for l in lots if l["shares"] > 0]
            if pos["shares"] <= 0:
                del self.positions[code]

        if reason != "signal":
            self._risk_trade_count += 1

    def _sell_from_lot(self, code, row, date, lot_idx, shares, reason, price_override=None):
        """从指定 lot 卖出指定股数。返回 (实际卖出股数, 是否清仓)"""
        pos = self.positions.get(code)
        if not pos or pos["shares"] <= 0:
            return 0, False

        if not self._can_sell(row):
            return 0, False

        lots = pos.get("_lots", [])
        if lot_idx >= len(lots):
            return 0, False

        lot = lots[lot_idx]
        if lot["shares"] <= 0:
            return 0, False

        # 取整到100股（1手）
        sell_shares = min(shares, lot["shares"])
        sell_shares = (sell_shares // 100) * 100
        # 如果该 lot 剩余 ≤ 100股，直接全卖
        if lot["shares"] <= 100:
            sell_shares = lot["shares"]
        elif sell_shares <= 0:
            return 0, False
        # 卖出后 lot 剩余不足100股 → 全部卖出该 lot
        elif 0 < lot["shares"] - sell_shares < 100:
            sell_shares = lot["shares"]
        if sell_shares <= 0:
            return 0, False

        price = price_override if price_override is not None else float(row["price"])
        amount = sell_shares * price
        commission = amount * self.risk["commission"]
        self.cash += amount - commission

        cost_total = lot["cost"] * sell_shares
        pnl = amount - cost_total - commission

        buy_date = lot.get("buy_date", date)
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
                shares=sell_shares,
                amount=amount,
                commission=commission,
                pnl=pnl,
                hold_days=hold_days,
                reason=reason,
                lot_buy_date=str(pd.Timestamp(buy_date).date()) if not pd.isna(buy_date) else str(date.date()),
                lot_buy_price=round(lot["cost"], 2),
            )
        )

        # 偏离度统计
        buy_dev = pos.get("_buy_deviation")
        if buy_dev is not None:
            self._deviation_stats.append({
                "code": code,
                "buy_date": str(buy_date) if hasattr(buy_date, "date") else str(buy_date),
                "sell_date": str(date.date()),
                "buy_deviation_pct": round(buy_dev, 2),
                "pnl": round(pnl, 2),
                "is_win": pnl > 0,
            })

        lot["shares"] -= sell_shares
        pos["shares"] -= sell_shares

        # 清理已清空 lot
        pos["_lots"] = [l for l in lots if l["shares"] > 0]

        self._risk_trade_count += 1

        if pos["shares"] <= 0:
            del self.positions[code]
            return sell_shares, True

        # 重算 avg_cost
        remaining_lots = pos["_lots"]
        if remaining_lots:
            total_cost = sum(l["shares"] * l["cost"] for l in remaining_lots)
            total_shares = sum(l["shares"] for l in remaining_lots)
            pos["avg_cost"] = total_cost / total_shares if total_shares > 0 else 0

        return sell_shares, False

    def _buy_back(self, code, row, date, target_pct=None, fixed_amount=None, reason=None):
        """回补/加仓：target_pct=原始仓位的百分比, fixed_amount=固定金额。
        若两者都为 None 则默认 target_pct=0.30（兼容旧调用）。
        reason=传入时覆盖默认原因标签。"""
        pos = self.positions.get(code)
        if not pos:
            return

        # ── 涨跌停检查 ──
        if not self._can_buy(row):
            return

        original_shares = pos.get("original_shares", pos["shares"])
        price = float(row["price"])
        if price <= 0:
            return

        commission_rate = self.risk["commission"]

        # ── 最低现金检查 ──
        min_cash = self.risk.get("min_cash_to_buy", 0)
        if min_cash > 0 and self.cash < min_cash:
            return

        # ── 预算上限 = min(单票固定金额−当前持仓市值, 可用现金) ──
        current_pos_value = pos["shares"] * price
        fixed_per_stock = self.risk.get("fixed_per_stock")
        if fixed_per_stock and fixed_per_stock > 0:
            remaining_budget = max(0, fixed_per_stock - current_pos_value)
        else:
            total_equity = self._current_equity(date)
            max_per_stock = self.risk.get("max_per_stock", 0.1)
            remaining_budget = max(0, total_equity * max_per_stock - current_pos_value)
        available_budget = min(remaining_budget, self.cash)
        if available_budget <= 0:
            return

        if fixed_amount and fixed_amount > 0:
            budget = min(fixed_amount, available_budget)
            buy_back_shares = int(budget / (price * (1 + commission_rate)))
            buy_back_shares = (buy_back_shares // 100) * 100
            if buy_back_shares <= 0:
                return
            amount = buy_back_shares * price
            commission = amount * commission_rate
            reason = reason or "ma20_add_1pct"
        else:
            pct = target_pct or 0.30
            buy_back_shares = int(original_shares * pct)
            buy_back_shares = (buy_back_shares // 100) * 100
            if buy_back_shares <= 0:
                return
            # 按预算上限裁剪
            max_budget_shares = int(available_budget / (price * (1 + commission_rate)))
            max_budget_shares = (max_budget_shares // 100) * 100
            buy_back_shares = min(buy_back_shares, max_budget_shares)
            if buy_back_shares <= 0:
                return
            amount = buy_back_shares * price
            commission = amount * commission_rate
            if target_pct is None or target_pct == 0.30:
                reason = reason or "ma5_recovery"
            elif target_pct >= 0.40:
                reason = reason or "ma20_recovery_4pct"
            else:
                reason = reason or "ma20_recovery_1pct"

        total_cost = amount + commission
        if total_cost > self.cash:
            return

        # 资金不够1手(100股)，记录虚拟买入
        if buy_back_shares < 100:
            self._virtual_buys.append({
                "date": str(date.date()),
                "code": code,
                "price": price,
                "affordable_shares": buy_back_shares,
                "reason": "资金不足1手(100股)",
                "budget": total_cost,
            })
            return

        self.cash -= total_cost

        # 加权平均更新成本
        old_total = pos["shares"] * pos["avg_cost"]
        new_total = old_total + amount
        pos["shares"] += buy_back_shares
        pos["avg_cost"] = new_total / pos["shares"] if pos["shares"] > 0 else price

        # 记录独立的买入 lot（用于逐笔-10%止损）
        lots = pos.setdefault("_lots", [])
        lots.append({"shares": buy_back_shares, "cost": price, "buy_date": date, "original_shares": buy_back_shares, "profit_level": 0})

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

    # ---- 偏离度统计 ----

    def get_deviation_summary(self) -> list:
        """按偏离度区间汇总胜率和盈亏。区间: 0-10%, 10-20%, 20-30%, 30-40%, 40-50%, 50%+"""
        if not self._deviation_stats:
            return []

        buckets = [
            (0, 10), (10, 20), (20, 30), (30, 40), (40, 50), (50, float("inf"))
        ]
        result = []
        for lo, hi in buckets:
            if hi == float("inf"):
                label = f"{lo}%以上"
                entries = [e for e in self._deviation_stats if abs(e["buy_deviation_pct"]) >= lo]
            else:
                label = f"{lo}-{hi}%"
                entries = [e for e in self._deviation_stats if lo <= abs(e["buy_deviation_pct"]) < hi]

            total = len(entries)
            wins = sum(1 for e in entries if e["is_win"])
            win_rate = round(wins / total * 100, 1) if total > 0 else 0
            total_pnl = round(sum(e["pnl"] for e in entries), 2)
            avg_pnl = round(total_pnl / total, 2) if total > 0 else 0

            result.append({
                "偏离度区间": label,
                "交易笔数": total,
                "胜率%": win_rate,
                "总盈亏": total_pnl,
                "平均盈亏": avg_pnl,
            })

        return result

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
