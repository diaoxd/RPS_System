import { useUIStore } from '../store/uiStore';
import { useFlowStore } from '../store/flowStore';
import { NodePropsEditor } from './NodePropsEditor';
import { EdgePropsEditor } from './EdgePropsEditor';
import { FlowSettingsEditor } from './FlowSettingsEditor';

export function PropertyPanel() {
  const selectedNodeId = useUIStore((s) => s.selectedNodeId);
  const selectedEdgeId = useUIStore((s) => s.selectedEdgeId);
  const flow = useFlowStore((s) => s.getActiveFlow());
  const selectedNode = useFlowStore((s) =>
    selectedNodeId ? s.getActiveFlow().nodes.find((n) => n.id === selectedNodeId) : undefined
  );
  const selectedEdge = selectedEdgeId
    ? flow.edges.find((e) => e.id === selectedEdgeId)
    : undefined;

  return (
    <div className="flex flex-col h-full overflow-y-auto">
      <div className="p-3 border-b border-[var(--border-primary)]">
        <div className="text-xs font-semibold text-[var(--text-secondary)] uppercase tracking-wider">
          属性面板
        </div>
      </div>

      <div className="flex-1 overflow-y-auto">
        {selectedNode ? (
          <NodePropsEditor node={selectedNode} />
        ) : selectedEdge ? (
          <EdgePropsEditor edge={selectedEdge} />
        ) : (
          <FlowSettingsEditor />
        )}
      </div>
    </div>
  );
}
