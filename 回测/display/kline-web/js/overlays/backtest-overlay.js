// 回测买卖点叠加层模块
// 在 K 线图上标注回测交易记录的买卖点

var BacktestOverlay = {
    enabled: true,
    chart: null,

    // 缓存：股票代码 → dateIndexMap
    _dateIndexCache: {},
    _cacheStockCode: null,

    init: function (chart) {
        this.chart = chart;
    },

    // 构建日期→K线索引映射（仅在切换股票时重建）
    _ensureDateIndex: function () {
        if (!this.chart || !this.chart.candles) return;
        var code = this.chart.currentStockCode;
        if (code === this._cacheStockCode) return;

        this._dateIndexCache = {};
        var candles = this.chart.candles;
        for (var i = 0; i < candles.length; i++) {
            var d = candles[i].day || candles[i].date || '';
            if (d) {
                var key = String(d).trim();
                if (key.indexOf('-') > -1) {
                    this._dateIndexCache[key] = i;
                } else if (key.length === 8) {
                    key = key.substring(0, 4) + '-' + key.substring(4, 6) + '-' + key.substring(6, 8);
                    this._dateIndexCache[key] = i;
                }
            }
        }
        this._cacheStockCode = code;
    },

    _getCandleIndex: function (dateStr) {
        this._ensureDateIndex();
        return this._dateIndexCache[dateStr];
    },

    _isVisible: function (index) {
        if (index === undefined || index === null) return false;
        var cw = this.chart.currentCandleWidth || 6;
        var w = this.chart.canvas.width;
        var x = index * cw + cw / 2 + this.chart.offsetX;
        return x >= -cw && x <= w + cw;
    },

    _getX: function (index) {
        var cw = this.chart.currentCandleWidth || 6;
        return index * cw + cw / 2 + this.chart.offsetX;
    },

    render: function (ctx) {
        if (!this.enabled) return;
        if (!this.chart || !this.chart.candles || this.chart.candles.length === 0) return;
        if (this.chart.currentPeriod !== 'daily') return;

        var rawCode = this.chart.currentStockCode;
        if (!rawCode) return;

        var code = rawCode.replace(/^(sh|sz|bj)/i, '');
        this._ensureDateIndex();

        this._renderProtAdj(ctx);

        if (typeof BACKTEST_TRADES !== 'undefined') {
            this._renderTrades(ctx, code);
        }

        this._drawLegend(ctx);
    },

    _renderTrades: function (ctx, code) {
        var stockData = BACKTEST_TRADES[code];
        if (!stockData || !stockData.daily || stockData.daily.length === 0) return;

        var trades = stockData.daily;
        var chart = this.chart;
        var cw = chart.currentCandleWidth || 6;
        var offsetX = chart.offsetX || 0;

        // 一笔买入后续所有卖出都与之配对（分层仓位管理：一次买入→多次减仓→最终清仓）
        // 每个卖出记录包含 buy_date/buy_price 用于精确匹配买入
        var pairs = [];
        var buyMap = {};  // key: "date_price" → buy entry
        for (var i = 0; i < trades.length; i++) {
            var t = trades[i];
            if (t.type === 'buy') {
                var bk = t.date + '_' + t.price;
                buyMap[bk] = t;
            } else if (t.type === 'sell') {
                var sk = (t.buy_date || '') + '_' + (t.buy_price || '');
                var matchedBuy = buyMap[sk];
                if (matchedBuy) {
                    pairs.push({ buy: matchedBuy, sell: t });
                }
            }
        }

        // 跟踪同日期叠加标记数量，用于偏移避免重叠
        var dateOffset = {};  // key: "date_type" → count
        var drawnBuys = {};   // key: "date_price" → true (每个买入只画一次)

        for (var p = 0; p < pairs.length; p++) {
            var buy = pairs[p].buy;
            var sell = pairs[p].sell;

            var buyIdx = this._getCandleIndex(buy.date);
            var sellIdx = this._getCandleIndex(sell.date);

            if (buyIdx === undefined || sellIdx === undefined) continue;

            var buyVisible = this._isVisible(buyIdx);
            var sellVisible = this._isVisible(sellIdx);

            if (!buyVisible && !sellVisible) continue;

            var buyX = this._getX(buyIdx);
            var sellX = this._getX(sellIdx);
            var buyY = chart.priceToCanvasY(buy.price);
            var sellY = chart.priceToCanvasY(sell.price);

            // 把买入的 total_shares 传给卖出（无论 buy 是否可见都需要）
            sell._buyTotalShares = buy.total_shares || 0;

            // 同日期卖出叠加：圆点保持在真实价格位置，只把标签框上下错开
            var sellOffKey = sell.date + '_sell';
            var sellStack = dateOffset[sellOffKey] || 0;
            dateOffset[sellOffKey] = sellStack + 1;

            var win = sell.pnl_pct > 0;

            // 连接线（始终在真实价格位置之间）
            if (buyVisible || sellVisible) {
                ctx.save();
                ctx.strokeStyle = win ? 'rgba(102, 187, 106, 0.4)' : 'rgba(239, 83, 80, 0.4)';
                ctx.lineWidth = 1;
                ctx.setLineDash([4, 4]);
                ctx.beginPath();
                ctx.moveTo(buyX, buyY);
                ctx.lineTo(sellX, sellY);
                ctx.stroke();
                ctx.setLineDash([]);
                ctx.restore();
            }

            // 买入标记：同日期+同价格的买入只画一次
            var buyKey = buy.date + '_' + buy.price;
            if (buyVisible && !drawnBuys[buyKey]) {
                this._drawBuyMarker(ctx, buyX, buyY, buy, cw, 0);
                drawnBuys[buyKey] = true;
            }

            if (sellVisible) {
                this._drawSellMarker(ctx, sellX, sellY, sell, cw, sellStack);
            }
        }

        // 绘制未配对的买入（无对应卖出的持仓）
        for (var bk in buyMap) {
            if (drawnBuys[bk]) continue;
            var soloBuy = buyMap[bk];
            var soloIdx = this._getCandleIndex(soloBuy.date);
            if (soloIdx === undefined) continue;
            if (!this._isVisible(soloIdx)) continue;
            var soloX = this._getX(soloIdx);
            var soloY = chart.priceToCanvasY(soloBuy.price);
            this._drawBuyMarker(ctx, soloX, soloY, soloBuy, cw, 0);
        }
    },

    // ── 买入/加仓标记 ──
    // sub_type: "buy"=初始买入(红), "add"=加仓/回补(红+加字)
    _drawBuyMarker: function (ctx, x, y, buyInfo, cw, stackIndex) {
        var dotR = 9;
        var labelH = 42;
        var arrowLen = 32;
        var stackGap = labelH + 6;
        var si = stackIndex || 0;
        var subType = buyInfo.sub_type || 'buy';
        var isAdd = (subType === 'add');

        // 买/加都用红色系
        var mainColor = '#ef4444';
        var glowColor = 'rgba(239, 68, 68, 0.8)';

        ctx.save();

        // 圆点（始终在真实价格位置）
        ctx.fillStyle = mainColor;
        ctx.shadowColor = glowColor;
        ctx.shadowBlur = 10;
        ctx.beginPath();
        ctx.arc(x, y, dotR, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;

        // 图标：初始买入=无额外图标, 加仓=白色"+"
        if (isAdd) {
            ctx.strokeStyle = '#ffffff';
            ctx.lineWidth = 2.5;
            ctx.beginPath();
            ctx.moveTo(x - 3, y);
            ctx.lineTo(x + 3, y);
            ctx.moveTo(x, y - 3);
            ctx.lineTo(x, y + 3);
            ctx.stroke();
        }

        // 标签文本: "买 21825股 @4.12" 或 "加 5000股 @4.50"
        var totalShares = buyInfo.total_shares || 0;
        var labelText;
        if (totalShares > 0) {
            var sharesStr = totalShares >= 10000 ? (totalShares / 10000).toFixed(1) + '万' : totalShares.toString();
            labelText = sharesStr + '股 @' + buyInfo.price.toFixed(2);
        } else {
            var buyReason = buyInfo.reason || '';
            labelText = buyReason.length > 16 ? buyReason.substring(0, 15) + '...' : buyReason;
        }

        ctx.font = 'bold 13px sans-serif';
        var tw = ctx.measureText(labelText).width;
        var lw = tw + 28;
        var lx = x - lw / 2;
        // 标签框逐层向上叠加（圆点位置不变）
        var ly = y - dotR - arrowLen - labelH - si * stackGap;

        // 约束不出画布
        if (lx < 4) lx = 4;
        if (lx + lw > ctx.canvas.width - 4) lx = ctx.canvas.width - 4 - lw;
        if (ly < 4) ly = y + dotR + arrowLen + si * stackGap;

        // 箭头线
        ctx.strokeStyle = mainColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x, y - dotR);
        ctx.lineTo(x, ly + labelH);
        ctx.stroke();

        // 箭头三角形
        ctx.fillStyle = mainColor;
        ctx.beginPath();
        ctx.moveTo(x, y - dotR);
        ctx.lineTo(x - 5, y - dotR - 8);
        ctx.lineTo(x + 5, y - dotR - 8);
        ctx.closePath();
        ctx.fill();

        // 标签框
        var r = 5;
        ctx.fillStyle = 'rgba(0, 0, 0, 0.88)';
        ctx.strokeStyle = mainColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(lx + r, ly);
        ctx.lineTo(lx + lw - r, ly);
        ctx.arcTo(lx + lw, ly, lx + lw, ly + r, r);
        ctx.lineTo(lx + lw, ly + labelH - r);
        ctx.arcTo(lx + lw, ly + labelH, lx + lw - r, ly + labelH, r);
        ctx.lineTo(lx + r, ly + labelH);
        ctx.arcTo(lx, ly + labelH, lx, ly + labelH - r, r);
        ctx.lineTo(lx, ly + r);
        ctx.arcTo(lx, ly, lx + r, ly, r);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();

        // 前缀标签：买/加
        ctx.fillStyle = mainColor;
        ctx.font = 'bold 15px sans-serif';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        var prefix = isAdd ? '加' : '买';
        ctx.fillText(prefix, lx + 8, ly + labelH / 2);

        // 原因文字
        ctx.fillStyle = '#ffffff';
        ctx.font = 'bold 13px sans-serif';
        ctx.fillText(labelText, lx + 30, ly + labelH / 2);

        ctx.restore();
    },

    // ── 卖出/减仓标记 ──
    // sub_type: "sell"=清仓(绿), "sub"=减仓(绿+减字)
    _drawSellMarker: function (ctx, x, y, sellInfo, cw, stackIndex) {
        var dotR = 9;
        var labelH = 42;
        var arrowLen = 32;
        var stackGap = labelH + 6;
        var si = stackIndex || 0;
        var subType = sellInfo.sub_type || 'sell';
        var isSub = (subType === 'sub');

        // 卖/减都用绿色系
        var mainColor = '#22c55e';
        var glowColor = 'rgba(34, 197, 94, 0.8)';

        ctx.save();

        // 圆点（始终在真实价格位置）
        ctx.fillStyle = mainColor;
        ctx.shadowColor = glowColor;
        ctx.shadowBlur = 10;
        ctx.beginPath();
        ctx.arc(x, y, dotR, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;

        // 图标：清仓="×", 减仓="-"
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        if (isSub) {
            // 减仓：白色"-"横线
            ctx.moveTo(x - 3, y);
            ctx.lineTo(x + 3, y);
        } else {
            // 清仓：白色"×"
            ctx.moveTo(x - 3, y - 3);
            ctx.lineTo(x + 3, y + 3);
            ctx.moveTo(x + 3, y - 3);
            ctx.lineTo(x - 3, y + 3);
        }
        ctx.stroke();

        // 标签文本: "减30% +6.8% @4.40" 或 "清仓 +30.5% @5.38"
        var matchedShares = sellInfo.matched_shares || 0;
        var buyTotalShares = sellInfo._buyTotalShares || 0;
        var pnlStr = (sellInfo.pnl_pct >= 0 ? '+' : '') + sellInfo.pnl_pct.toFixed(1) + '%';
        var labelText;
        if (isSub && buyTotalShares > 0 && matchedShares > 0) {
            var sellPct = (matchedShares / buyTotalShares * 100).toFixed(0);
            labelText = '减' + sellPct + '% ' + pnlStr + ' @' + sellInfo.price.toFixed(2);
        } else if (!isSub) {
            labelText = '清仓 ' + pnlStr + ' @' + sellInfo.price.toFixed(2);
        } else {
            var sellReason = sellInfo.reason || '';
            labelText = pnlStr + ' ' + sellReason;
            if (labelText.length > 20) labelText = labelText.substring(0, 19) + '...';
        }

        ctx.font = 'bold 13px sans-serif';
        var tw = ctx.measureText(labelText).width;
        var lw = tw + 28;
        var lx = x - lw / 2;
        // 标签框逐层向下叠加（圆点位置不变）
        var ly = y + dotR + arrowLen + si * stackGap;

        // 约束不出画布
        if (lx < 4) lx = 4;
        if (lx + lw > ctx.canvas.width - 4) lx = ctx.canvas.width - 4 - lw;
        if (ly + labelH > ctx.canvas.height - 4) ly = y - dotR - arrowLen - labelH - si * stackGap;

        // 箭头线
        ctx.strokeStyle = mainColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x, y + dotR);
        ctx.lineTo(x, ly);
        ctx.stroke();

        // 箭头三角形
        ctx.fillStyle = mainColor;
        ctx.beginPath();
        ctx.moveTo(x, y + dotR);
        ctx.lineTo(x - 5, y + dotR + 8);
        ctx.lineTo(x + 5, y + dotR + 8);
        ctx.closePath();
        ctx.fill();

        // 标签框
        var r = 5;
        ctx.fillStyle = 'rgba(0, 0, 0, 0.88)';
        ctx.strokeStyle = mainColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(lx + r, ly);
        ctx.lineTo(lx + lw - r, ly);
        ctx.arcTo(lx + lw, ly, lx + lw, ly + r, r);
        ctx.lineTo(lx + lw, ly + labelH - r);
        ctx.arcTo(lx + lw, ly + labelH, lx + lw - r, ly + labelH, r);
        ctx.lineTo(lx + r, ly + labelH);
        ctx.arcTo(lx, ly + labelH, lx, ly + labelH - r, r);
        ctx.lineTo(lx, ly + r);
        ctx.arcTo(lx, ly, lx + r, ly, r);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();

        // 标签文字（已包含全部信息：动作+百分比+盈亏+价格）
        ctx.fillStyle = '#ffffff';
        ctx.font = 'bold 13px sans-serif';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(labelText, lx + 8, ly + labelH / 2);

        ctx.restore();
    },

    // 渲染 PROT_ADJ 修正止盈线
    _renderProtAdj: function (ctx) {
        if (!this.chart || !this.chart.candles || this.chart.candles.length === 0) return;
        if (this.chart.currentPeriod !== 'daily') return;
        if (typeof PROT_ADJ_DATA === 'undefined') return;

        var rawCode = this.chart.currentStockCode;
        if (!rawCode) return;
        var code = rawCode.replace(/^(sh|sz|bj)/i, '');
        var dateMap = PROT_ADJ_DATA[code];
        if (!dateMap) return;

        this._ensureDateIndex();
        var chart = this.chart;
        var cw = chart.currentCandleWidth || 6;
        var offsetX = chart.offsetX || 0;
        var candles = chart.candles;

        ctx.save();
        ctx.strokeStyle = 'rgba(168, 85, 247, 0.7)';
        ctx.lineWidth = 1.5;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();

        var firstPoint = true;
        var count = 0;
        for (var i = 0; i < candles.length; i++) {
            var d = candles[i].day || candles[i].date || '';
            var key = String(d).trim();
            if (key.indexOf('-') === -1 && key.length === 8) {
                key = key.substring(0, 4) + '-' + key.substring(4, 6) + '-' + key.substring(6, 8);
            }
            var protVal = dateMap[key];
            if (protVal === undefined) continue;

            var cx = i * cw + cw / 2 + offsetX;
            var cy = chart.priceToCanvasY(protVal);
            if (cy === null || cy < 0 || cy > chart.canvas.height) continue;

            if (firstPoint) {
                ctx.moveTo(cx, cy);
                firstPoint = false;
            } else {
                ctx.lineTo(cx, cy);
            }
            count++;
        }
        if (count > 0) {
            ctx.stroke();
        }
        ctx.setLineDash([]);
        ctx.restore();

        if (count > 0) {
            ctx.save();
            ctx.font = '10px monospace';
            ctx.textAlign = 'right';
            ctx.textBaseline = 'bottom';
            ctx.fillStyle = 'rgba(168, 85, 247, 0.9)';
            ctx.fillText('PROT_ADJ', chart.canvas.width - 12, chart.canvas.height - 10);
            ctx.restore();
        }
    },

    _drawLegend: function (ctx) {
        var x = this.chart.canvas.width - 150;
        var y = 40;
        ctx.save();
        ctx.fillStyle = 'rgba(0, 0, 0, 0.7)';
        ctx.strokeStyle = '#4B5563';
        ctx.lineWidth = 1;
        ctx.fillRect(x - 6, y - 2, 140, 40);
        ctx.strokeRect(x - 6, y - 2, 140, 40);

        ctx.font = '12px sans-serif';
        ctx.textAlign = 'left';

        ctx.fillStyle = '#ef4444';
        ctx.fillText('● 买入', x + 2, y + 14);
        ctx.fillStyle = '#22c55e';
        ctx.fillText('● 卖出', x + 70, y + 14);

        ctx.font = '10px sans-serif';
        ctx.fillStyle = '#22c55e';
        ctx.fillText('盈', x + 14, y + 32);
        ctx.fillStyle = '#ef4444';
        ctx.fillText('亏', x + 50, y + 32);

        ctx.restore();
    },

    hitTest: function (mouseX, mouseY) {
        if (!this.enabled || !this.chart || this.chart.currentPeriod !== 'daily') return null;
        if (typeof BACKTEST_TRADES === 'undefined') return null;

        var rawCode = this.chart.currentStockCode;
        var code = rawCode.replace(/^(sh|sz|bj)/i, '');
        var stockData = BACKTEST_TRADES[code];
        if (!stockData || !stockData.daily) return null;

        var threshold = 15;
        var closest = null;
        var closestDist = threshold;

        var trades = stockData.daily;
        for (var i = 0; i < trades.length; i++) {
            var t = trades[i];
            var idx = this._getCandleIndex(t.date);
            if (idx === undefined) continue;
            if (!this._isVisible(idx)) continue;

            var px = this._getX(idx);
            var py = this.chart.priceToCanvasY(t.price);
            var dist = Math.sqrt((mouseX - px) * (mouseX - px) + (mouseY - py) * (mouseY - py));

            if (dist < closestDist) {
                closestDist = dist;
                closest = t;
            }
        }
        return closest;
    },

    _getBlockRpsForStock: function (stockCode, dateStr) {
        if (typeof BLOCK_STOCK_MAP === 'undefined' || typeof BLOCK_RPS_BY_DATE === 'undefined') return [];
        var blocks = BLOCK_STOCK_MAP[stockCode];
        if (!blocks || blocks.length === 0) return [];

        var result = [];
        for (var i = 0; i < blocks.length; i++) {
            var b = blocks[i];
            var rpsDateMap = BLOCK_RPS_BY_DATE[b.code];
            var rpsValues = rpsDateMap ? rpsDateMap[dateStr] : null;
            result.push({
                code: b.code,
                name: b.name,
                r20: rpsValues ? rpsValues.r20 : null,
                r60: rpsValues ? rpsValues.r60 : null,
                r120: rpsValues ? rpsValues.r120 : null,
            });
        }
        result.sort(function (a, b) {
            var va = a.r20 != null ? a.r20 : -1;
            var vb = b.r20 != null ? b.r20 : -1;
            return vb - va;
        });
        return result;
    },

    renderTooltip: function (ctx) {
        if (!this.enabled || !this.chart || this.chart.currentPeriod !== 'daily') return;
        if (!this.chart.isMouseOverCanvas) return;
        if (typeof BACKTEST_TRADES === 'undefined') return;

        var mouseX = this.chart.mouseX;
        var mouseY = this.chart.mouseY;
        if (mouseX == null || mouseY == null) return;

        var trade = this.hitTest(mouseX, mouseY);
        if (!trade) return;

        var rawCode = this.chart.currentStockCode;
        var code = rawCode.replace(/^(sh|sz|bj)/i, '');

        var blockRpsList = this._getBlockRpsForStock(code, trade.date);

        var lines = [];
        var isBuy = trade.type === 'buy';
        var subType = trade.sub_type || (isBuy ? 'buy' : 'sell');

        // 操作类型中文名
        var typeNames = { buy: '买入', add: '加仓', sell: '清仓', sub: '减仓' };
        var typeName = typeNames[subType] || (isBuy ? '买入' : '卖出');
        var typeColor = isBuy ? '#ef4444' : '#22c55e';
        var arrow = isBuy ? '▼' : '▲';

        lines.push({ text: arrow + ' ' + typeName + '  ' + trade.date, color: typeColor });
        lines.push({ text: '价格: ' + trade.price.toFixed(2), color: '#ffffff' });

        if (isBuy) {
            if (trade.reason) {
                lines.push({ text: '原因: ' + trade.reason, color: '#fca5a5' });
            }
        } else {
            var pnlSign = trade.pnl_pct >= 0 ? '+' : '';
            var pnlColor = trade.pnl_pct >= 0 ? '#22c55e' : '#ef4444';
            lines.push({ text: '收益: ' + pnlSign + trade.pnl_pct.toFixed(2) + '%  持仓' + trade.hold_days + '天', color: pnlColor });
            if (trade.reason) {
                lines.push({ text: '原因: ' + trade.reason, color: '#86efac' });
            }
        }

        var detail = trade.reason_detail;
        if (detail) {
            lines.push({ text: '── 详解 ──', color: '#f59e0b' });
            if (isBuy && typeof detail === 'object') {
                var keys = Object.keys(detail);
                for (var k = 0; k < keys.length; k++) {
                    var key = keys[k];
                    lines.push({ text: key, color: '#fca5a5' });
                    lines.push({ text: '  ' + detail[key], color: '#9ca3af' });
                }
            } else if (!isBuy && typeof detail === 'string') {
                lines.push({ text: detail, color: '#86efac' });
            }
        }

        if (blockRpsList.length > 0) {
            lines.push({ text: '── 板块RPS ──', color: '#6b7280' });
            for (var i = 0; i < blockRpsList.length; i++) {
                var br = blockRpsList[i];
                var r20Str = br.r20 != null ? br.r20.toFixed(1) : '--';
                var r60Str = br.r60 != null ? br.r60.toFixed(1) : '--';
                var r120Str = br.r120 != null ? br.r120.toFixed(1) : '--';

                var r20Color = br.r20 >= 90 ? '#ef4444' : (br.r20 >= 80 ? '#f59e0b' : '#9ca3af');
                var r60Color = br.r60 >= 90 ? '#ef4444' : (br.r60 >= 80 ? '#f59e0b' : '#9ca3af');
                var r120Color = br.r120 >= 90 ? '#ef4444' : (br.r120 >= 80 ? '#f59e0b' : '#9ca3af');

                lines.push({ text: br.code + ' ' + br.name, color: '#e5e7eb' });
                lines.push({
                    text: '  R20:' + r20Str + '  R60:' + r60Str + '  R120:' + r120Str,
                    color: '#d1d5db',
                    _rpsColors: [r20Color, r60Color, r120Color],
                    _rpsValues: [r20Str, r60Str, r120Str],
                });
            }
        }

        var fontSize = 12;
        var lineH = 16;
        var padX = 8, padY = 6;
        var maxW = 0;
        ctx.font = fontSize + 'px monospace';
        for (var i = 0; i < lines.length; i++) {
            var tw = ctx.measureText(lines[i].text).width;
            if (tw > maxW) maxW = tw;
        }
        if (maxW < 200) maxW = 200;
        var panelW = maxW + padX * 2;
        var panelH = lines.length * lineH + padY * 2;

        var px = mouseX + 16;
        var py = mouseY - panelH - 10;
        if (px + panelW > ctx.canvas.width) px = mouseX - panelW - 16;
        if (py < 0) py = mouseY + 16;

        ctx.save();
        ctx.fillStyle = 'rgba(0, 0, 0, 0.88)';
        ctx.strokeStyle = '#4B5563';
        ctx.lineWidth = 1;
        ctx.fillRect(px, py, panelW, panelH);
        ctx.strokeRect(px, py, panelW, panelH);

        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.font = fontSize + 'px monospace';

        for (var i = 0; i < lines.length; i++) {
            var line = lines[i];
            var ty = py + padY + i * lineH;

            if (line._rpsColors) {
                var prefix = '  R20:';
                var mid = '  R60:';
                var suffix = '  R120:';
                var preW = ctx.measureText(prefix).width;
                var midW = ctx.measureText(prefix + line._rpsValues[0] + mid).width;

                ctx.fillStyle = '#d1d5db';
                ctx.fillText(prefix, px + padX, ty);
                ctx.fillStyle = line._rpsColors[0];
                ctx.fillText(line._rpsValues[0], px + padX + preW, ty);

                ctx.fillStyle = '#d1d5db';
                ctx.fillText(mid, px + padX + preW + ctx.measureText(line._rpsValues[0]).width, ty);
                ctx.fillStyle = line._rpsColors[1];
                ctx.fillText(line._rpsValues[1], px + padX + midW, ty);

                ctx.fillStyle = '#d1d5db';
                ctx.fillText(suffix, px + padX + midW + ctx.measureText(line._rpsValues[1]).width, ty);
                ctx.fillStyle = line._rpsColors[2];
                ctx.fillText(line._rpsValues[2], px + padX + midW + ctx.measureText(line._rpsValues[1]).width + ctx.measureText(suffix).width - ctx.measureText(' ').width, ty);
            } else {
                ctx.fillStyle = line.color;
                ctx.fillText(line.text, px + padX, ty);
            }
        }
        ctx.restore();
    },
};
