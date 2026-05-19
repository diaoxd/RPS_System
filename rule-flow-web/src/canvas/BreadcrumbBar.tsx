import { useUIStore } from '../store/uiStore';
import { useFlowStore } from '../store/flowStore';

export function BreadcrumbBar() {
  const navStack = useUIStore((s) => s.navStack);
  const popNavTo = useUIStore((s) => s.popNavTo);
  const doc = useFlowStore((s) => s.document);

  if (navStack.length === 0) return null;

  return (
    <div className="flex items-center gap-1 px-3 py-1.5 text-[11px] border-b border-[var(--border-primary)] bg-[var(--bg-tertiary)] overflow-x-auto">
      <button
        onClick={() => popNavTo(-1)}
        className="text-[var(--accent-blue)] hover:underline whitespace-nowrap"
      >
        📁 {doc.metadata.name}
      </button>

      {navStack.map((entry, i) => (
        <span key={entry.flowId} className="flex items-center gap-1 whitespace-nowrap">
          <span className="text-[var(--text-muted)]">/</span>
          {i === navStack.length - 1 ? (
            <span className="text-[var(--text-primary)] font-medium">📦 {entry.flowName}</span>
          ) : (
            <button
              onClick={() => popNavTo(i)}
              className="text-[var(--accent-blue)] hover:underline"
            >
              📦 {entry.flowName}
            </button>
          )}
        </span>
      ))}
    </div>
  );
}
