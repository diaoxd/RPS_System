#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令行入口：``python -m RPS_FINAL_06`` 时加载编排器并生成完整报告。"""

from RPS_FINAL_06.multi_period_rps_report_runner import MultiPeriodRpsReportRunner


def main() -> None:
    """构造 ``MultiPeriodRpsReportRunner`` 并执行 ``run()``，等同单文件版 ``main()``。"""
    MultiPeriodRpsReportRunner().run()


if __name__ == "__main__":
    main()
