#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板块 RPS 走势图导出到 HTML 文件。"""

from __future__ import annotations

import os
import re

import pandas as pd
import plotly.graph_objects as go
from plotly.offline import plot

from RPS_FINAL_06.config import RpsFinal06Config


class BoardRpsChartExporter:
    """
    【作用】根据板块历史 RPS 序列生成 Plotly 折线图 HTML 文件，写入配置的 charts 目录。

    文件名规则与主报告页前端约定一致，供双击板块打开独立走势图。
    """

    def __init__(self, config: RpsFinal06Config):
        """
        持有配置（主要使用 charts_folder 作为输出目录）。

        参数:
            config: 含 reports/charts 路径的运行时配置。
        """
        self.cfg = config

    @staticmethod
    def build_chart_filename(block_name: str, block_type: str) -> str:
        """
        由板块名称与类型生成安全文件名：`{名称}_{类型}.html`，非法路径字符替换为下划线。

        与 MultiPeriodRpsReportPage 内嵌逻辑保持一致，避免前后端链接错位。
        """
        safe_name = re.sub(r'[\\/*?:"<>|]', "_", str(block_name))
        return f"{safe_name}_{block_type}.html"

    def generate_block_chart_file(self, block_name: str, block_type: str, history_df: pd.DataFrame) -> str:
        """
        绘制 RPS120/60/20/5 四条曲线，输出完整 HTML 页面到 charts 目录。

        参数:
            block_name: 板块显示名。
            block_type: 类型后缀（如 行业/概念），参与文件名。
            history_df: 含「日期」与 RPS 列的分析表子集。

        返回:
            生成的相对文件名（非绝对路径）。
        """
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=history_df["日期"], y=history_df["RPS120"], mode="lines+markers", name="RPS120"))
        fig.add_trace(go.Scatter(x=history_df["日期"], y=history_df["RPS60"], mode="lines+markers", name="RPS60"))
        fig.add_trace(go.Scatter(x=history_df["日期"], y=history_df["RPS20"], mode="lines+markers", name="RPS20"))
        fig.add_trace(go.Scatter(x=history_df["日期"], y=history_df["RPS5"], mode="lines+markers", name="RPS5"))

        fig.update_xaxes(
            rangeselector=dict(
                buttons=[
                    dict(count=1, label="1月", step="month", stepmode="backward"),
                    dict(count=3, label="3月", step="month", stepmode="backward"),
                    dict(count=6, label="6月", step="month", stepmode="backward"),
                    dict(step="all", label="全部"),
                ]
            ),
            rangeslider=dict(visible=True),
            type="date",
        )
        fig.update_layout(
            title=f"{block_name} ({block_type}) RPS走势",
            xaxis_title="日期",
            yaxis_title="RPS值",
            height=450,
            hovermode="x unified",
            template="plotly_white",
            margin=dict(l=40, r=40, t=50, b=40),
        )

        filename = self.build_chart_filename(block_name, block_type)
        path = os.path.join(self.cfg.charts_folder, filename)
        # 使用 inline 模式，确保 file:// 本地打开也能渲染（不依赖外网 CDN）
        html = plot(fig, output_type="div", include_plotlyjs=True, show_link=False)
        with open(path, "w", encoding="utf-8") as f:
            f.write(
                f"<!DOCTYPE html><html><head><meta charset='UTF-8'><title>{block_name} RPS走势</title></head>"
                f"<body style='margin:0;padding:20px;font-family:Arial'>{html}</body></html>"
            )
        return filename

    def render_all_visible_block_charts(self, analysis_df: pd.DataFrame):
        """
        遍历分析长表中曾出现的全部板块名称，为每个板块生成一张走势图。

        覆盖「页面可见」的全部板块，避免仅最新池成员有图、历史行双击无文件的问题。

        参数:
            analysis_df: build_report_context 产出的 analysis_df（含 名称/类型/日期/RPS 列）。
        """
        if analysis_df is None or analysis_df.empty:
            return
        all_names = set(analysis_df["名称"].dropna().astype(str).tolist())
        for name in all_names:
            sub = analysis_df[analysis_df["名称"] == name].sort_values("日期")
            # 允许单日数据也生成图，避免表格可见但双击无 chart 文件
            if len(sub) < 1:
                continue
            block_type = sub["类型"].iloc[0] if not sub.empty else ""
            self.generate_block_chart_file(name, block_type, sub)


