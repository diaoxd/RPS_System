import { useCallback } from 'react';
import { useFlowStore } from '../store/flowStore';
import { useUIStore } from '../store/uiStore';
import type { FlowEdgeDef } from '../types/flow';

interface Props {
  edge: FlowEdgeDef;
}

export function EdgePropsEditor({ edge }: Props) {
  const updateEdge = useFlowStore((s) => s.updateEdge);
  const removeEdge = useFlowStore((s) => s.removeEdge);
  const selectEdge = useUIStore((s) => s.selectEdge);
  const flow = useFlowStore((s) => s.getActiveFlow());

  const sourceNode = flow.nodes.find((n) => n.id === edge.source);
  const targetNode = flow.nodes.find((n) => n.id === edge.target);

  const handleLabelChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => updateEdge(edge.id, { label: e.target.value }),
    [edge.id, updateEdge]
  );

  const handleDelete = useCallback(() => {
    removeEdge(edge.id);
    selectEdge(null);
  }, [edge.id, removeEdge, selectEdge]);

  return (
    <div className="p-3 space-y-4 text-xs">
      <div className="text-xs font-semibold text-[var(--text-secondary)]">连边属性</div>

      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">从</label>
        <div className="text-[var(--text-primary)] bg-[var(--bg-tertiary)] rounded px-2 py-1">
          {sourceNode?.name || edge.source}
        </div>
      </div>

      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">到</label>
        <div className="text-[var(--text-primary)] bg-[var(--bg-tertiary)] rounded px-2 py-1">
          {targetNode?.name || edge.target}
        </div>
      </div>

      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">标签</label>
        <input
          type="text"
          value={edge.label}
          onChange={handleLabelChange}
          placeholder="例如: 1→2"
          className="w-full px-2 py-1.5 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                     text-[var(--text-primary)] outline-none focus:border-[var(--accent-blue)]"
        />
      </div>

      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">类型</label>
        <div className="text-[var(--text-muted)]">
          {edge.edgeKind === 'sequential_risk' ? '顺序依赖 (RISK隐式链)' : '显式依赖'}
        </div>
      </div>

      <div className="pt-2 border-t border-[var(--border-primary)]">
        <button
          onClick={handleDelete}
          className="w-full py-1.5 rounded text-[11px] font-semibold bg-red-900/40 text-red-300 border border-red-800
                     hover:bg-red-900/60 transition-colors"
        >
          🗑 删除连线
        </button>
      </div>
    </div>
  );
}
