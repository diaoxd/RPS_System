#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
通达信导出日线首列日期解析（避免逐行 pd.to_datetime）。
"""

from __future__ import annotations


class TdxExportDateParser:
    """
    【作用】解析通达信「日线导出」文件中的日期字段，转为整数 YYYYMMDD，供前复权涨幅等计算使用。

    避免对整表使用 pandas.to_datetime，以提升大文件扫描性能。
    """

    @staticmethod
    def parse_to_yyyymmdd_int(date_text: str) -> int | None:
        """
        将一行文本中的日期部分解析为 YYYYMMDD 整数；无法识别时返回 None。

        支持：YYYY-MM-DD、带时间后缀、纯 8 位数字串；非法或空串返回 None。

        参数:
            date_text: 导出文件数据行首列或等价位上的原始字符串。
        """
        s = (date_text or "").strip()
        if not s:
            return None
        if " " in s:
            s = s.split()[0].strip()
        s = s.replace("/", "-")
        if len(s) >= 10 and s[4] == "-" and s[7] == "-":
            try:
                y = int(s[0:4])
                m = int(s[5:7])
                d = int(s[8:10])
                if 1990 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31:
                    return y * 10000 + m * 100 + d
            except Exception:
                return None
        if len(s) == 8 and s.isdigit():
            v = int(s)
            if 19900000 < v < 21000000:
                return v
        return None
