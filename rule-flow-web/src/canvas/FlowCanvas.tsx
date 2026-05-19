import { useCallback, useMemo, useState } from 'react';
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  type Node,
  type Edge,
  type Connection,
  type OnNodesChange,
  type OnEdgesChange,
  type NodeTypes,
  type EdgeTypes,
  useReactFlow,
  ReactFlowProvider,
  BackgroundVariant,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';

import { useFlowStore } from '../store/flowStore';
import { useUIStore } from '../store/uiStore';
import { NodeType, NODE_TYPE_COLORS } from '../types/flow';
import type { FlowNodeDef, FlowEdgeDef } from '../types/flow';

import { BaseFlowNode } from './nodes/BaseFlowNode';
import { SubFlowNode } from './nodes/SubFlowNode';
import { StartEndNode } from './nodes/StartEndNode';
import { DependEdge } from './edges/DependEdge';
import { useDropHandler } from './DropHandler';
import { flowToReactFlow, START_ID, END_ID } from '../services/flowSerializer';

const NODE_TYPES: NodeTypes = {
  flowNode: BaseFlowNode,
  subFlowNode: SubFlowNode,
  startEndNode: StartEndNode,
};

const EDGE_TYPES: EdgeTypes = {
  dependEdge: DependEdge,
};

export function FlowCanvas() {
  const store = useFlowStore();
  const uiStore = useUIStore();
  const rfInstance = useReactFlow();

  const doc = store.document;
  const activeFlowId = uiStore.currentFlowId;
  const flowData = store.getActiveFlow();

  // START/END positions stay fixed regardless of business node changes
  const [startPos, setStartPos] = useState({ x: 70, y: -70 });
  const [endPos, setEndPos] = useState({ x: 70, y: 200 });

  const { nodes: rfNodes, edges: rfEdges } = useMemo(
    () => flowToReactFlow(flowData, startPos, endPos),
    [flowData, startPos, endPos]
  );

  const { onDragOver, onDrop } = useDropHandler();

  const onConnect = useCallback(
    (conn: Connection) => {
      if (!conn.source || !conn.target) return;
      store.addEdge(conn.source, conn.target);
    },
    [store]
  );

  const onNodesChange: OnNodesChange = useCallback(
    (changes) => {
      for (const ch of changes) {
        if (ch.id === START_ID) {
          if (ch.type === 'position' && ch.position) setStartPos(ch.position);
          continue;
        }
        if (ch.id === END_ID) {
          if (ch.type === 'position' && ch.position) setEndPos(ch.position);
          continue;
        }
        if (ch.type === 'position' && ch.position) {
          store.updateNode(ch.id, { position: ch.position });
        }
        if (ch.type === 'remove') {
          store.removeNode(ch.id);
        }
      }
    },
    [store]
  );

  const onEdgesChange: OnEdgesChange = useCallback(
    (changes) => {
      for (const ch of changes) {
        if (ch.type === 'remove') {
          store.removeEdge(ch.id);
        }
      }
    },
    [store]
  );

  const onNodeClick = useCallback(
    (_e: React.MouseEvent, node: Node) => {
      uiStore.selectNode(node.id);
    },
    [uiStore]
  );

  const onEdgeClick = useCallback(
    (_e: React.MouseEvent, edge: Edge) => {
      uiStore.selectEdge(edge.id);
    },
    [uiStore]
  );

  const onPaneClick = useCallback(() => {
    uiStore.selectNode(null);
    uiStore.selectEdge(null);
  }, [uiStore]);

  const onNodeDoubleClick = useCallback(
    (_e: React.MouseEvent, node: Node) => {
      const flowNode = flowData.nodes.find((n) => n.id === node.id);
      if (flowNode?.type === NodeType.SUBFLOW && flowNode.params?.subFlowId) {
        const subFlowId = flowNode.params.subFlowId as string;
        const subFlow = store.document.subFlows[subFlowId];
        if (subFlow) {
          uiStore.pushNav({
            flowId: subFlowId,
            flowName: subFlow.name,
            parentNodeId: node.id,
          });
        }
      }
    },
    [flowData, store.document.subFlows, uiStore]
  );

  return (
    <div className="w-full h-full relative" onDragOver={onDragOver} onDrop={onDrop}>
      <ReactFlow
        nodes={rfNodes}
        edges={rfEdges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        onNodeClick={onNodeClick}
        onEdgeClick={onEdgeClick}
        onPaneClick={onPaneClick}
        onNodeDoubleClick={onNodeDoubleClick}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        fitView
        snapToGrid
        snapGrid={[15, 15]}
        deleteKeyCode={['Delete', 'Backspace']}
        multiSelectionKeyCode="Shift"
        selectionOnDrag
        panOnDrag={[2]}
        selectNodesOnDrag
        defaultEdgeOptions={{
          type: 'dependEdge',
          animated: false,
        }}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#30363d" />
        <Controls className="!bg-[var(--bg-tertiary)]" />
        <MiniMap
          nodeColor={(node) => {
            const t = (node.data as { nodeType?: string })?.nodeType as NodeType;
            return t ? NODE_TYPE_COLORS[t].border : '#666';
          }}
          maskColor="rgba(0,0,0,0.7)"
          className="!bg-[var(--bg-secondary)]"
        />
      </ReactFlow>
    </div>
  );
}
