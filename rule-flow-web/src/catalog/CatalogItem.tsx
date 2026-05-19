import { type DragEvent } from 'react';
import type { CatalogItem } from '../types/flow';
import { NODE_TYPE_COLORS } from '../types/flow';

interface Props {
  item: CatalogItem;
}

export function onCatalogDragStart(e: DragEvent<HTMLDivElement>, item: CatalogItem) {
  e.dataTransfer.setData('application/json', JSON.stringify(item));
  e.dataTransfer.effectAllowed = 'copy';
}

export function CatalogTreeItem({ item }: Props) {
  const colors = NODE_TYPE_COLORS[item.nodeType];

  const tooltip = [
    item.fullName,
    '',
    item.description,
    item.params.length > 0
      ? '\n参数: ' + item.params.map((p) => `${p.label}=${p.default}`).join(', ')
      : '',
    item.requiredColumns.length > 0
      ? '\n所需数据: ' + item.requiredColumns.join(', ')
      : '',
  ].join('\n');

  return (
    <div
      draggable
      onDragStart={(e) => onCatalogDragStart(e as unknown as DragEvent<HTMLDivElement>, item)}
      className="px-2 py-1 rounded cursor-grab border border-transparent
                 hover:border-[var(--border-primary)] hover:bg-[var(--bg-tertiary)]
                 active:cursor-grabbing transition-colors"
      title={tooltip}
    >
      <div className="text-[11px] font-medium truncate" style={{ color: colors.text }}>
        {item.name}
      </div>
    </div>
  );
}
