# -*- coding: utf-8 -*-
"""
V5.2 分层仓位管理 — 风控规则。

核心理念: 3w首仓 → 回调加仓(MA5/MA10/MA20) → 浮盈后MA5上下翻滚。

状态机:
  PHASE_ADDING  = 首仓买入 ~ 第一次MA5加仓完成（只加仓，不止盈，加仓自带止损）
  PHASE_MANAGING = MA5加仓后（止盈强制执行，MA5翻滚加减仓，全清条件监控）

F4: 周MA60↑ AND 周MA20↑
F5: 周C > min(首根周K O, 前一周C)
"""
import numpy as np

from .base import RiskRule


class WeeklyMetalProfitTakeV52(RiskRule):
    """V5.2 分层仓位管理 + 分拨止盈 + 三线止损 + 回补"""

    def __init__(self, profit_tiers=((1.10, 0.10), (1.20, 0.30), (1.40, 0.30), (2.00, 0.20)),
                 red_ref_min_gain=0.05, minco_ref_min_gain=0.10,
                 total_budget=100_000, first_entry_pct=0.30,
                 ma5_add_amount=20_000, ma10_add_amount=30_000,
                 ma20_add_amount=20_000, ma5_buyback_amount=10_000,
                 first_trail_pct=0.07, add_stop_pct=0.10,
                 ma5_manage_pct=0.30):
        self.total_budget = total_budget
        self.first_entry_pct = first_entry_pct
        self.ma5_add_amount = ma5_add_amount
        self.ma10_add_amount = ma10_add_amount
        self.ma20_add_amount = ma20_add_amount
        self.ma5_buyback_amount = ma5_buyback_amount
        self.first_trail_pct = first_trail_pct
        self.add_stop_pct = add_stop_pct
        self.ma5_manage_pct = ma5_manage_pct
        self.red_ref_min_gain = red_ref_min_gain
        self.minco_ref_min_gain = minco_ref_min_gain

        self._tiers = []
        for i, (multiple, pct) in enumerate(profit_tiers, 1):
            label = f"止盈+{round((multiple-1)*100)}%卖{round(pct*100)}%"
            self._tiers.append((i, multiple, pct, label))

    @property
    def name(self):
        return (f"V5.2分层仓位(首仓{int(self.first_entry_pct*100)}%→回调加仓→MA5翻滚)")

    @property
    def required_columns(self):
        return ["is_week_end", "weekly_red_metal", "weekly_blue_metal",
                "High", "Low", "Close",
                "week_open", "week_close", "week_open_prev", "week_close_prev",
                "week_ma5", "week_ma10", "week_ma20", "week_ma60",
                "week_ma5_prev", "week_ma10_prev", "week_ma20_prev", "week_ma60_prev"]

    # ═══════════════════════════════════════════════════════════
    # 初始化 & 每日更新
    # ═══════════════════════════════════════════════════════════

    def _init_state(self, pos, row):
        """首次买入后初始化V5.2状态"""
        key = "metal_v52"
        if key in pos:
            return pos[key]

        # 首根买入周K数据（用 prev 列回溯买入周）
        first_o = float(row.get("week_open_prev", row.get("week_open", 0)))
        first_c = float(row.get("week_close_prev", row.get("week_close", 0)))
        # 前一周C: 用买入周的前一周收盘价
        prev_c = float(row.get("week_close_prev", first_c))

        s = {
            "phase": "adding",
            "first_entry_price": pos["avg_cost"],           # 止盈锚点，不随加仓变化
            "first_week_high": max(first_o, first_c),
            "first_week_open": first_o,
            "first_week_min_oc": min(first_o, prev_c),
            "first_high_trail": max(first_o, first_c),   # 7%回撤基准（随新高上移）
            "high_since_entry": max(first_o, first_c),    # 持仓期间最高价
            "minCO_ref": None,                             # 红柱min(C,O)参考
            "stop_anchor": min(first_o, prev_c),           # 止损锚（破首根高+红柱时上移）
            "red_defense": None,                           # 最近红柱min(O, ref(C,1))防线
            "ma5_added": False, "ma10_added": False, "ma20_added": False,
            # 跟踪首次lot是否触发过7%回撤（只卖一次）
            "first_trail_done": False,
            # 跟踪每笔加仓是否已止损
            "ma5_stopped": False, "ma10_stopped": False, "ma20_stopped": False,
            # MA5确认标记：回补后需周K收盘>MA5确认站稳，才允许MA5翻滚减仓
            "ma5_confirmed": True,
            "entry_is_red_metal": first_c > first_o and (first_c - first_o) / first_o >= self.red_ref_min_gain,
            "lot_highs": [max(first_o, first_c)],   # 每lot独立最高价
        }
        for tier, _, _, _ in self._tiers:
            s[f"t{tier}"] = False

        if first_c > first_o and (first_c - first_o) / first_o >= self.red_ref_min_gain:
            s["red_defense"] = min(first_o, prev_c)
        # minCO_ref（加仓防线）用更高门槛，避免普通阳线导致加仓被频繁踢出
        if first_c > first_o and (first_c - first_o) / first_o >= self.minco_ref_min_gain:
            s["minCO_ref"] = min(first_o, first_c)

        pos[key] = s
        return s

    def _update_daily_refs(self, row, s):
        """每日更新：最高价、红柱参考、止损锚"""
        high = float(row["High"])
        if high > s["first_high_trail"]:
            s["first_high_trail"] = high
        if high > s["high_since_entry"]:
            s["high_since_entry"] = high
        # 每lot独立最高价
        for i in range(len(s.get("lot_highs", []))):
            if high > s["lot_highs"][i]:
                s["lot_highs"][i] = high

        # 更新红柱防线
        week_o = float(row.get("week_open", np.nan))
        week_c = float(row.get("week_close", np.nan))
        if not (np.isnan(week_o) or np.isnan(week_c)) and week_o > 0:
            gain = (week_c - week_o) / week_o
            red_metal = int(row.get("weekly_red_metal", 0)) == 1
            if red_metal:
                prev_week_c = float(row.get("week_close_prev", np.nan))
                if not np.isnan(prev_week_c) and prev_week_c > 0:
                    if gain >= self.red_ref_min_gain:
                        s["red_defense"] = min(week_o, prev_week_c)
                    if gain >= self.minco_ref_min_gain:
                        s["minCO_ref"] = min(week_o, week_c)

        # 止损锚上移：破首根最高点 + 新红柱 → 上移到红柱中点
        if high > s["first_week_high"]:
            s["first_week_high"] = high
            red_metal = int(row.get("weekly_red_metal", 0)) == 1
            if red_metal and week_o > 0 and not np.isnan(week_o) and not np.isnan(week_c):
                midpoint = week_c + abs(week_o - week_c) * 0.5
                s["stop_anchor"] = midpoint
                gain2 = (week_c - week_o) / week_o
                if gain2 >= self.minco_ref_min_gain:
                    s["minCO_ref"] = min(week_o, week_c)

    # ═══════════════════════════════════════════════════════════
    # 日线止损（每日检查）
    # ═══════════════════════════════════════════════════════════

    def _check_daily_stops(self, ctx, s):
        """每日检查硬止损（不含7%回撤，已移至周线）"""
        pos = ctx["pos"]
        row = ctx["row"]
        code = ctx["code"]
        date = ctx["date"]
        engine = ctx["engine"]
        close = float(row["Close"])

        # 当前总投入
        current_total = sum(
            l["shares"] * l["cost"] for l in pos.get("_lots", []) if l["shares"] > 0
        )

        # ── 加仓保护：10%硬止损 / 红柱替代 ──
        minco = s.get("minCO_ref")
        if minco is not None and close < minco:
            # 红柱已替代，破红柱 → 全清加仓部分
            if s["ma5_added"] and not s["ma5_stopped"]:
                ctx["sell"](code, row, date, reason="破红柱清MA5加仓", sell_pct=1.0)
                s["ma5_stopped"] = True
                if code not in engine.positions:
                    return
            if s["ma10_added"] and not s["ma10_stopped"]:
                ctx["sell"](code, row, date, reason="破红柱清MA10加仓", sell_pct=1.0)
                s["ma10_stopped"] = True
                if code not in engine.positions:
                    return
            if s["ma20_added"] and not s["ma20_stopped"]:
                ctx["sell"](code, row, date, reason="破红柱清MA20加仓", sell_pct=1.0)
                s["ma20_stopped"] = True
                if code not in engine.positions:
                    return
            return

        # 无红柱时：10%硬止损（仅对加仓部分）
        # 加仓均价 ≈ 各自成本，用simple approach: 如果持仓亏损超过10%且过了加仓阶段
        if s["phase"] == "managing" and current_total > 0:
            cost = pos["avg_cost"]
            if close < cost * (1 - self.add_stop_pct):
                # 加仓部分止损：保留首次3w仓位，减掉加仓部分对应的比例
                first_amount = self.total_budget * self.first_entry_pct
                add_ratio = (current_total - first_amount) / current_total if current_total > 0 else 0
                if add_ratio > 0:
                    ctx["sell"](code, row, date,
                                reason=f"加仓止损-{int(self.add_stop_pct*100)}%",
                                sell_pct=add_ratio)

    # ═══════════════════════════════════════════════════════════
    # 周线逻辑（仅在is_week_end时触发）
    # ═══════════════════════════════════════════════════════════

    def _check_liquidation(self, ctx, s):
        """全清条件"""
        row = ctx["row"]
        code = ctx["code"]
        date = ctx["date"]
        week_c = float(row["week_close"])
        week_o = float(row.get("week_open", 0))
        blue_metal = int(row.get("weekly_blue_metal", 0)) == 1

        # 条件A0: 蓝柱Close < 最近红柱min(O, ref(C,1)) → 破防线全清
        red_defense = s.get("red_defense")
        if blue_metal and red_defense is not None and week_c < red_defense:
            exec_price = week_o if week_o < red_defense else red_defense
            ctx["sell"](code, row, date, reason="V52蓝柱破红防线清仓", sell_pct=1.0,
                        price_override=exec_price)
            return True

        # 条件A: 蓝金属柱 + 蓝柱Open > 首根周K O
        if blue_metal and week_o > s.get("first_week_open", 0):
            ctx["sell"](code, row, date, reason="V52蓝柱清仓", sell_pct=1.0)
            return True

        # 条件B: 无蓝柱 + 周C < min(首根周K O, 前一周C)
        first_week_min_oc = s.get("first_week_min_oc")
        if not blue_metal and first_week_min_oc is not None and week_c < first_week_min_oc:
            ctx["sell"](code, row, date, reason="V52破首根min清仓", sell_pct=1.0)
            return True

        # 条件C: 非红柱买入 → 周线MA5死叉MA10清仓
        if not s.get("entry_is_red_metal"):
            wma5 = row.get("week_ma5")
            wma10 = row.get("week_ma10")
            wma5_p = row.get("week_ma5_prev")
            wma10_p = row.get("week_ma10_prev")
            if all(v is not None and not (isinstance(v, float) and np.isnan(v))
                   for v in [wma5, wma10, wma5_p, wma10_p]):
                if float(wma5) < float(wma10) and float(wma5_p) >= float(wma10_p):
                    ctx["sell"](code, row, date, reason="V52周线MA5死叉MA10清仓", sell_pct=1.0)
                    return True

        return False

    def _check_add_signals(self, ctx, s):
        """回调加仓（仅ADDING阶段）。
        三级独立：MA5→MA10→MA20，每级最多一次。
        MA5加仓后立即切MANAGING（MA5翻滚激活）。"""
        if s["phase"] != "adding":
            return False

        pos = ctx["pos"]
        row = ctx["row"]
        code = ctx["code"]
        date = ctx["date"]
        engine = ctx["engine"]

        if not self._f4(row) or not self._f5(row, s):
            return False

        week_c = float(row["week_close"])
        week_ma5 = row.get("week_ma5")
        week_ma10 = row.get("week_ma10")
        week_ma20 = row.get("week_ma20")
        if any(v is None or (isinstance(v, float) and np.isnan(v))
               for v in [week_ma5, week_ma10, week_ma20]):
            return False

        current_total = sum(
            l["shares"] * l["cost"] for l in pos.get("_lots", []) if l["shares"] > 0
        )

        # MA5回调加仓（最多一次，触发后切MANAGING）
        if not s["ma5_added"] and current_total + self.ma5_add_amount <= self.total_budget:
            if week_c < float(week_ma5):
                ctx["buy_back"](code, row, date,
                                fixed_amount=self.ma5_add_amount,
                                reason="MA5回调加仓")
                s["ma5_added"] = True
                s["phase"] = "managing"
                return True

        # MA10回调加仓（最多一次）
        if not s["ma10_added"] and current_total + self.ma10_add_amount <= self.total_budget:
            if week_c < float(week_ma10):
                ctx["buy_back"](code, row, date,
                                fixed_amount=self.ma10_add_amount,
                                reason="MA10回调加仓")
                s["ma10_added"] = True
                return False

        # MA20回调加仓（最多一次）
        if not s["ma20_added"] and current_total + self.ma20_add_amount <= self.total_budget:
            if week_c < float(week_ma20):
                ctx["buy_back"](code, row, date,
                                fixed_amount=self.ma20_add_amount,
                                reason="MA20回调加仓")
                s["ma20_added"] = True
                return False

        return False

    def _check_ma5_roll(self, ctx, s):
        """MA5翻滚 — 仅MANAGING阶段执行"""
        if s["phase"] != "managing":
            return

        row = ctx["row"]
        code = ctx["code"]
        date = ctx["date"]
        pos = ctx["pos"]
        engine = ctx["engine"]

        week_c = float(row["week_close"])
        week_ma5 = row.get("week_ma5")
        if week_ma5 is None or (isinstance(week_ma5, float) and np.isnan(week_ma5)):
            return

        # MA5确认：回补后首次周C > MA5 → 标记确认
        if not s["ma5_confirmed"] and week_c > float(week_ma5):
            s["ma5_confirmed"] = True

        # 减仓: 周C < 周MA5 → 减总仓位30%（仅在MA5已确认后执行）
        if week_c < float(week_ma5):
            if s["ma5_confirmed"]:
                ctx["sell"](code, row, date,
                            reason=f"MA5翻滚减{int(self.ma5_manage_pct*100)}%",
                            sell_pct=self.ma5_manage_pct,
                            price_override=float(week_ma5))
                if code not in engine.positions:
                    return

        # 回补
        self._check_buyback(ctx, s)

    def _check_buyback(self, ctx, s):
        """MA5回补"""
        row = ctx["row"]
        code = ctx["code"]
        date = ctx["date"]
        pos = ctx["pos"]

        wma5 = row.get("week_ma5")
        wma10 = row.get("week_ma10")
        wma20 = row.get("week_ma20")
        wma60 = row.get("week_ma60")
        wma5_p = row.get("week_ma5_prev")
        wma10_p = row.get("week_ma10_prev")
        wma20_p = row.get("week_ma20_prev")
        wma60_p = row.get("week_ma60_prev")
        close = float(row["Close"])

        needed = [wma5, wma10, wma20, wma60, wma5_p, wma10_p, wma20_p, wma60_p]
        if any(v is None or (isinstance(v, float) and np.isnan(v)) for v in needed):
            return

        # MA5/10 > MA20/60
        if not (wma5 > wma20 and wma5 > wma60 and wma10 > wma20 and wma10 > wma60):
            return
        # 四线全上行
        if not (wma5 > wma5_p and wma10 > wma10_p and wma20 > wma20_p and wma60 > wma60_p):
            return
        # Close 站上 MA5
        if not (close > wma5):
            return

        current_total = sum(
            l["shares"] * l["cost"] for l in pos.get("_lots", []) if l["shares"] > 0
        )
        if current_total + self.ma5_buyback_amount > self.total_budget:
            remaining = self.total_budget - current_total
            if remaining < self.ma5_buyback_amount * 0.5:
                return
            fixed = remaining
        else:
            fixed = self.ma5_buyback_amount

        ctx["buy_back"](code, row, date,
                        fixed_amount=fixed,
                        reason="MA5回补")
        s["ma5_confirmed"] = False  # 回补后需周K收盘>MA5确认站稳

    def _check_profit_tiers(self, ctx, s):
        """分拨止盈 — 每笔买入(lot)独立追踪止盈层级。
        同一周内利润覆盖多层则全部触发，不足100股跳过等清仓。"""

        pos = ctx["pos"]
        row = ctx["row"]
        code = ctx["code"]
        date = ctx["date"]
        engine = ctx["engine"]

        lots = pos.get("_lots", [])
        if not lots:
            return

        # 同步 lot_highs / lot_tiers 与 _lots
        lot_highs = s.setdefault("lot_highs", [])
        while len(lot_highs) < len(lots):
            # 新lot：初始最高价=买入价
            lot_highs.append(lots[len(lot_highs)]["cost"])
        while len(lot_highs) > len(lots):
            lot_highs.pop()

        lot_tiers = s.setdefault("lot_tiers", [])
        while len(lot_tiers) < len(lots):
            lot_tiers.append(0)
        while len(lot_tiers) > len(lots):
            lot_tiers.pop()

        for i, lot in enumerate(lots):
            if lot["shares"] <= 0:
                continue
            cost = lot["cost"]
            if cost <= 0:
                continue

            lot_high = lot_highs[i] if i < len(lot_highs) else s["high_since_entry"]
            profit = (lot_high - cost) / cost

            # 同一周内，利润覆盖几层就触发几层
            while lot_tiers[i] < len(self._tiers):
                tier, multiple, pct, reason = self._tiers[lot_tiers[i]]
                if profit < multiple - 1:
                    break  # 还没到达标，更高层级也不会达标

                # 计算应卖股数
                sell_shares = int(lot["original_shares"] * pct)
                sell_shares = (sell_shares // 100) * 100
                if sell_shares < 100:
                    lot_tiers[i] += 1  # 不足1手，标记跳过
                    continue

                sell_shares = min(sell_shares, lot["shares"])
                sell_shares = (sell_shares // 100) * 100
                if sell_shares < 100:
                    lot_tiers[i] += 1
                    continue

                actual, _ = ctx["sell_from_lot"](code, row, date, i, sell_shares, reason)
                if actual > 0:
                    lot_tiers[i] += 1
                    if code not in engine.positions:
                        return
                else:
                    break  # 卖出失败，停止该lot

    # ═══════════════════════════════════════════════════════════
    # 辅助
    # ═══════════════════════════════════════════════════════════

    def _f4(self, row):
        wma20 = row.get("week_ma20")
        wma20_p = row.get("week_ma20_prev")
        wma60 = row.get("week_ma60")
        wma60_p = row.get("week_ma60_prev")
        for v in [wma20, wma20_p, wma60, wma60_p]:
            if v is None or (isinstance(v, float) and np.isnan(v)):
                return False
        return float(wma60) > float(wma60_p) and float(wma20) > float(wma20_p)

    def _f5(self, row, s):
        week_c = float(row["week_close"])
        ref = s.get("first_week_min_oc")
        return ref is not None and week_c > ref

    # ═══════════════════════════════════════════════════════════
    # 主入口
    # ═══════════════════════════════════════════════════════════

    def _check_weekly_trail_stop(self, ctx, s):
        """周线7%回撤检查 — 仅周五收盘执行，避免周中震仓"""
        if s["first_trail_done"] or s["first_high_trail"] <= 0:
            return

        row = ctx["row"]
        code = ctx["code"]
        date = ctx["date"]
        week_c = float(row["week_close"])

        trail_price = s["first_high_trail"] * (1 - self.first_trail_pct)
        if week_c < trail_price:
            ctx["sell"](code, row, date,
                        reason=f"首次回撤{int(self.first_trail_pct*100)}%减30%",
                        sell_pct=0.30,
                        price_override=trail_price)
            s["first_trail_done"] = True

    def check(self, ctx):
        pos = ctx["pos"]
        row = ctx["row"]
        code = ctx["code"]
        date = ctx["date"]
        engine = ctx["engine"]

        s = self._init_state(pos, row)
        self._update_daily_refs(row, s)

        # 每日：硬止损
        self._check_daily_stops(ctx, s)
        if code not in engine.positions:
            return True

        # 周线：加仓/清仓/翻滚/止盈
        is_we = row.get("is_week_end")
        if is_we:
            if self._check_liquidation(ctx, s):
                return True
            self._check_weekly_trail_stop(ctx, s)
            if code not in engine.positions:
                return True
            just_transitioned = self._check_add_signals(ctx, s)
            if code not in engine.positions:
                return True
            if not just_transitioned:  # MA5加仓当天跳过MA5翻滚
                self._check_ma5_roll(ctx, s)
                if code not in engine.positions:
                    return True
            self._check_profit_tiers(ctx, s)
            if code not in engine.positions:
                return True

        # 兜底
        if pos["shares"] < 100:
            ctx["sell"](code, row, date, reason="不足1手清仓", sell_pct=1.0)
            return True

        return False
