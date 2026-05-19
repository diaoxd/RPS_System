import type { Node, Edge } from '@xyflow/react';
import type { FlowJson, FlowNodeDef, FlowEdgeDef } from '../types/flow';
import { NodeType } from '../types/flow';

export const START_ID = '__start__';
export const END_ID = '__end__';

// Fixed default positions for START/END (canvas origin as reference)
const START_DEFAULT_POS = { x: 70, y: -70 };
const END_DEFAULT_POS = { x: 70, y: 200 };

/**
 * Convert FlowJson (our data model) -> ReactFlow graph (for the canvas)
 */
export function flowToReactFlow(
  flow: FlowJson,
  startPos?: { x: number; y: number },
  endPos?: { x: number; y: number }
): { nodes: Node[]; edges: Edge[] } {
  const nodes: Node[] = [];
  const edges: Edge[] = [];

  for (const fn of flow.nodes) {
    const isSubFlow = fn.type === NodeType.SUBFLOW;
    const nodeType = isSubFlow ? 'subFlowNode' : 'flowNode';

    nodes.push({
      id: fn.id,
      type: nodeType,
      position: fn.position ?? { x: 0, y: 0 },
      data: {
        nodeDef: fn,
        nodeType: fn.type,
      },
      draggable: true,
      connectable: true,
    });
  }

  for (const fe of flow.edges) {
    edges.push({
      id: fe.id,
      source: fe.source,
      target: fe.target,
      type: 'dependEdge',
      label: fe.label,
      animated: false,
    });
  }

  // ── START / END markers with fixed positions ──
  nodes.push({
    id: START_ID,
    type: 'startEndNode',
    position: startPos ?? START_DEFAULT_POS,
    data: { variant: 'start' },
    draggable: true,
    connectable: true,
    selectable: true,
    deletable: false,
  } as Node);

  nodes.push({
    id: END_ID,
    type: 'startEndNode',
    position: endPos ?? END_DEFAULT_POS,
    data: { variant: 'end' },
    draggable: true,
    connectable: true,
    selectable: true,
    deletable: false,
  } as Node);

  return { nodes, edges };
}

/**
 * Convert ReactFlow graph back to FlowJson node/edge definitions.
 * Used when serializing the current canvas state.
 */
export function reactFlowToFlowDefs(
  rfNodes: Node[],
  rfEdges: Edge[],
  existingNodes: FlowNodeDef[]
): { nodes: FlowNodeDef[]; edges: FlowEdgeDef[] } {
  const existingMap = new Map(existingNodes.map((n) => [n.id, n]));

  const nodes: FlowNodeDef[] = rfNodes
    .filter((n) => n.type !== 'startEndNode')
    .map((n) => {
      const existing = existingMap.get(n.id);
      const data = n.data as { nodeDef?: FlowNodeDef };
      return data.nodeDef || existing || {
        id: n.id,
        type: NodeType.INDICATOR,
        name: n.id,
        description: '',
        strategyRef: { module: '', class: '' },
        params: {},
      };
    });

  const edges: FlowEdgeDef[] = rfEdges.map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    label: (e.label as string) || '',
    edgeKind: 'explicit',
  }));

  return { nodes, edges };
}
