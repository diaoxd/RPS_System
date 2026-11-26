// 回测买卖点叠加层模块
// 在 K 线图上标注回测交易记录的买卖点

var BacktestOverlay = {
    enabled: true,
    chart: null,

    // 缓存：股票代码 → dateIndexMap
    _dateIndexCache: {},
    _cacheStockCode: null,

    // 交易数据缓存（从 Redis API 按需加载）
    _tradesCache: {},      // {"daily:000001": {daily: [...]}, "weekly:000001": {daily: [...]}}
    _pendingFetches: {},   // {"daily:000001": true} 防止重复请求
    _autoScrolled: {},     // {"daily:000001": true} 首次加载已自动定位过

    // ── 标记拖拽系统 ──
    _markerOffsets: {},    // {code: {key: {dx, dy}}} — 持久偏移（切换股票不清除）
    _dragState: null,      // {code, key, startMx, startMy, startDx, startDy} | null
    _renderedMarkers: [],  // [{key, x, y, dotR, lx, ly, lw, labelH}] — 每帧重建

    init: function (chart) {
        this.chart = chart;
        this._registerDragEvents();
    },

    // 切换股票时强制重置（由 loadKlineData 调用）
    reset: function () {
        this._cacheStockCode = null;
        this._renderedMarkers = [];
    },

    _registerDragEvents: function () {
        var self = this;
        var canvas = this.chart.canvas;
        canvas.addEventListener('mousedown', function (e) {
            if (e.button !== 0) return;
            if (self._onDragMouseDown(e)) {
                e.stopImmediatePropagation();
            }
        }, true);  // capture phase: 在 chart 的 handler 之前执行
        window.addEventListener('mousemove', function (e) {
            if (self._onDragMouseMove(e)) e.preventDefault();
        });
        window.addEventListener('mouseup', function (e) {
            self._onDragMouseUp(e);
        });
        canvas.addEventListener('mousemove', function (e) {
            if (!self._dragState) self._onDragHover(e);
        });
    },

    _onDragHover: function (e) {
        var canvas = this.chart.canvas;
        var rect = canvas.getBoundingClientRect();
        var mx = e.clientX - rect.left;
        var my = e.clientY - rect.top;
        for (var i = this._renderedMarkers.length - 1; i >= 0; i--) {
            if (this._hitTestMarker(this._renderedMarkers[i], mx, my)) {
                canvas.style.cursor = 'grab';
                this._showTooltip(e, this._renderedMarkers[i].info);
                return;
            }
        }
        // 不重置cursor（可能被chart设为其他值），只在非hover时重置
        if (canvas.style.cursor === 'grab') {
            canvas.style.cursor = '';
        }
        this._hideTooltip();
    },

    _showTooltip: function (e, info) {
        if (!info) return;
        var tip = this._tooltipEl;
        if (!tip) {
            tip = document.createElement('div');
            tip.style.cssText = 'position:fixed;z-index:9999;background:rgba(0,0,0,0.92);color:#fff;' +
                'border:1px solid #ffaa00;border-radius:6px;padding:8px 10px;font:12px/1.7 sans-serif;' +
                'pointer-events:none;max-width:340px;box-shadow:0 4px 12px rgba(0,0,0,0.5);';
            document.body.appendChild(tip);
            this._tooltipEl = tip;
        }
        tip.innerHTML = this._buildTooltipHtml(info);
        tip.style.display = 'block';
        tip.style.left = '0px'; tip.style.top = '0px';
        var tw = tip.offsetWidth, th = tip.offsetHeight;
        var px = e.clientX + 14, py = e.clientY + 14;
        if (px + tw > window.innerWidth - 8) px = e.clientX - tw - 14;
        if (py + th > window.innerHeight - 8) py = e.clientY - th - 14;
        tip.style.left = px + 'px';
        tip.style.top = py + 'px';
    },

    _hideTooltip: function () {
        if (this._tooltipEl) this._tooltipEl.style.display = 'none';
    },

    _buildTooltipHtml: function (info) {
        var rows = [];
        if (info.type === 'buy') {
            rows.push('<div style="color:#ef4444;font-weight:bold;margin-bottom:2px;">买入</div>');
            rows.push('<div>时间：' + info.date + '</div>');
            rows.push('<div>价格：' + info.price.toFixed(2) + '</div>');
            if (info.total_shares) rows.push('<div>股数：' + Math.round(info.total_shares) + ' 股</div>');
            if (info.reason) rows.push('<div>信号：' + info.reason + '</div>');
        } else {
            var isSub = info.sub_type === 'sub';
            rows.push('<div style="color:#22c55e;font-weight:bold;margin-bottom:2px;">' + (isSub ? '减仓' : '清仓') + '</div>');
            rows.push('<div>日期：' + info.date + '</div>');
            rows.push('<div>价格：' + info.price.toFixed(2) + '</div>');
            if (info.pnl_pct !== undefined && info.pnl_pct !== null) {
                rows.push('<div>盈亏：' + (info.pnl_pct >= 0 ? '+' : '') + info.pnl_pct.toFixed(2) + '%</div>');
            }
            if (info.reason) rows.push('<div>原因：' + info.reason + '</div>');
            if (info.hold_days !== undefined && info.hold_days !== null) {
                rows.push('<div>持有：' + info.hold_days + ' 天</div>');
            }
        }
        return rows.join('');
    },

    _getCurrentCode: function () {
        var raw = this.chart && this.chart.currentStockCode;
        if (!raw) return null;
        return raw.replace(/^(sh|sz|bj)/i, '');
    },

    _hitTestMarker: function (m, mx, my) {
        // 圆点命中
        var dx = mx - m.x, dy = my - m.y;
        if (dx * dx + dy * dy <= (m.dotR + 6) * (m.dotR + 6)) return true;
        // 标签框命中
        if (mx >= m.lx && mx <= m.lx + m.lw && my >= m.ly && my <= m.ly + m.labelH) return true;
        return false;
    },

    _onDragMouseDown: function (e) {
        if (!this.enabled) return false;
        var canvas = this.chart.canvas;
        var rect = canvas.getBoundingClientRect();
        var mx = e.clientX - rect.left;
        var my = e.clientY - rect.top;
        var code = this._getCurrentCode();
        if (!code) return false;

        // 反向遍历（上面的标记先命中）
        for (var i = this._renderedMarkers.length - 1; i >= 0; i--) {
            var m = this._renderedMarkers[i];
            if (this._hitTestMarker(m, mx, my)) {
                var offsets = this._markerOffsets[code] || {};
                var off = offsets[m.key] || { dx: 0, dy: 0 };
                this._dragState = {
                    code: code,
                    key: m.key,
                    startMx: mx, startMy: my,
                    startDx: off.dx, startDy: off.dy
                };
                this._hideTooltip();
                canvas.style.cursor = 'grabbing';
                return true;
            }
        }
        return false;
    },

    _onDragMouseMove: function (e) {
        if (!this._dragState) return false;
        var canvas = this.chart.canvas;
        var rect = canvas.getBoundingClientRect();
        var mx = e.clientX - rect.left;
        var my = e.clientY - rect.top;
        var ds = this._dragState;

        var newDx = ds.startDx + (mx - ds.startMx);
        var newDy = ds.startDy + (my - ds.startMy);

        if (!this._markerOffsets[ds.code]) {
            this._markerOffsets[ds.code] = {};
        }
        this._markerOffsets[ds.code][ds.key] = { dx: newDx, dy: newDy };
        this.chart.requestRender();
        return true;
    },

    _onDragMouseUp: function (e) {
        if (!this._dragState) return false;
        this._dragState = null;
        if (this.chart && this.chart.canvas) {
            this.chart.canvas.style.cursor = '';
        }
        return true;
    },

    _markerKey: function (type, trade) {
        // 生成唯一标识：类型_日期_价格_股数_子类型_原因[_买入日期]
        var key = type + '_' + trade.date + '_' + trade.price.toFixed(2)
            + '_' + (trade.matched_shares || trade.total_shares || 0)
            + '_' + (trade.sub_type || '')
            + '_' + (trade.reason || '');
        if (trade.buy_date) key += '_' + trade.buy_date;
        return key;
    },

    // 数据源标识：用于缓存 key，格式为 "策略ID"
    _getDataSource: function () {
        var strategy = (typeof BACKTEST_STRATEGY !== 'undefined' && BACKTEST_STRATEGY) ? BACKTEST_STRATEGY : 'v4';
        // 周线图无策略切换时保持原有行为
        if (!strategy || strategy === 'v4') {
            if (this.chart && this.chart.currentPeriod === 'weekly') return 'weekly';
            return 'daily';
        }
        return strategy;
    },

    // 构建日期→K线索引映射（仅在切换股票时重建）
    _ensureDateIndex: function () {
        if (!this.chart || !this.chart.candles) return;
        var code = this.chart.currentStockCode;
        var period = this.chart.currentPeriod || 'daily';
        var cacheKey = code + '_' + period;
        if (cacheKey === this._cacheStockCode) return;

        this._dateIndexCache = {};
        var candles = this.chart.candles;
        for (var i = 0; i < candles.length; i++) {
            var d = candles[i].day || candles[i].date || '';
            if (d) {
                var key = String(d).trim();
                // 分钟级 K 线：day="YYYY-MM-DD HH:MM"，日期部分 → 当天最后一根 映射（日线卖出点锚定到收盘那根）
                var spIdx = key.indexOf(' ');
                if (spIdx > 0) {
                    var datePart = key.substring(0, spIdx);
                    this._dateIndexCache[datePart] = i;
                }
                if (key.indexOf('-') > -1) {
                    this._dateIndexCache[key] = i;
                } else if (key.length === 8) {
                    key = key.substring(0, 4) + '-' + key.substring(4, 6) + '-' + key.substring(6, 8);
                    this._dateIndexCache[key] = i;
                }
                // 周线：映射整周7天到该周K线（pandas resample("W") 以周日为标签）
                if (period === 'weekly' && key.indexOf('-') > -1) {
                    var parts = key.split('-');
                    var dt = new Date(parseInt(parts[0]), parseInt(parts[1]) - 1, parseInt(parts[2]));
                    if (!isNaN(dt.getTime())) {
                        var dow = dt.getDay(); // 0=周日
                        // 该周周一 = dt - dow 天（周日 dow=0 时周一为 -6）
                        var mon = new Date(dt);
                        mon.setDate(dt.getDate() - dow + (dow === 0 ? -6 : 1));
                        // 映射周一到周日
                        for (var d = 0; d < 7; d++) {
                            var day = new Date(mon);
                            day.setDate(mon.getDate() + d);
                            var dayKey = day.getFullYear() + '-' +
                                String(day.getMonth() + 1).padStart(2, '0') + '-' +
                                String(day.getDate()).padStart(2, '0');
                            this._dateIndexCache[dayKey] = i;
                        }
                    }
                }
            }
        }
        this._cacheStockCode = cacheKey;
    },

    _getCandleIndex: function (dateStr) {
        this._ensureDateIndex();
        if (this._dateIndexCache[dateStr] !== undefined) {
            return this._dateIndexCache[dateStr];
        }
        // 含分钟的买入时间戳在日线/周线场景下无精确 key，回退到日期部分
        var sp = String(dateStr).indexOf(' ');
        if (sp > 0) {
            return this._dateIndexCache[String(dateStr).substring(0, sp)];
        }
        return undefined;
    },

    // ── 按需从 API 加载交易数据 ──
    _fetchTradesIfNeeded: function (code) {
        var self = this;
        var ds = self._getDataSource();
        var cacheKey = ds + ':' + code;
        if (self._tradesCache.hasOwnProperty(cacheKey)) return;  // 已有缓存
        if (self._pendingFetches[cacheKey]) return;              // 正在请求中

        self._pendingFetches[cacheKey] = true;

        // 静态 JSON 回退（Redis 不可用时使用 backtest-trades.js 中的全局变量）
        var useStatic = function () {
            self._pendingFetches[cacheKey] = false;
            // 新策略标签（消融实验等，ds=策略ID）完全依赖 Redis，不回退静态数据。
            // 静态 backtest-trades.js 是综合策略/箱体突破的旧数据，回退会导致标签数据张冠李戴。
            if (ds !== 'daily' && ds !== 'weekly') {
                self._tradesCache[cacheKey] = null;
                return;
            }
            var data = null;
            if (typeof BACKTEST_TRADES !== 'undefined' && BACKTEST_TRADES[code]) {
                data = BACKTEST_TRADES[code];
                self._tradesCache[cacheKey] = BACKTEST_TRADES[code];
            } else if (ds === 'weekly' && typeof BACKTEST_TRADES_WEEKLY !== 'undefined' && BACKTEST_TRADES_WEEKLY[code]) {
                data = BACKTEST_TRADES_WEEKLY[code];
                self._tradesCache[cacheKey] = BACKTEST_TRADES_WEEKLY[code];
            } else {
                self._tradesCache[cacheKey] = null;
            }
            if (data) {
                if (typeof saveStock === 'function') saveStock(code, null);
                if (self.chart && self.chart.currentStockCode &&
                    self.chart.currentStockCode.replace(/^(sh|sz|bj)/i, '') === code) {
                    self.chart.requestRender();
                    var scrollKey = ds + ':' + code;
                    if (!self._autoScrolled[scrollKey]) {
                        self._autoScrolled[scrollKey] = true;
                        setTimeout(function () { self._scrollToFirstSignal(); }, 200);
                    }
                }
            }
        };

        var strategy = (typeof BACKTEST_STRATEGY !== 'undefined' && BACKTEST_STRATEGY) ? BACKTEST_STRATEGY : 'v4';
        var queryString = '?strategy=' + strategy;
        var url = 'http://localhost:5001/api/backtest-trades/' + code + queryString;
        fetch(url)
            .then(function (resp) { return resp.json(); })
            .then(function (result) {
                self._pendingFetches[cacheKey] = false;
                if (result.ok && result.data && result.data.length > 0) {
                    self._tradesCache[cacheKey] = { daily: result.data };
                    if (typeof saveStock === 'function') saveStock(code, null);
                } else {
                    // Redis 无数据（ok=false 或空）→ 回退静态 backtest-trades.js 全局变量
                    useStatic();
                    return;
                }
                if (self.chart && self.chart.currentStockCode &&
                    self.chart.currentStockCode.replace(/^(sh|sz|bj)/i, '') === code) {
                    self.chart.requestRender();
                    var scrollKey = ds + ':' + code;
                    if (!self._autoScrolled[scrollKey]) {
                        self._autoScrolled[scrollKey] = true;
                        setTimeout(function () { self._scrollToFirstSignal(); }, 200);
                    }
                }
            })
            .catch(function () {
                // Redis 不可用 → 回退到静态 JSON 全局变量
                useStatic();
            });
    },

    _getTradesForCode: function (code) {
        var cacheKey = this._getDataSource() + ':' + code;
        var cached = this._tradesCache[cacheKey];
        if (cached !== undefined && cached !== null) return cached;
        this._fetchTradesIfNeeded(code);
        return null;  // 数据尚未加载，稍后重绘时可用
    },

    // 提取该股票的所有买入点（按时间升序），供交易导航使用
    _getBuyPoints: function (code) {
        var tradesData = this._getTradesForCode(code);
        if (!tradesData || !tradesData.daily || tradesData.daily.length === 0) return [];
        var buys = [];
        for (var i = 0; i < tradesData.daily.length; i++) {
            if (tradesData.daily[i].type === 'buy') buys.push(tradesData.daily[i]);
        }
        return buys;
    },

    // 自动滚动到第一个交易信号（买入或卖出）
    _scrollToFirstSignal: function () {
        // 复用 kline-chart 的完整定位逻辑（含 scale 与边界限制，支持日线/周线/分钟级）
        if (this.chart && typeof this.chart.jumpToFirstTrade === 'function') {
            this.chart.jumpToFirstTrade();
        }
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
        var allowedPeriods = ['daily', 'weekly', 'monthly', '5min', '15min', '30min', '60min'];
        if (allowedPeriods.indexOf(this.chart.currentPeriod) === -1) {
            return;
        }

        var rawCode = this.chart.currentStockCode;
        if (!rawCode) return;

        var code = rawCode.replace(/^(sh|sz|bj)/i, '');
        this._ensureDateIndex();

        this._renderProtAdj(ctx);
        this._renderLimitUpAnchors(ctx);

        var tradesData = this._getTradesForCode(code);
        if (tradesData) {
            this._renderTrades(ctx, code, tradesData);
        }

        // 图例（右上角，会挡住十字星信息面板，已隐藏）
        // this._drawLegend(ctx);
    },

    _getMarkerOffset: function (code, key) {
        var codeOff = this._markerOffsets[code] || {};
        return codeOff[key] || { dx: 0, dy: 0 };
    },

    _renderTrades: function (ctx, code, stockData) {
        if (!stockData || !stockData.daily || stockData.daily.length === 0) return;

        var trades = stockData.daily;
        var chart = this.chart;
        var cw = chart.currentCandleWidth || 6;
        var offsetX = chart.offsetX || 0;

        // 清空本帧标记矩形（用于拖拽命中检测）
        this._renderedMarkers = [];

        // 一笔买入后续所有卖出都与之配对（分层仓位管理：一次买入→多次减仓→最终清仓）
        var pairs = [];
        var buyMap = {};
        for (var i = 0; i < trades.length; i++) {
            var t = trades[i];
            if (t.type === 'buy') {
                buyMap[t.date + '_' + t.price] = t;
            } else if (t.type === 'sell') {
                var sk = (t.buy_date || '') + '_' + (t.buy_price || '');
                var matchedBuy = buyMap[sk];
                if (matchedBuy) {
                    pairs.push({ buy: matchedBuy, sell: t });
                }
            }
        }

        // 同日期计数（用于水平错开）
        var dateCount = {};
        var dateIndex = {};
        for (var p = 0; p < pairs.length; p++) {
            var sd = pairs[p].sell.date;
            dateCount[sd] = (dateCount[sd] || 0) + 1;
        }

        var drawnBuys = {};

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
            // 圆点锚定到对应 K 线实体（收盘价），让信号紧贴 K 线；实际成交价在标签框内显示
            var buyY = chart.priceToCanvasY(chart.candles[buyIdx].close);
            var sellY = chart.priceToCanvasY(chart.candles[sellIdx].close);

            // 水平错开：同日期N笔，第k笔偏移 (k - (N-1)/2) * 18px
            var sdKey = sell.date;
            var n = dateCount[sdKey] || 1;
            var k = dateIndex[sdKey] || 0;
            dateIndex[sdKey] = k + 1;
            var hOffset = 0;
            if (n > 1) {
                hOffset = (k - (n - 1) / 2) * 18;
            }
            sellX += hOffset;

            // 应用用户拖拽偏移
            var sKey = this._markerKey('s', sell);
            var sOff = this._getMarkerOffset(code, sKey);
            var dsx = sellX + sOff.dx, dsy = sellY + sOff.dy;

            // 把买入的 total_shares 传给卖出
            sell._buyTotalShares = buy.total_shares || 0;

            // 连接线（从真实买入价到偏移后的卖出点）
            var win = sell.pnl_pct > 0;
            if (buyVisible || sellVisible) {
                // 买入也应用拖拽偏移
                var bKey = this._markerKey('b', buy);
                var bOff = this._getMarkerOffset(code, bKey);
                var dbx = buyX + bOff.dx, dby = buyY + bOff.dy;

                ctx.save();
                ctx.strokeStyle = win ? 'rgba(102, 187, 106, 0.4)' : 'rgba(239, 83, 80, 0.4)';
                ctx.lineWidth = 1;
                ctx.setLineDash([4, 4]);
                ctx.beginPath();
                ctx.moveTo(dbx, dby);
                ctx.lineTo(dsx, dsy);
                ctx.stroke();
                ctx.setLineDash([]);
                ctx.restore();

                // 买入标记（去重，应用偏移）
                if (buyVisible && !drawnBuys[bKey]) {
                    this._drawBuyMarker(ctx, dbx, dby, buy, cw, code, bKey);
                    drawnBuys[bKey] = true;
                }
            }

            if (sellVisible) {
                this._drawSellMarker(ctx, dsx, dsy, sell, cw, code, sKey);
            }
        }

        // 绘制未配对的买入
        for (var bk in buyMap) {
            if (drawnBuys[bk]) continue;
            var soloBuy = buyMap[bk];
            var soloIdx = this._getCandleIndex(soloBuy.date);
            if (soloIdx === undefined) continue;
            if (!this._isVisible(soloIdx)) continue;
            var soloX = this._getX(soloIdx);
            var soloY = chart.priceToCanvasY(chart.candles[soloIdx].close);
            var sk = this._markerKey('b', soloBuy);
            var off = this._getMarkerOffset(code, sk);
            this._drawBuyMarker(ctx, soloX + off.dx, soloY + off.dy, soloBuy, cw, code, sk);
        }
    },

    // ── 买入/加仓/锚点标记 ──
    // sub_type: "anchor"=锚点(黑底白M), "buy"=初始买入(红), "add"=加仓/回补(红+加字)
    _drawBuyMarker: function (ctx, x, y, buyInfo, cw, code, key) {
        var dotR = 9;
        var lineH = 15;
        var arrowLen = 12;
        var subType = buyInfo.sub_type || 'buy';
        var isAdd = (subType === 'add');
        var isAnchor = (subType === 'anchor');
        var isDead = isAnchor && !!buyInfo.dead;    // 作废锚点
        var detail = buyInfo.reason_detail || '';   // 附加标注：第N周试错 等
        var buyPnl = buyInfo.buy_pnl;
        var hasPnl = (buyPnl !== undefined && buyPnl !== null && !isNaN(buyPnl));
        var labelH = 56 + (hasPnl ? 15 : 0) + (detail ? 15 : 0);

        var mainColor = isAnchor ? (isDead ? '#dc2626' : '#0a0a0a') : '#ef4444';
        var glowColor = isDead ? 'rgba(220, 38, 38, 0.55)'
            : (isAnchor ? 'rgba(0, 0, 0, 0.85)' : 'rgba(239, 68, 68, 0.8)');

        ctx.save();

        if (isDead) {
            // 作废锚点：红色空心圆圈 + 红色「废」字
            ctx.strokeStyle = mainColor;
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.arc(x, y, dotR, 0, Math.PI * 2);
            ctx.stroke();
            ctx.fillStyle = mainColor;
            ctx.font = 'bold 11px sans-serif';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText('废', x, y + 0.5);
        } else {
            // 圆点
            ctx.fillStyle = mainColor;
            ctx.shadowColor = glowColor;
            ctx.shadowBlur = 10;
            ctx.beginPath();
            ctx.arc(x, y, dotR, 0, Math.PI * 2);
            ctx.fill();
            ctx.shadowBlur = 0;

            // 锚点图标：白色 "M"
            if (isAnchor) {
                ctx.fillStyle = '#ffffff';
                ctx.font = 'bold 12px sans-serif';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.fillText('M', x, y + 0.5);
            }
            // 加仓图标：白色"+"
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
        }

        // 三行标签：时间 / 价格+买卖 / 原因
        var totalShares = buyInfo.total_shares || 0;
        var prefix = isDead ? '废锚' : (isAnchor ? '锚' : (isAdd ? '加' : '买'));
        var line1 = buyInfo.date || '';                        // 时间
        if (line1.indexOf(' ') > 0) {
            line1 = line1.substring(5);                        // "YYYY-MM-DD HH:MM" → "MM-DD HH:MM"
        }
        var line2;
        if (totalShares > 0) {
            var sharesStr = totalShares >= 10000 ? (totalShares / 10000).toFixed(1) + '万' : totalShares.toString();
            line2 = prefix + ' ' + sharesStr + '股 @' + buyInfo.price.toFixed(2);
        } else {
            line2 = prefix + ' @' + buyInfo.price.toFixed(2);
        }
        var buyReason = buyInfo.reason || '';
        var line3 = buyReason.length > 14 ? buyReason.substring(0, 13) + '…' : buyReason;

        ctx.font = '10px sans-serif';
        var w1 = ctx.measureText(line1).width;
        ctx.font = '11px sans-serif';
        var w2 = ctx.measureText(line2).width;
        ctx.font = '10px sans-serif';
        var w3 = ctx.measureText(line3).width;
        var w4 = detail ? ctx.measureText(detail).width : 0;
        var tw = Math.max(w1, w2, w3, w4);
        var lw = tw + 16;
        var lx = x - lw / 2;
        var ly = y - dotR - arrowLen - labelH;

        // 约束不出画布
        if (lx < 4) lx = 4;
        if (lx + lw > ctx.canvas.width - 4) lx = ctx.canvas.width - 4 - lw;
        if (ly < 4) ly = y + dotR + arrowLen;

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

        // Line 1: 时间（白色小字）
        ctx.fillStyle = '#9ca3af';
        ctx.font = '10px sans-serif';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(line1, lx + 8, ly + lineH);

        // Line 2: 价格+买卖（存活锚点浅色 / 作废锚点红色 / 其余主色）
        ctx.fillStyle = (isAnchor && !isDead) ? '#e5e7eb' : mainColor;
        ctx.font = '11px sans-serif';
        ctx.fillText(line2, lx + 8, ly + lineH * 2 + 2);

        // Line 3: 原因（灰色小字）
        if (line3) {
            ctx.fillStyle = '#ffffff';
            ctx.font = '10px sans-serif';
            ctx.fillText(line3, lx + 8, ly + lineH * 3 + 4);
        }

        // Line 4: 最终盈亏（盈绿/亏红）
        var lineIdx = 4;
        if (hasPnl) {
            ctx.fillStyle = buyPnl >= 0 ? '#22c55e' : '#ef4444';
            ctx.font = '11px sans-serif';
            var pnlText = (buyPnl >= 0 ? '盈 +' : '亏 ') + Math.round(buyPnl);
            ctx.fillText(pnlText, lx + 8, ly + lineH * lineIdx + 4);
            lineIdx += 1;
        }
        // Line 5: 附加标注（第N周试错，橙色醒目）
        if (detail) {
            ctx.fillStyle = '#fbbf24';
            ctx.font = '10px sans-serif';
            ctx.fillText(detail, lx + 8, ly + lineH * lineIdx + 4);
        }

        ctx.restore();

        // 记录标记矩形（用于拖拽命中检测）
        if (key) {
            this._renderedMarkers.push({
                key: key,
                x: x, y: y, dotR: dotR,
                lx: lx, ly: ly, lw: lw, labelH: labelH,
                info: buyInfo
            });
        }
    },

    // ── 卖出/减仓标记（两行标签）──
    _drawSellMarker: function (ctx, x, y, sellInfo, cw, code, key) {
        var dotR = 9;
        var lineH = 15;
        var labelH = 56;
        var arrowLen = 12;
        var subType = sellInfo.sub_type || 'sell';
        var isSub = (subType === 'sub');

        // 卖出统一用绿色（中国惯例：买红卖绿，盈亏看文字）
        var pnlPct = sellInfo.pnl_pct || 0;
        var mainColor = '#22c55e';
        var glowColor = 'rgba(34, 197, 94, 0.8)';

        ctx.save();

        // 圆点
        ctx.fillStyle = mainColor;
        ctx.shadowColor = glowColor;
        ctx.shadowBlur = 10;
        ctx.beginPath();
        ctx.arc(x, y, dotR, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;

        // 图标：× / -
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        if (isSub) {
            ctx.moveTo(x - 3, y);
            ctx.lineTo(x + 3, y);
        } else {
            ctx.moveTo(x - 3, y - 3);
            ctx.lineTo(x + 3, y + 3);
            ctx.moveTo(x + 3, y - 3);
            ctx.lineTo(x - 3, y + 3);
        }
        ctx.stroke();

        // 三行标签：时间 / 价格+买卖 / 原因
        var matchedShares = sellInfo.matched_shares || 0;
        var buyTotalShares = sellInfo._buyTotalShares || 0;
        var pnlStr = (pnlPct >= 0 ? '+' : '') + pnlPct.toFixed(1) + '%';
        var line1 = sellInfo.date || '';                        // 时间
        var line2;
        if (isSub && buyTotalShares > 0 && matchedShares > 0) {
            var sellPct = (matchedShares / buyTotalShares * 100).toFixed(0);
            line2 = '减' + sellPct + '% @' + sellInfo.price.toFixed(2) + ' ' + pnlStr;
        } else if (!isSub) {
            line2 = '清 @' + sellInfo.price.toFixed(2) + ' ' + pnlStr;
        } else {
            line2 = '@' + sellInfo.price.toFixed(2) + ' ' + pnlStr;
        }
        var reason = sellInfo.reason || '';
        var line3 = reason.length > 14 ? reason.substring(0, 13) + '…' : reason;

        ctx.font = '10px sans-serif';
        var w1 = ctx.measureText(line1).width;
        ctx.font = '11px sans-serif';
        var w2 = ctx.measureText(line2).width;
        ctx.font = '10px sans-serif';
        var w3 = ctx.measureText(line3).width;
        var tw = Math.max(w1, w2, w3);
        var lw = tw + 16;
        var lx = x - lw / 2;
        var ly = y + dotR + arrowLen;

        // 约束不出画布
        if (lx < 4) lx = 4;
        if (lx + lw > ctx.canvas.width - 4) lx = ctx.canvas.width - 4 - lw;
        if (ly + labelH > ctx.canvas.height - 4) {
            ly = y - dotR - arrowLen - labelH;
        }

        // 箭头线
        var arrowFrom = ly > y ? (y + dotR) : (y - dotR);
        ctx.strokeStyle = mainColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x, arrowFrom);
        ctx.lineTo(x, ly > y ? ly : ly + labelH);
        ctx.stroke();

        // 箭头三角形
        ctx.fillStyle = mainColor;
        ctx.beginPath();
        if (ly > y) {
            ctx.moveTo(x, y + dotR);
            ctx.lineTo(x - 5, y + dotR + 8);
            ctx.lineTo(x + 5, y + dotR + 8);
        } else {
            ctx.moveTo(x, y - dotR);
            ctx.lineTo(x - 5, y - dotR - 8);
            ctx.lineTo(x + 5, y - dotR - 8);
        }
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

        // Line 1: 时间（白色小字）
        ctx.fillStyle = '#9ca3af';
        ctx.font = '10px sans-serif';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(line1, lx + 8, ly + lineH);

        // Line 2: 价格+买卖（主色）
        ctx.fillStyle = mainColor;
        ctx.font = '11px sans-serif';
        ctx.fillText(line2, lx + 8, ly + lineH * 2 + 2);

        // Line 3: 原因（灰色小字）
        if (line3) {
            ctx.fillStyle = '#ffffff';
            ctx.font = '10px sans-serif';
            ctx.fillText(line3, lx + 8, ly + lineH * 3 + 4);
        }

        ctx.restore();

        // 记录标记矩形（用于拖拽命中检测）
        if (key) {
            this._renderedMarkers.push({
                key: key,
                x: x, y: y, dotR: dotR,
                lx: lx, ly: ly, lw: lw, labelH: labelH,
                info: sellInfo
            });
        }
    },

    // 渲染 PROT_ADJ 修正止盈线
    _renderProtAdj: function (ctx) {
        if (!this.chart || !this.chart.candles || this.chart.candles.length === 0) return;
        if (this.chart.currentPeriod !== 'daily' && this.chart.currentPeriod !== 'weekly') return;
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

    // ── 涨停候选锚点展示（日线+周线：涨停日竖虚线 + 顶部标签 + K线底色/边框高亮）──
    _renderLimitUpAnchors: function (ctx) {
        if (typeof LIMIT_UP_CANDIDATES === 'undefined') return;
        if (!this.chart || !this.chart.candles || this.chart.candles.length === 0) return;
        var period = this.chart.currentPeriod;
        if (period !== 'daily' && period !== 'weekly') return;

        var rawCode = this.chart.currentStockCode;
        if (!rawCode) return;
        var code = rawCode.replace(/^(sh|sz|bj)/i, '');
        var anchors = LIMIT_UP_CANDIDATES[code];
        if (!anchors || anchors.length === 0) return;

        this._ensureDateIndex();
        var chart = this.chart;
        var cw = chart.currentCandleWidth || 6;
        var offsetX = chart.offsetX || 0;

        // 与 drawCandles 一致的实体宽度
        var baseBodyWidth = (period === 'monthly') ? 14 : (period === 'weekly') ? 10 : 6;
        var maxBodyWidth = cw * (chart.maxBodyWidthRatio || 0.70);
        var bodyWidth = Math.min(baseBodyWidth * (chart.scale || 1), maxBodyWidth);
        if (bodyWidth < 1) bodyWidth = 1;

        var geneName = { single: '单板', double: '双板' };
        var tierName = { deep: '深回调', mid: '中回调', shallow: '浅回调' };

        // 第一遍：竖虚线 + K线底色/边框高亮
        for (var i = 0; i < anchors.length; i++) {
            var a = anchors[i];
            var idx = this._getCandleIndex(a.limit_date);
            if (idx === undefined) continue;
            if (!this._isVisible(idx)) continue;
            var candle = chart.candles[idx];
            if (!candle) continue;

            var x = this._getX(idx);
            var highY = chart.priceToCanvasY(candle.high);
            var lowY = chart.priceToCanvasY(candle.low);
            var openY = chart.priceToCanvasY(candle.open);
            var closeY = chart.priceToCanvasY(candle.close);
            if (highY == null || lowY == null) continue;

            var bodyTop = Math.min(openY, closeY);
            var bodyBottom = Math.max(openY, closeY);
            var halfW = bodyWidth / 2;

            ctx.save();

            // ① 涨停日 K 线底色（实体区域半透明橙色）
            ctx.fillStyle = 'rgba(255, 152, 0, 0.20)';
            ctx.fillRect(x - halfW, bodyTop, bodyWidth, bodyBottom - bodyTop);

            // ② 边框高亮（实体边框实线）
            ctx.strokeStyle = '#ff9800';
            ctx.lineWidth = 2;
            ctx.strokeRect(x - halfW, bodyTop, bodyWidth, bodyBottom - bodyTop);

            // ③ 竖虚线（贯穿该 K 线 high→low）
            ctx.strokeStyle = 'rgba(255, 152, 0, 0.85)';
            ctx.lineWidth = 1.5;
            ctx.setLineDash([4, 3]);
            ctx.beginPath();
            ctx.moveTo(x, highY);
            ctx.lineTo(x, lowY);
            ctx.stroke();
            ctx.setLineDash([]);

            ctx.restore();
        }

        // 第二遍：顶部标签（画布顶部，居中对齐到涨停日）
        ctx.save();
        ctx.font = '10px sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        var tagH = 16, tagY = 6;
        for (var j = 0; j < anchors.length; j++) {
            var b = anchors[j];
            var jdx = this._getCandleIndex(b.limit_date);
            if (jdx === undefined) continue;
            if (!this._isVisible(jdx)) continue;
            var bx = this._getX(jdx);

            var label = '涨停·' + (geneName[b.gene] || b.gene) + '·' + (tierName[b.tier] || b.tier);
            var w = ctx.measureText(label).width;
            var tagW = w + 12;
            var lx = bx - tagW / 2;
            if (lx < 4) lx = 4;
            if (lx + tagW > ctx.canvas.width - 4) lx = ctx.canvas.width - 4 - tagW;

            var r = 5;
            ctx.fillStyle = 'rgba(255, 152, 0, 0.92)';
            ctx.strokeStyle = '#ffcc80';
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(lx + r, tagY);
            ctx.lineTo(lx + tagW - r, tagY);
            ctx.arcTo(lx + tagW, tagY, lx + tagW, tagY + r, r);
            ctx.lineTo(lx + tagW, tagY + tagH - r);
            ctx.arcTo(lx + tagW, tagY + tagH, lx + tagW - r, tagY + tagH, r);
            ctx.lineTo(lx + r, tagY + tagH);
            ctx.arcTo(lx, tagY + tagH, lx, tagY + tagH - r, r);
            ctx.lineTo(lx, tagY + r);
            ctx.arcTo(lx, tagY, lx + r, tagY, r);
            ctx.closePath();
            ctx.fill();
            ctx.stroke();

            ctx.fillStyle = '#ffffff';
            ctx.fillText(label, lx + tagW / 2, tagY + tagH / 2);
        }
        ctx.restore();
    },

    _drawLegend: function (ctx) {
        var x = this.chart.canvas.width - 150;
        var y = 40;
        var ds = this._getDataSource();
        var isWeekly = ds === 'weekly';

        ctx.save();
        ctx.fillStyle = 'rgba(0, 0, 0, 0.7)';
        ctx.strokeStyle = '#4B5563';
        ctx.lineWidth = 1;
        ctx.fillRect(x - 6, y - 2, 140, 55);
        ctx.strokeRect(x - 6, y - 2, 140, 55);

        ctx.font = '12px sans-serif';
        ctx.textAlign = 'left';

        // 数据源标签
        ctx.fillStyle = isWeekly ? '#f59e0b' : '#3b82f6';
        ctx.fillText(isWeekly ? '周线MACD' : '日线V4', x + 2, y + 14);

        ctx.fillStyle = '#ef4444';
        ctx.fillText('● 买入', x + 2, y + 32);
        ctx.fillStyle = '#22c55e';
        ctx.fillText('● 卖出', x + 70, y + 32);

        ctx.font = '10px sans-serif';
        ctx.fillStyle = '#22c55e';
        ctx.fillText('盈', x + 14, y + 48);
        ctx.fillStyle = '#ef4444';
        ctx.fillText('亏', x + 50, y + 48);

        ctx.restore();
    },

    hitTest: function (mouseX, mouseY) {
        if (!this.enabled || !this.chart || (this.chart.currentPeriod !== 'daily' && this.chart.currentPeriod !== 'weekly')) return null;

        var rawCode = this.chart.currentStockCode;
        var code = rawCode.replace(/^(sh|sz|bj)/i, '');
        var stockData = this._getTradesForCode(code);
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
            var py = this.chart.priceToCanvasY(this.chart.candles[idx].close);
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
        if (!this.enabled || !this.chart || (this.chart.currentPeriod !== 'daily' && this.chart.currentPeriod !== 'weekly')) return;
        if (!this.chart.isMouseOverCanvas) return;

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
        var isAnchor = (subType === 'anchor');

        // 操作类型中文名
        var typeNames = { anchor: '锚点', buy: '买入', add: '加仓', sell: '清仓', sub: '减仓' };
        var typeName = typeNames[subType] || (isBuy ? '买入' : '卖出');
        var typeColor = isAnchor ? '#e5e7eb' : (isBuy ? '#ef4444' : '#22c55e');
        var arrow = isAnchor ? '●' : (isBuy ? '▼' : '▲');

        lines.push({ text: arrow + ' ' + typeName + '  ' + trade.date, color: typeColor });
        lines.push({ text: '价格: ' + trade.price.toFixed(2), color: '#ffffff' });

        if (isBuy) {
            if (trade.buy_pnl !== undefined && trade.buy_pnl !== null) {
                var bp = trade.buy_pnl;
                lines.push({ text: '最终盈亏: ' + (bp >= 0 ? '+' : '') + Math.round(bp) + '元', color: bp >= 0 ? '#22c55e' : '#ef4444' });
            }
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
