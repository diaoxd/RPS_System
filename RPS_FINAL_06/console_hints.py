#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""控制台运行前提示（run06 等）。"""

from __future__ import annotations

# Windows 10+ 控制台默认支持 ANSI（需启用虚拟终端处理）；未着色时仍为可读纯文本
_RED = "\033[91m"
_RESET = "\033[0m"


def print_run06_preparation_hints() -> None:
    """在生成报告/入库流程开始前打印【准备提示】（红色）。"""
    lines = (
        "【准备提示】",
        "1、下载通达信扩展数据[个股rps、板块rps、换手率];",
        "2、下载通达信前复权个股数据；",
        "3、把前复权数据要拷贝到1day下去覆盖原来的前复权数据"
        "4、启动通达信专业研究版并登录；",
        "5、如果数据库没有做增量入库，需要把库中数据都删除；",
        "6、生成完数据后，需要命令行启动\"python web_app.py\";",
    )
    for line in lines:
        print(f"{_RED}{line}{_RESET}")
