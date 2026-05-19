import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import { NodeType, NODE_TYPE_COLORS, NODE_TYPE_LABELS, type FlowNodeDef } from '../../types/flow';

interface FlowNodeData {
  nodeDef: FlowNodeDef;
}

export const BaseFlowNode = memo(({ data, selected }: NodeProps) => {
  const { nodeDef } = data as unknown as FlowNodeData;
  const type = nodeDef.type;
  const colors = NODE_TYPE_COLORS[type] || NODE_TYPE_COLORS[NodeType.INDICATOR];
  const label = NODE_TYPE_LABELS[type] || '';

  const showInput = type !== NodeType.INDICATOR;
  const showOutput = true;

  // Build hover tooltip from description + params
  const tooltip = [
    nodeDef.description,
    nodeDef.params && Object.keys(nodeDef.params).length > 0
      ? '参数: ' + Object.entries(nodeDef.params).map(([k, v]) => `${k}=${v}`).join(', ')
      : '',
  ].filter(Boolean).join('\n');

  return (
    <div
      className="rounded-md border min-w-[100px] max-w-[160px] shadow-md cursor-default"
      title={tooltip || undefined}
      style={{
        background: colors.bg,
        borderColor: selected ? '#fff' : colors.border,
        boxShadow: selected ? `0 0 12px ${colors.border}40` : undefined,
      }}
    >
      {/* Header */}
      <div
        className="px-2 py-0.5 rounded-t-sm text-[9px] font-semibold flex items-center gap-1"
        style={{ background: colors.border + '30', color: colors.text }}
      >
        <span>{typeIcon(nodeDef.type)}</span>
        <span>{label}</span>
      </div>

      {/* Body — name only, truncated */}
      <div className="px-2 py-1">
        <div className="text-[10px] font-medium truncate" style={{ color: colors.text }}>
          {nodeDef.name}
        </div>
      </div>

      {showInput && (
        <Handle
          type="target"
          position={Position.Top}
          className="!w-3 !h-3 !border-2 !bg-[var(--bg-primary)] hover:!w-4 hover:!h-4 transition-all"
          style={{ borderColor: colors.border, boxShadow: `0 0 4px ${colors.border}80` }}
        />
      )}
      {showOutput && (
        <Handle
          type="source"
          position={Position.Bottom}
          className="!w-3 !h-3 !border-2 !bg-[var(--bg-primary)] hover:!w-4 hover:!h-4 transition-all"
          style={{ borderColor: colors.border, boxShadow: `0 0 4px ${colors.border}80` }}
        />
      )}
    </div>
  );
});

function typeIcon(type: NodeType): string {
  switch (type) {
    case NodeType.INDICATOR: return '🔍';
    case NodeType.BUY: return '🚀';
    case NodeType.SELL: return '💨';
    case NodeType.RISK: return '🛡️';
    case NodeType.SIZER: return '⚖️';
    case NodeType.SUBFLOW: return '🎁';
    default: return '⬜';
  }
}
