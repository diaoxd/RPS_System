import { useCallback, useEffect } from 'react';
import { ReactFlowProvider } from '@xyflow/react';
import { CatalogPanel } from './catalog/CatalogPanel';
import { FlowCanvas } from './canvas/FlowCanvas';
import { Toolbar } from './toolbar/Toolbar';
import { PropertyPanel } from './props/PropertyPanel';
import { BreadcrumbBar } from './canvas/BreadcrumbBar';
import { FlowDescriptionBar } from './canvas/FlowDescriptionBar';
import { useUIStore } from './store/uiStore';

export default function App() {
  const leftPanelOpen = useUIStore((s) => s.leftPanelOpen);
  const rightPanelOpen = useUIStore((s) => s.rightPanelOpen);
  const leftPanelWidth = useUIStore((s) => s.leftPanelWidth);
  const rightPanelWidth = useUIStore((s) => s.rightPanelWidth);

  const handleKeyDown = useCallback((e: KeyboardEvent) => {
    if (e.key === 'Delete' || e.key === 'Backspace') {
      const activeEl = document.activeElement;
      if (activeEl && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA')) return;
      // delete handled by FlowCanvas
    }
  }, []);

  useEffect(() => {
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [handleKeyDown]);

  return (
    <ReactFlowProvider>
      <div className="flex flex-col h-screen bg-[var(--bg-primary)] text-[var(--text-primary)]">
        <Toolbar />

        <BreadcrumbBar />

        <FlowDescriptionBar />

        <div className="flex flex-1 overflow-hidden">
          {/* Left Panel — Catalog */}
          {leftPanelOpen && (
            <div
              style={{ width: leftPanelWidth }}
              className="flex-shrink-0 border-r border-[var(--border-primary)] bg-[var(--bg-secondary)] overflow-hidden"
            >
              <CatalogPanel />
            </div>
          )}

          {/* Center — Canvas */}
          <div className="flex-1 relative">
            <FlowCanvas />
          </div>

          {/* Right Panel — Properties */}
          {rightPanelOpen && (
            <div
              style={{ width: rightPanelWidth }}
              className="flex-shrink-0 border-l border-[var(--border-primary)] bg-[var(--bg-secondary)] overflow-hidden"
            >
              <PropertyPanel />
            </div>
          )}
        </div>
      </div>
    </ReactFlowProvider>
  );
}
