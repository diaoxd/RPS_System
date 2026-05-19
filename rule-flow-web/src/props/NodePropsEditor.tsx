import { useCallback } from 'react';
import { useFlowStore } from '../store/flowStore';
import { useUIStore } from '../store/uiStore';
import { NodeType, NODE_TYPE_LABELS, NODE_TYPE_COLORS, type FlowNodeDef } from '../types/flow';
import { CATALOG_ITEMS } from '../catalog/catalogData';

interface Props {
  node: FlowNodeDef;
}

export function NodePropsEditor({ node }: Props) {
  const updateNode = useFlowStore((s) => s.updateNode);
  const removeNode = useFlowStore((s) => s.removeNode);
  const selectNode = useUIStore((s) => s.selectNode);
  const colors = NODE_TYPE_COLORS[node.type] || NODE_TYPE_COLORS[NodeType.INDICATOR];

  // Find catalog item for this strategy to get param definitions
  const catalogItem = CATALOG_ITEMS.find(
    (ci) => ci.strategyRef.class === node.strategyRef.class
  );

  const handleNameChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => updateNode(node.id, { name: e.target.value }),
    [node.id, updateNode]
  );

  const handleDescChange = useCallback(
    (e: React.ChangeEvent<HTMLTextAreaElement>) => updateNode(node.id, { description: e.target.value }),
    [node.id, updateNode]
  );

  const handleParamChange = useCallback(
    (key: string, value: unknown) => {
      updateNode(node.id, { params: { ...node.params, [key]: value } });
    },
    [node.id, node.params, updateNode]
  );

  const handleDelete = useCallback(() => {
    if (confirm(`确定删除节点 "${node.name}"？`)) {
      removeNode(node.id);
      selectNode(null);
    }
  }, [node.id, node.name, removeNode, selectNode]);

  return (
    <div className="p-3 space-y-4 text-xs">
      {/* Header */}
      <div className="flex items-center gap-2">
        <div
          className="w-3 h-3 rounded-full"
          style={{ background: colors.border }}
        />
        <span className="text-xs font-semibold" style={{ color: colors.text }}>
          {NODE_TYPE_LABELS[node.type]}
        </span>
        <span className="text-[var(--text-muted)]">— {node.strategyRef.class}</span>
      </div>

      {/* Name */}
      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">名称</label>
        <input
          type="text"
          value={node.name}
          onChange={handleNameChange}
          className="w-full px-2 py-1.5 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                     text-[var(--text-primary)] outline-none focus:border-[var(--accent-blue)]"
        />
      </div>

      {/* Description */}
      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">描述</label>
        <textarea
          value={node.description}
          onChange={handleDescChange}
          rows={3}
          className="w-full px-2 py-1.5 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                     text-[var(--text-primary)] outline-none focus:border-[var(--accent-blue)] resize-none"
        />
      </div>

      {/* Strategy class */}
      <div>
        <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">策略类</label>
        <div className="text-[10px] text-[var(--text-muted)] bg-[var(--bg-tertiary)] rounded px-2 py-1 font-mono break-all">
          {node.strategyRef.module}.{node.strategyRef.class}
        </div>
      </div>

      {/* Parameters */}
      {catalogItem && catalogItem.params.length > 0 && (
        <div>
          <label className="block text-[10px] text-[var(--text-muted)] mb-1.5 font-semibold">策略参数</label>
          <div className="space-y-2">
            {catalogItem.params.map((p) => (
              <div key={p.key}>
                <label className="block text-[10px] text-[var(--text-secondary)] mb-0.5">
                  {p.label}
                  {p.description && (
                    <span className="text-[var(--text-muted)] ml-1">— {p.description}</span>
                  )}
                </label>
                {p.type === 'bool' ? (
                  <input
                    type="checkbox"
                    checked={Boolean(node.params[p.key] ?? p.default)}
                    onChange={(e) => handleParamChange(p.key, e.target.checked)}
                    className="ml-1"
                  />
                ) : p.type === 'select' && p.options ? (
                  <select
                    value={String(node.params[p.key] ?? p.default)}
                    onChange={(e) => handleParamChange(p.key, e.target.value)}
                    className="w-full px-2 py-1 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                               text-[var(--text-primary)] outline-none"
                  >
                    {p.options.map((opt) => (
                      <option key={String(opt.value)} value={String(opt.value)}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type={p.type === 'int' ? 'number' : 'text'}
                    value={String(node.params[p.key] ?? p.default ?? '')}
                    onChange={(e) => {
                      const val =
                        p.type === 'int'
                          ? parseInt(e.target.value, 10)
                          : p.type === 'float'
                            ? parseFloat(e.target.value)
                            : e.target.value;
                      handleParamChange(p.key, val);
                    }}
                    min={p.min}
                    max={p.max}
                    step={p.step}
                    className="w-full px-2 py-1 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                               text-[var(--text-primary)] outline-none focus:border-[var(--accent-blue)]"
                  />
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Required columns */}
      {catalogItem && catalogItem.requiredColumns.length > 0 && (
        <div>
          <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">需要列</label>
          <div className="flex flex-wrap gap-1">
            {catalogItem.requiredColumns.map((col) => (
              <span key={col} className="px-1.5 py-0.5 rounded bg-[var(--bg-tertiary)] text-[10px] text-[var(--text-muted)] font-mono">
                {col}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Delete */}
      <div className="pt-2 border-t border-[var(--border-primary)]">
        <button
          onClick={handleDelete}
          className="w-full py-1.5 rounded text-[11px] font-semibold bg-red-900/40 text-red-300 border border-red-800
                     hover:bg-red-900/60 transition-colors"
        >
          🗑 删除节点
        </button>
      </div>
    </div>
  );
}
