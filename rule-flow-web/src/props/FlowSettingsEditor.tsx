import { useCallback } from 'react';
import { useFlowStore } from '../store/flowStore';

export function FlowSettingsEditor() {
  const flow = useFlowStore((s) => s.getActiveFlow());
  const setFlowName = useFlowStore((s) => s.setFlowName);
  const setFlowDescription = useFlowStore((s) => s.setFlowDescription);
  const setFlowSettings = useFlowStore((s) => s.setFlowSettings);
  const doc = useFlowStore((s) => s.document);

  const handleNameChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => setFlowName(e.target.value),
    [setFlowName]
  );

  const handleDescChange = useCallback(
    (e: React.ChangeEvent<HTMLTextAreaElement>) => setFlowDescription(e.target.value),
    [setFlowDescription]
  );

  const nodeTypeCounts: Record<string, number> = {};
  for (const n of flow.nodes) {
    nodeTypeCounts[n.type] = (nodeTypeCounts[n.type] || 0) + 1;
  }

  return (
    <div className="p-3 space-y-4 text-xs">
      <div className="text-xs font-semibold text-[var(--text-secondary)]">规则流设置</div>

      {/* Name */}
      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">策略名称</label>
        <input
          type="text"
          value={flow.name}
          onChange={handleNameChange}
          className="w-full px-2 py-1.5 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                     text-[var(--text-primary)] outline-none focus:border-[var(--accent-blue)]"
        />
      </div>

      {/* Description */}
      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">描述</label>
        <textarea
          value={flow.description}
          onChange={handleDescChange}
          rows={2}
          className="w-full px-2 py-1.5 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                     text-[var(--text-primary)] outline-none focus:border-[var(--accent-blue)] resize-none"
        />
      </div>

      {/* Settings */}
      <div className="space-y-2">
        <div>
          <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">买入模式</label>
          <select
            value={flow.settings.buy_mode}
            onChange={(e) => setFlowSettings({ buy_mode: e.target.value as 'and' | 'or' | 'first' })}
            className="w-full px-2 py-1.5 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                       text-[var(--text-primary)] outline-none"
          >
            <option value="or">OR — 任一满足即买入</option>
            <option value="and">AND — 全部满足才买入</option>
            <option value="first">FIRST — 第一个触发即买入</option>
          </select>
        </div>

        <div>
          <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">卖出模式</label>
          <select
            value={flow.settings.sell_mode ?? 'null'}
            onChange={(e) => {
              const v = e.target.value;
              setFlowSettings({ sell_mode: v === 'null' ? null : (v as 'and' | 'or') });
            }}
            className="w-full px-2 py-1.5 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                       text-[var(--text-primary)] outline-none"
          >
            <option value="null">无 — 由仓位管理接管</option>
            <option value="or">OR — 任一满足即卖出</option>
            <option value="and">AND — 全部满足才卖出</option>
          </select>
        </div>

        <div className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={flow.settings.deduplicate_buy}
            onChange={(e) => setFlowSettings({ deduplicate_buy: e.target.checked })}
          />
          <label className="text-[10px] text-[var(--text-muted)]">买入去重 (REF)</label>
        </div>
      </div>

      {/* Stats */}
      <div className="pt-2 border-t border-[var(--border-primary)]">
        <div className="text-[10px] text-[var(--text-muted)] font-semibold mb-1.5">节点统计</div>
        <div className="grid grid-cols-2 gap-1 text-[10px]">
          <div className="text-[var(--text-muted)]">指标: {nodeTypeCounts['INDICATOR'] || 0}</div>
          <div className="text-[var(--text-muted)]">买入: {nodeTypeCounts['BUY'] || 0}</div>
          <div className="text-[var(--text-muted)]">卖出: {nodeTypeCounts['SELL'] || 0}</div>
          <div className="text-[var(--text-muted)]">风控: {nodeTypeCounts['RISK'] || 0}</div>
          <div className="text-[var(--text-muted)]">仓位: {nodeTypeCounts['SIZER'] || 0}</div>
          <div className="text-[var(--text-muted)]">子流: {nodeTypeCounts['SUBFLOW'] || 0}</div>
        </div>
        <div className="mt-2 text-[10px] text-[var(--text-muted)]">
          总节点: {flow.nodes.length} &nbsp; 总边: {flow.edges.length}
        </div>
      </div>
    </div>
  );
}
