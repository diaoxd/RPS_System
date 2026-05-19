// ═══ 核心数据模型 — 与 Python StrategyFlow 对应 ═══

export enum NodeType {
  INDICATOR = 'INDICATOR',
  BUY = 'BUY',
  SELL = 'SELL',
  RISK = 'RISK',
  SIZER = 'SIZER',
  SUBFLOW = 'SUBFLOW',
  START = 'START',
  END = 'END',
}

export const NODE_TYPE_LABELS: Record<NodeType, string> = {
  [NodeType.INDICATOR]: '指标计算',
  [NodeType.BUY]: '买入触发',
  [NodeType.SELL]: '卖出信号',
  [NodeType.RISK]: '仓位管理',
  [NodeType.SIZER]: '仓位限制',
  [NodeType.SUBFLOW]: '策略包',
  [NodeType.START]: '起点',
  [NodeType.END]: '终点',
};

export const NODE_TYPE_MERMAID_CLASS: Partial<Record<NodeType, string>> = {
  [NodeType.INDICATOR]: 'indicator',
  [NodeType.BUY]: 'buy',
  [NodeType.SELL]: 'risk',
  [NodeType.RISK]: 'risk',
  [NodeType.SIZER]: 'sizer',
};

export const NODE_TYPE_COLORS: Record<NodeType, { bg: string; border: string; text: string }> = {
  [NodeType.INDICATOR]: { bg: '#1a2332', border: '#42a5f5', text: '#90caf9' },
  [NodeType.BUY]: { bg: '#1a2e1a', border: '#66bb6a', text: '#a5d6a7' },
  [NodeType.SELL]: { bg: '#2e1a1a', border: '#ef5350', text: '#ef9a9a' },
  [NodeType.RISK]: { bg: '#2e1a1a', border: '#ef5350', text: '#ef9a9a' },
  [NodeType.SIZER]: { bg: '#2e261a', border: '#ffa726', text: '#ffcc80' },
  [NodeType.SUBFLOW]: { bg: '#261a2e', border: '#ab47bc', text: '#ce93d8' },
  [NodeType.START]: { bg: '#1a1a2e', border: '#78909c', text: '#b0bec5' },
  [NodeType.END]: { bg: '#1a1a2e', border: '#78909c', text: '#b0bec5' },
};

// 阶段顺序（用于布局和验证）
export const PHASE_ORDER: NodeType[] = [
  NodeType.INDICATOR,
  NodeType.BUY,
  NodeType.SELL,
  NodeType.SIZER,
  NodeType.RISK,
];

export function phaseIndex(type: NodeType): number {
  const i = PHASE_ORDER.indexOf(type);
  return i >= 0 ? i : PHASE_ORDER.length;
}

// ═══ Strategy reference ═══

export interface StrategyRef {
  module: string;
  class: string;
  defaultParams?: Record<string, unknown>;
}

// ═══ Parameter definition for UI ═══

export interface ParamDef {
  key: string;
  label: string;
  type: 'int' | 'float' | 'bool' | 'string' | 'select';
  default: unknown;
  options?: { label: string; value: unknown }[];
  min?: number;
  max?: number;
  step?: number;
  description?: string;
}

// ═══ Catalog item ═══

export interface CatalogItem {
  id: string;
  name: string;
  fullName: string;
  description: string;
  nodeType: NodeType;
  strategyRef: StrategyRef;
  params: ParamDef[];
  requiredColumns: string[];
  outputColumns: string[];
}

// ═══ Flow node definition ═══

export interface FlowNodeDef {
  id: string;
  type: NodeType;
  name: string;
  description: string;
  strategyRef: StrategyRef;
  params: Record<string, unknown>;
  position?: { x: number; y: number };
}

// ═══ Flow edge definition ═══

export interface FlowEdgeDef {
  id: string;
  source: string;
  target: string;
  label: string;
  edgeKind: 'explicit' | 'sequential_risk';
}

// ═══ A single flow (top-level or nested) ═══

export interface FlowJson {
  id: string;
  name: string;
  description: string;
  nodes: FlowNodeDef[];
  edges: FlowEdgeDef[];
  settings: FlowSettings;
  viewport?: { x: number; y: number; zoom: number };
}

// ═══ Flow-level settings ═══

export interface FlowSettings {
  buy_mode: 'and' | 'or' | 'first';
  sell_mode: 'and' | 'or' | null;
  deduplicate_buy: boolean;
}

export const DEFAULT_FLOW_SETTINGS: FlowSettings = {
  buy_mode: 'or',
  sell_mode: null,
  deduplicate_buy: true,
};

// ═══ Top-level document ═══

export interface FlowDocument {
  version: string;
  metadata: {
    name: string;
    description: string;
    createdAt: string;
    updatedAt: string;
  };
  flow: FlowJson;
  // Sub-flows indexed by their ID (for nested strategy packages)
  subFlows: Record<string, FlowJson>;
}

export function createEmptyDocument(name: string): FlowDocument {
  const now = new Date().toISOString();
  return {
    version: '1.0',
    metadata: {
      name,
      description: '',
      createdAt: now,
      updatedAt: now,
    },
    flow: {
      id: 'root',
      name,
      description: '',
      nodes: [],
      edges: [],
      settings: { ...DEFAULT_FLOW_SETTINGS },
    },
    subFlows: {},
  };
}
