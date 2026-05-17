# RPS板块轮动 + 多因子选股回测 · 开发任务

## 总体策略

```
买入 = (F1 AND F2 AND F3)    ← 第一类回测
    or (F4 AND F5)           ← 第二类回测

卖出 = 跌破5日线 or 移动止损(从最高点回落X%)
```

---

## ✅ 第一阶段：F1+F2+F3 回测

### 任务清单

- [ ] **1.1 因子F1: 均线严格做多**
  - 条件: `MA5 > MA10 > MA20 > MA60` AND 四条均线斜率均>0
  - 文件: `factors/factor_calculator.py` → `calc_factor_ma_slope()`

- [ ] **1.2 因子F2: 涨停基因**
  - 条件: 近20天内 `max(close/ref(close,1)) ≥ 1.098` (涨停)
  - 文件: `factors/factor_calculator.py` → `calc_factor_limit_up()`

- [ ] **1.3 因子F3: 5日线之上**
  - 条件: `close > MA5`
  - 文件: `factors/factor_calculator.py` → `calc_factor_above_ma5()`

- [ ] **1.4 策略实现: `rps_factor_strategy.py`**
  - 买入: `F1 AND F2 AND F3` (三个因子列全True时买入)
  - 卖出: `close < MA5` (跌破5日线)
  - 继承 `bt.Strategy`

- [ ] **1.5 数据适配: `backtest/factor_feed.py`**
  - 注册F1/F2/F3因子列到FactorPandasData

- [ ] **1.6 运行入口: `run_f1f2f3.py`**
  - 指定股票列表、时间区间
  - 调用现有DataLoader加载数据 → FactorCalculator计算因子 → 回测

- [ ] **1.7 回测结果分析**
  - 总收益率 / 年化收益率 / 胜率 / 最大回撤 / 交易次数
  - 输出交易明细CSV

---

## ⏳ 第二阶段：F4+F5 回测

- [ ] **2.1 因子F4: EMV多头**
  - 条件: EMV连续3天在0轴上方
  - 文件: `factors/factor_calculator.py` → `calc_factor_emv()`

- [ ] **2.2 因子F5: DMI强趋势**
  - 条件: `ADX > 25` AND EMV连续3天0轴
  - 文件: `factors/factor_calculator.py` → `calc_factor_dmi()`

- [ ] **2.3 策略实现: 复用 `rps_factor_strategy.py`**
  - 买入: `F4 AND F5`
  - 卖出: `close < MA5` (跌破5日线)

- [ ] **2.4 运行入口: `run_f4f5.py`**
  - 与第一阶段共用因子计算、策略基类

---

## 📌 后续优化

- [ ] **3.1 加入移动止损**
  - 从持仓最高价回落X%时卖出（参数可配置）

- [ ] **3.2 板块池前置筛选**
  - 从板块RPS数据→核心/趋势/新生池→映射个股→再跑因子

- [ ] **3.3 合并策略**
  - `(F1&F2&F3) OR (F4&F5)` 综合回测

---

## 进度记录

| 日期 | 阶段 | 状态 |
|------|------|------|
| — | F1+F2+F3 因子开发 | 🔴 未开始 |
| — | F1+F2+F3 回测运行 | 🔴 未开始 |
