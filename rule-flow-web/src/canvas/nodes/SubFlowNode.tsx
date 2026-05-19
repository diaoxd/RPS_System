import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import { NodeType, NODE_TYPE_COLORS } from '../../types/flow';
import type { FlowNodeDef } from '../../types/flow';

interface FlowNodeData {
  nodeDef: FlowNodeDef;
  subFlowNodeCount?: number;
}

export const SubFlowNode = memo(({ data, selected }: NodeProps) => {
  const { nodeDef, subFlowNodeCount } = data as unknown as FlowNodeData;
  const colors = NODE_TYPE_COLORS[NodeType.SUBFLOW];

  const tooltip = [
    nodeDef.description,
    subFlowNodeCount !== undefined ? `包含 ${subFlowNodeCount} 个子策略` : '',
    '双击进入编辑子流',
  ].filter(Boolean).join('\n');

  return (
    <div
      className="rounded-md border-2 border-dashed min-w-[100px] max-w-[160px] shadow-md"
      title={tooltip || undefined}
      style={{
        background: colors.bg,
        borderColor: selected ? '#fff' : colors.border,
        boxShadow: selected ? `0 0 12px ${colors.border}40` : undefined,
      }}
    >
      <div
        className="px-2 py-0.5 rounded-t-sm text-[9px] font-semibold flex items-center gap-1"
        style={{ background: colors.border + '30', color: colors.text }}
      >
        <span>🎁</span>
        <span>策略包</span>
      </div>

      <div className="px-2 py-1">
        <div className="text-[10px] font-medium truncate" style={{ color: colors.text }}>
          {nodeDef.name}
        </div>
      </div>

      <Handle type="target" position={Position.Top} className="!w-3 !h-3 !border-2 hover:!w-4 hover:!h-4 transition-all" style={{ borderColor: colors.border, background: 'var(--bg-primary)', boxShadow: `0 0 4px ${colors.border}80` }} />
      <Handle type="source" position={Position.Bottom} className="!w-3 !h-3 !border-2 hover:!w-4 hover:!h-4 transition-all" style={{ borderColor: colors.border, background: 'var(--bg-primary)', boxShadow: `0 0 4px ${colors.border}80` }} />
    </div>
  );
});
