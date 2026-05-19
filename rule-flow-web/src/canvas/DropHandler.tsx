import { useCallback } from 'react';
import { useReactFlow } from '@xyflow/react';
import { useFlowStore } from '../store/flowStore';
import type { CatalogItem, FlowNodeDef } from '../types/flow';

export function useDropHandler() {
  const { screenToFlowPosition } = useReactFlow();
  const addNode = useFlowStore((s) => s.addNode);

  const onDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
  }, []);

  const onDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      const raw = e.dataTransfer.getData('application/json');
      if (!raw) return;

      try {
        const item: CatalogItem = JSON.parse(raw);
        const pos = screenToFlowPosition({ x: e.clientX, y: e.clientY });

        const nodeDef: Omit<FlowNodeDef, 'id'> = {
          type: item.nodeType,
          name: item.name,
          description: item.description,
          strategyRef: { ...item.strategyRef },
          params: {},
        };

        if (item.params) {
          for (const p of item.params) {
            nodeDef.params[p.key] = p.default;
          }
        }

        addNode(nodeDef, pos);
      } catch (err) {
        console.error('Drop parse error:', err);
      }
    },
    [addNode, screenToFlowPosition]
  );

  return { onDragOver, onDrop };
}
