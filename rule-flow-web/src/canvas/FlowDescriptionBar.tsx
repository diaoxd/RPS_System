import { useCallback, useState, useRef, useEffect } from 'react';
import { useFlowStore } from '../store/flowStore';

export function FlowDescriptionBar() {
  const flow = useFlowStore((s) => s.getActiveFlow());
  const setFlowDescription = useFlowStore((s) => s.setFlowDescription);
  const desc = flow.description || '';
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(desc);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing) inputRef.current?.select();
  }, [editing]);

  const commit = useCallback(() => {
    setFlowDescription(draft.trim());
    setEditing(false);
  }, [draft, setFlowDescription]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === 'Enter') commit();
      if (e.key === 'Escape') {
        setDraft(desc);
        setEditing(false);
      }
    },
    [commit, desc]
  );

  if (!editing) {
    return (
      <div
        className="px-3 py-1 border-b border-[var(--border-primary)] bg-[var(--bg-secondary)] flex items-center gap-2 cursor-text min-h-[28px]"
        onClick={() => {
          setDraft(desc);
          setEditing(true);
        }}
        title="点击编辑策略备注"
      >
        <span className="text-[10px] text-[var(--text-muted)] shrink-0">备注:</span>
        <span className="text-[10px] text-[var(--text-secondary)] truncate">
          {desc || '点击添加策略说明...'}
        </span>
      </div>
    );
  }

  return (
    <div className="px-3 py-1 border-b border-[var(--border-primary)] bg-[var(--bg-secondary)] flex items-center gap-2 min-h-[28px]">
      <span className="text-[10px] text-[var(--text-muted)] shrink-0">备注:</span>
      <input
        ref={inputRef}
        type="text"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={handleKeyDown}
        className="flex-1 px-1 py-0 text-[10px] bg-transparent border-b border-[var(--accent-blue)] text-[var(--text-primary)] outline-none"
        placeholder="策略用途、设计思路..."
      />
    </div>
  );
}
