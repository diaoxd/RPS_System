# -*- coding: utf-8 -*-
"""导出涨停候选 → kline-web 前端数据文件（涨停锚点展示）。

读取 candidates.pkl（code/limit_date/gene/tier），按 code 聚合，输出 JS 全局变量：
    var LIMIT_UP_CANDIDATES = { "600519": [{"limit_date":"2024-12-02","gene":"single","tier":"deep"}, ...] }

code 去掉 SH/SZ/BJ 前缀（前端 _getCurrentCode() 返回 6 位代码）。
limit_date 格式化为 YYYY-MM-DD（与前端日线 day 字段一致）。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/select/export_candidates_to_kline.py
"""
import json
import os

import pandas as pd

CAND = r"c:\tool\RPS市场分析系统\bt_framework\examples\strategies\limit_up_pullback\select\candidates.pkl"
OUT = r"c:\tool\RPS市场分析系统\回测\display\kline-web\js\data\limit-up-candidates.js"


def strip_prefix(code: str) -> str:
    c = str(code).upper()
    for p in ("SH", "SZ", "BJ"):
        if c.startswith(p):
            return c[len(p):]
    return c


def main():
    cand = pd.read_pickle(CAND)
    if len(cand) == 0:
        print("候选为空，跳过")
        return

    agg = {}
    for _, r in cand.iterrows():
        code = strip_prefix(r["code"])
        agg.setdefault(code, []).append({
            "limit_date": pd.Timestamp(r["limit_date"]).strftime("%Y-%m-%d"),
            "gene": r["gene"],
            "tier": r["tier"],
        })

    # 每个 code 内按涨停日升序
    for code in agg:
        agg[code].sort(key=lambda x: x["limit_date"])

    js = "// 涨停候选锚点数据（由 export_candidates_to_kline.py 自动生成，勿手改）\n"
    js += "// code(6位) -> [{limit_date, gene, tier}]，gene: single/double，tier: deep/mid/shallow\n"
    js += "var LIMIT_UP_CANDIDATES = " + json.dumps(agg, ensure_ascii=False, indent=2) + ";\n"

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(js)

    total = sum(len(v) for v in agg.values())
    print(f"完成：{len(agg)} 只股票，{total} 个涨停锚点")
    print(f"  已保存 → {OUT}")


if __name__ == "__main__":
    main()
