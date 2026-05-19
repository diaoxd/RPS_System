import { create } from 'zustand';
import type { FlowDocument, FlowJson, FlowNodeDef, FlowEdgeDef, FlowSettings } from '../types/flow';
import { createEmptyDocument, NodeType, DEFAULT_FLOW_SETTINGS } from '../types/flow';
import { generateId } from '../utils/idGen';

interface FlowState {
  // Current document
  document: FlowDocument;
  isDirty: boolean;

  // Active flow view (affected by nav stack in uiStore)
  activeFlowId: string;

  // Document CRUD
  newDocument: (name: string) => void;
  loadDocument: (doc: FlowDocument) => void;
  getDocument: () => FlowDocument;

  // Flow CRUD (on active flow)
  getActiveFlow: () => FlowJson;
  setFlowName: (name: string) => void;
  setFlowDescription: (desc: string) => void;
  setFlowSettings: (settings: Partial<FlowSettings>) => void;

  // Node CRUD
  addNode: (def: Omit<FlowNodeDef, 'id'>, position?: { x: number; y: number }) => string;
  updateNode: (id: string, patch: Partial<FlowNodeDef>) => void;
  removeNode: (id: string) => void;
  getNode: (id: string) => FlowNodeDef | undefined;

  // Edge CRUD
  addEdge: (source: string, target: string, label?: string) => string;
  removeEdge: (id: string) => void;
  updateEdge: (id: string, patch: Partial<FlowEdgeDef>) => void;

  // Sub-flow management
  createSubFlow: (nodeIds: string[]) => string; // returns subflow node id
  deleteSubFlow: (subFlowId: string) => void;
  getSubFlow: (id: string) => FlowJson | undefined;

  // Mark dirty
  markDirty: () => void;
  markClean: () => void;
}

export const useFlowStore = create<FlowState>((set, get) => ({
  document: createEmptyDocument('未命名策略'),
  isDirty: false,
  activeFlowId: 'root',

  newDocument: (name) => set({ document: createEmptyDocument(name), isDirty: false, activeFlowId: 'root' }),

  loadDocument: (doc) => set({ document: doc, isDirty: false, activeFlowId: 'root' }),

  getDocument: () => get().document,

  // ── Active flow helpers ──

  getActiveFlow: () => {
    const { document, activeFlowId } = get();
    if (activeFlowId === 'root') return document.flow;
    return document.subFlows[activeFlowId] ?? document.flow;
  },

  setFlowName: (name) =>
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      flow.name = name;
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow, metadata: { ...s.document.metadata, name, updatedAt: new Date().toISOString() } }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: flow } }, isDirty: true };
    }),

  setFlowDescription: (desc) =>
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      flow.description = desc;
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: flow } }, isDirty: true };
    }),

  setFlowSettings: (settings) =>
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      flow.settings = { ...flow.settings, ...settings };
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: flow } }, isDirty: true };
    }),

  // ── Node CRUD ──

  addNode: (def, position) => {
    const id = generateId();
    const node: FlowNodeDef = { ...def, id, position: position || { x: 0, y: 0 } };
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      const nodes = [...flow.nodes, node];
      const newFlow = { ...flow, nodes };
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow: newFlow }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: newFlow } }, isDirty: true };
    });
    return id;
  },

  updateNode: (id, patch) =>
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      const nodes = flow.nodes.map((n) => {
        if (n.id !== id) return n;
        // Deep-merge position so it doesn't get lost
        const merged = { ...n, ...patch };
        if (patch.position) {
          merged.position = { ...n.position, ...patch.position };
        }
        return merged;
      });
      const newFlow = { ...flow, nodes };
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow: newFlow }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: newFlow } }, isDirty: true };
    }),

  removeNode: (id) =>
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      const nodes = flow.nodes.filter((n) => n.id !== id);
      const edges = flow.edges.filter((e) => e.source !== id && e.target !== id);
      const newFlow = { ...flow, nodes, edges };
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow: newFlow }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: newFlow } }, isDirty: true };
    }),

  getNode: (id) => {
    const flow = get().getActiveFlow();
    return flow.nodes.find((n) => n.id === id);
  },

  // ── Edge CRUD ──

  addEdge: (source, target, label) => {
    const id = generateId();
    const edge: FlowEdgeDef = { id, source, target, label: label || '', edgeKind: 'explicit' };
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      const edges = [...flow.edges, edge];
      const newFlow = { ...flow, edges };
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow: newFlow }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: newFlow } }, isDirty: true };
    });
    return id;
  },

  removeEdge: (id) =>
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      const edges = flow.edges.filter((e) => e.id !== id);
      const newFlow = { ...flow, edges };
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow: newFlow }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: newFlow } }, isDirty: true };
    }),

  updateEdge: (id, patch) =>
    set((s) => {
      const flow = s.activeFlowId === 'root' ? { ...s.document.flow } : { ...s.document.subFlows[s.activeFlowId] };
      const edges = flow.edges.map((e) => (e.id === id ? { ...e, ...patch } : e));
      const newFlow = { ...flow, edges };
      if (s.activeFlowId === 'root') {
        return { document: { ...s.document, flow: newFlow }, isDirty: true };
      }
      return { document: { ...s.document, subFlows: { ...s.document.subFlows, [s.activeFlowId]: newFlow } }, isDirty: true };
    }),

  // ── Sub-flow ──

  createSubFlow: (nodeIds) => {
    const { document, activeFlowId } = get();
    const parentFlow = activeFlowId === 'root' ? document.flow : document.subFlows[activeFlowId];
    const selectedNodes = parentFlow.nodes.filter((n) => nodeIds.includes(n.id));
    const subFlowId = generateId();
    const subFlowName = `策略包_${subFlowId.slice(0, 6)}`;

    const subFlow: FlowJson = {
      id: subFlowId,
      name: subFlowName,
      description: '',
      nodes: selectedNodes.map((n) => ({ ...n })),
      edges: parentFlow.edges.filter((e) => nodeIds.includes(e.source) && nodeIds.includes(e.target)),
      settings: { ...DEFAULT_FLOW_SETTINGS },
    };

    // Replace selected nodes with a single SUBFLOW node
    const remainingNodes = parentFlow.nodes.filter((n) => !nodeIds.includes(n.id));
    const subFlowNode: FlowNodeDef = {
      id: generateId(),
      type: NodeType.SUBFLOW,
      name: subFlowName,
      description: `包含 ${selectedNodes.length} 个子策略`,
      strategyRef: { module: '', class: '' },
      params: { subFlowId },
    };
    const remainingEdges = parentFlow.edges.filter(
      (e) => !nodeIds.includes(e.source) && !nodeIds.includes(e.target)
    );

    const newParentFlow: FlowJson = {
      ...parentFlow,
      nodes: [...remainingNodes, subFlowNode],
      edges: remainingEdges,
    };

    const newSubFlows = { ...document.subFlows, [subFlowId]: subFlow };

    if (activeFlowId === 'root') {
      set({ document: { ...document, flow: newParentFlow, subFlows: newSubFlows }, isDirty: true });
    } else {
      set({
        document: { ...document, subFlows: { ...newSubFlows, [activeFlowId]: newParentFlow } },
        isDirty: true,
      });
    }
    return subFlowNode.id;
  },

  deleteSubFlow: (subFlowId) => {
    set((s) => {
      const newSubFlows = { ...s.document.subFlows };
      delete newSubFlows[subFlowId];
      return { document: { ...s.document, subFlows: newSubFlows }, isDirty: true };
    });
  },

  getSubFlow: (id) => get().document.subFlows[id],

  // ── Dirty tracking ──

  markDirty: () => set({ isDirty: true }),
  markClean: () => set({ isDirty: false }),
}));
