# -*- coding: utf-8 -*-
"""
卖出规则子策略注册表

切换策略：改 trade_sim.py 顶部 SELL_RULE = "<key>"（或命令行 --rule <key>）。
新增子策略：在 backtest/sell_rules/ 下新建一个 <name>.py，暴露以下接口即可自动被识别：

    NAME            : str  策略中文名（展示用）
    CLEAR_REASONS   : tuple  全清型卖出原因（这些 reason 卖出时强制清空全部剩余仓位）
    HAS_REBUY       : bool  是否启用「破MA10清仓后再买回」主循环逻辑
    REBUY_REASON    : str   触发再买回记录的全清 reason（仅 HAS_REBUY=True 时用）
    init_fields()   : dict  持仓初始化额外字段（如 tp_done/tp_locked/half_*_done）
    check_position(pos, row, day) : (卖出股数, 卖出价, 原因) 或 (0, None, None)

常量（STOP_LOSS/PULLBACK_DROP/PROFIT_TAKE_TIERS/LOCK_GAIN 等）各自在子策略文件内定义，保持自包含。
"""
import importlib

REGISTRY = {
    "v12_baseline": "V12基线（破MA5清仓双锁 + 定额止盈+10%/+20%）",
    "ma10_clear": "破MA10清仓 + 再买回 + 破MA5减半",
    "v12b_partial": "方案B（锁利卖1/3 + 8%回撤跟踪）",
    "v12c_upper_shadow": "V12c长上影（基线 + 周线长上影线提前清仓）",
}


def get_rule(name):
    if name not in REGISTRY:
        raise ValueError(f"未知子策略 {name}，可选：{list(REGISTRY)}")
    return importlib.import_module(f"sell_rules.{name}")


def list_rules():
    return dict(REGISTRY)
