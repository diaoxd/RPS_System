import { useState, useCallback, useEffect, useRef } from 'react';
import type { FlowDocument } from '../types/flow';

interface Props {
  open: boolean;
  doc: FlowDocument;
  onSave: (name: string) => void;
  onClose: () => void;
}

export function SaveDialog({ open, doc, onSave, onClose }: Props) {
  const [name, setName] = useState(doc.metadata.name);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setName(doc.metadata.name);
      setTimeout(() => inputRef.current?.select(), 50);
    }
  }, [open, doc.metadata.name]);

  const handleSave = useCallback(() => {
    const trimmed = name.trim();
    if (!trimmed) return;
    onSave(trimmed);
    onClose();
  }, [name, onSave, onClose]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === 'Enter') handleSave();
      if (e.key === 'Escape') onClose();
    },
    [handleSave, onClose]
  );

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50" onClick={onClose}>
      <div
        className="bg-[var(--bg-secondary)] border border-[var(--border-primary)] rounded-lg shadow-2xl p-5 w-[400px]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="text-sm font-semibold text-[var(--text-primary)] mb-4">保存策略规则流</div>

        <div className="space-y-3 text-xs">
          <div>
            <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">
              策略名称
            </label>
            <input
              ref={inputRef}
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              onKeyDown={handleKeyDown}
              className="w-full px-2 py-1.5 rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                         text-[var(--text-primary)] outline-none focus:border-[var(--accent-blue)] text-xs"
              placeholder="输入策略名称..."
            />
          </div>

          <div>
            <label className="block text-[10px] text-[var(--text-muted)] mb-1 font-semibold">
              导出文件名
            </label>
            <div className="text-[11px] text-[var(--text-secondary)] bg-[var(--bg-tertiary)] px-2 py-1.5 rounded border border-[var(--border-primary)] font-mono">
              {name.trim() || '未命名'}.flow.json
            </div>
          </div>

          <div className="text-[10px] text-[var(--text-muted)]">
            节点: {doc.flow.nodes.length} &nbsp;|&nbsp; 连线: {doc.flow.edges.length}
          </div>
        </div>

        <div className="flex justify-end gap-2 mt-4">
          <button
            onClick={onClose}
            className="px-3 py-1.5 text-xs rounded bg-[var(--bg-tertiary)] border border-[var(--border-primary)]
                       text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-primary)]"
          >
            取消
          </button>
          <button
            onClick={handleSave}
            disabled={!name.trim()}
            className="px-4 py-1.5 text-xs rounded bg-[var(--accent-blue)] text-white font-semibold
                       hover:brightness-110 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            💾 保存
          </button>
        </div>
      </div>
    </div>
  );
}
