#!/bin/bash
cd /c/tool/RPS市场分析系统
LOG=/c/tool/RPS市场分析系统/bt_framework/examples/strategies/limit_up_pullback/backtest/ablation_log.txt
> "$LOG"
for combo in "none:100000" "fake:100000" "dynamic:200000" "weekly:100000" "zhaban:100000" "all:200000"; do
  flags=${combo%%:*}
  pos=${combo##*:}
  echo "===== $flags (pos=$pos) =====" | tee -a "$LOG"
  PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/trade_sim.py 7.3.2 "$pos" 1000000 100 "$flags" 2>&1 | tee -a "$LOG"
  echo "--- 写 Redis: abl_$flags ---" | tee -a "$LOG"
  PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_limit_pullback_to_redis.py "abl_$flags" "trades_$flags.pkl" 2>&1 | tee -a "$LOG"
  echo "" >> "$LOG"
done
echo "===== ALL DONE =====" >> "$LOG"
