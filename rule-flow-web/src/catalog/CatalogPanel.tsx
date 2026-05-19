import { useState } from 'react';
import { CATALOG_CATEGORIES, CATALOG_ITEMS, searchCatalog } from './catalogData';
import { CatalogTreeItem } from './CatalogItem';
import { NODE_TYPE_COLORS, type NodeType } from '../types/flow';

const CAT_COLORS: Partial<Record<NodeType, string>> = {
  INDICATOR: NODE_TYPE_COLORS.INDICATOR.text,
  BUY: NODE_TYPE_COLORS.BUY.text,
  SELL: NODE_TYPE_COLORS.SELL.text,
  RISK: NODE_TYPE_COLORS.RISK.text,
  SIZER: NODE_TYPE_COLORS.SIZER.text,
};

export function CatalogPanel() {
  const [query, setQuery] = useState('');
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const filtered = searchCatalog(query);

  const grouped = CATALOG_CATEGORIES.map((cat) => ({
    ...cat,
    items: filtered.filter((item) => item.nodeType === cat.type),
  })).filter((g) => g.items.length > 0);

  const toggleGroup = (type: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  };

  return (
    <div className="flex flex-col h-full select-none">
      {/* Panel header */}
      <div className="p-3 border-b border-[var(--border-primary)]">
        <div className="text-[11px] font-bold text-[var(--text-primary)] uppercase tracking-wider mb-2">
          策略目录
        </div>
        <input
          type="text"
          placeholder="搜索..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="w-full px-2 py-1 text-[11px] rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                     text-[var(--text-primary)] placeholder-[var(--text-muted)] outline-none
                     focus:border-[var(--accent-blue)]"
        />
      </div>

      {/* Category groups */}
      <div className="flex-1 overflow-y-auto">
        {grouped.map((group) => {
          const isCollapsed = collapsed.has(group.type);
          const accent = CAT_COLORS[group.type] || 'var(--text-secondary)';
          const lineColor = accent + '99'; // ~60% opacity — visible on any screen

          return (
            <div key={group.type}>
              {/* ── Level 1: category header ── */}
              <button
                onClick={() => toggleGroup(group.type)}
                className="w-full px-3 py-2.5 flex items-center gap-2 hover:bg-[var(--bg-tertiary)] transition-colors"
              >
                {/* collapse arrow */}
                <span
                  className="text-[11px] w-4 shrink-0 transition-transform duration-150 font-bold"
                  style={{
                    transform: isCollapsed ? '' : 'rotate(90deg)',
                    color: accent,
                  }}
                >
                  ▶
                </span>
                <span className="text-lg shrink-0">{group.icon}</span>
                <span className="text-[13px] font-extrabold" style={{ color: accent }}>
                  {group.label}
                </span>
                <span className="ml-auto text-[10px] font-bold" style={{ color: accent + '99' }}>
                  {isCollapsed ? group.items.length : ''}
                </span>
              </button>

              {/* ── Level 2: tree ── */}
              {!isCollapsed && (
                <div
                  style={{
                    marginLeft: 40,
                    paddingLeft: 0,
                    borderLeft: `3px solid ${lineColor}`,
                  }}
                >
                  {group.items.map((item) => (
                    <div key={item.id} style={{ position: 'relative', paddingTop: 3, paddingBottom: 3 }}>
                      {/* horizontal connector */}
                      <span
                        style={{
                          position: 'absolute',
                          top: 14,
                          left: 0,
                          width: 20,
                          height: 0,
                          borderTop: `3px solid ${lineColor}`,
                        }}
                      />
                      <div style={{ marginLeft: 28 }}>
                        <CatalogTreeItem item={item} />
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* gap between groups */}
              <div className="h-2" />
            </div>
          );
        })}

        {grouped.length === 0 && (
          <div className="p-4 text-center text-xs text-[var(--text-muted)]">
            未找到匹配的策略
          </div>
        )}
      </div>
    </div>
  );
}
