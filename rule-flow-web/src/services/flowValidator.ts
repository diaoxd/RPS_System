import type { FlowDocument, FlowJson } from '../types/flow';
import { NodeType, PHASE_ORDER } from '../types/flow';

export function validateFlow(doc: FlowDocument): string[] {
  const errors: string[] = [];
  validateFlowJson(doc.flow, '根流', errors);

  for (const [id, subFlow] of Object.entries(doc.subFlows)) {
    validateFlowJson(subFlow, `策略包 "${subFlow.name}" (${id})`, errors);
  }

  return errors;
}

function validateFlowJson(flow: FlowJson, label: string, errors: string[]) {
  const nodeIds = new Set(flow.nodes.map((n) => n.id));

  // 1. Dependency completeness
  for (const n of flow.nodes) {
    for (const depId of (n as any).depends || []) {
      if (!nodeIds.has(depId)) {
        errors.push(`${label}: 节点 "${n.name}" 依赖不存在的节点 ${depId}`);
      }
    }
  }

  // 2. Edge references
  for (const e of flow.edges) {
    if (!nodeIds.has(e.source)) {
      errors.push(`${label}: 边 ${e.id} 的源节点 ${e.source} 不存在`);
    }
    if (!nodeIds.has(e.target)) {
      errors.push(`${label}: 边 ${e.id} 的目标节点 ${e.target} 不存在`);
    }
  }

  // 3. Cycle detection (Kahn's algorithm)
  const inDegree = new Map<string, number>();
  const adj = new Map<string, string[]>();

  for (const n of flow.nodes) {
    inDegree.set(n.id, 0);
    adj.set(n.id, []);
  }

  for (const e of flow.edges) {
    adj.get(e.source)?.push(e.target);
    inDegree.set(e.target, (inDegree.get(e.target) || 0) + 1);
  }

  const queue: string[] = [];
  for (const [id, deg] of inDegree) {
    if (deg === 0) queue.push(id);
  }

  let resolved = 0;
  while (queue.length > 0) {
    const cur = queue.shift()!;
    resolved++;
    for (const neighbor of adj.get(cur) || []) {
      const newDeg = (inDegree.get(neighbor) || 1) - 1;
      inDegree.set(neighbor, newDeg);
      if (newDeg === 0) queue.push(neighbor);
    }
  }

  if (resolved !== flow.nodes.length) {
    errors.push(`${label}: 检测到环路！${flow.nodes.length - resolved} 个节点无法解析`);
  }

  // 4. Phase ordering (warnings only for non-SUBFLOW nodes)
  for (const e of flow.edges) {
    const srcNode = flow.nodes.find((n) => n.id === e.source);
    const tgtNode = flow.nodes.find((n) => n.id === e.target);
    if (!srcNode || !tgtNode) continue;
    if (srcNode.type === NodeType.SUBFLOW || tgtNode.type === NodeType.SUBFLOW) continue;
    if (srcNode.type === NodeType.START || srcNode.type === NodeType.END) continue;
    if (tgtNode.type === NodeType.START || tgtNode.type === NodeType.END) continue;

    const srcPhase = PHASE_ORDER.indexOf(srcNode.type);
    const tgtPhase = PHASE_ORDER.indexOf(tgtNode.type);
    if (srcPhase > tgtPhase) {
      errors.push(
        `${label}: 阶段顺序警告 — "${srcNode.name}" (${srcNode.type}) 连接到 "${tgtNode.name}" (${tgtNode.type})，后阶段不应依赖前阶段`
      );
    }
  }
}
