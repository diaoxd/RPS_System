import { useCallback, useRef, useState } from 'react';
import { useFlowStore } from '../store/flowStore';
import { useUIStore } from '../store/uiStore';
import { validateFlow } from '../services/flowValidator';
import { exportDocument } from '../services/fileService';
import { NODE_TYPE_MERMAID_CLASS } from '../types/flow';
import { SaveDialog } from './SaveDialog';

export function Toolbar() {
  const store = useFlowStore();
  const uiStore = useUIStore();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [saveOpen, setSaveOpen] = useState(false);

  const isDirty = store.isDirty;
  const docName = store.document.metadata.name;

  const handleNew = useCallback(() => {
    if (isDirty && !confirm('当前更改未保存，确定新建？')) return;
    store.newDocument('未命名策略');
    uiStore.resetNav();
  }, [store, isDirty, uiStore]);

  const handleSave = useCallback(() => {
    setSaveOpen(true);
  }, []);

  const handleSaveConfirm = useCallback(
    (name: string) => {
      store.setFlowName(name);
      // Wait for store to settle, then export
      setTimeout(() => {
        exportDocument(store.document);
        store.markClean();
      }, 0);
    },
    [store]
  );

  const handleLoad = useCallback(() => {
    fileInputRef.current?.click();
  }, []);

  const handleFileChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        try {
          const doc = JSON.parse(reader.result as string);
          store.loadDocument(doc);
          uiStore.resetNav();
        } catch (err) {
          alert('文件格式错误：' + (err as Error).message);
        }
      };
      reader.readAsText(file);
      e.target.value = '';
    },
    [store, uiStore]
  );

  const handleValidate = useCallback(() => {
    const errors = validateFlow(store.document);
    if (errors.length === 0) {
      alert('✅ 规则流验证通过\n无环路，依赖完整，结构正确。');
    } else {
      alert('❌ 验证发现 ' + errors.length + ' 个问题：\n\n' + errors.map((e, i) => `${i + 1}. ${e}`).join('\n'));
    }
  }, [store.document]);

  const handleExportJSON = useCallback(() => {
    const json = JSON.stringify(store.document, null, 2);
    const blob = new Blob([json], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${docName}_${Date.now()}.flow.json`;
    a.click();
    URL.revokeObjectURL(url);
  }, [store.document, docName]);

  const handleExportMermaid = useCallback(() => {
    const mermaid = generateMermaid(store.document);
    navigator.clipboard.writeText(mermaid).then(() => {
      alert('Mermaid 代码已复制到剪贴板');
    });
  }, [store.document]);

  return (
    <div className="flex items-center gap-2 px-3 py-1.5 border-b border-[var(--border-primary)] bg-[var(--bg-secondary)]">
      {/* Logo / Title */}
      <div className="text-sm font-semibold text-[var(--accent-blue)] mr-2 whitespace-nowrap">
        策略规则流编辑器
      </div>

      <div className="w-px h-5 bg-[var(--border-primary)]" />

      {/* File operations */}
      <button onClick={handleNew} className="toolbar-btn" title="新建 (New)">📄 新建</button>
      <button onClick={handleSave} className="toolbar-btn" title="保存 (Save)">💾 保存</button>
      <button onClick={handleLoad} className="toolbar-btn" title="加载 (Load)">📂 加载</button>

      <input
        ref={fileInputRef}
        type="file"
        accept=".flow.json,.json"
        onChange={handleFileChange}
        className="hidden"
      />

      <div className="w-px h-5 bg-[var(--border-primary)]" />

      {/* Actions */}
      <button onClick={handleValidate} className="toolbar-btn" title="验证规则流">✅ 验证</button>
      <button onClick={handleExportJSON} className="toolbar-btn" title="导出 JSON">📋 JSON</button>
      <button onClick={handleExportMermaid} className="toolbar-btn" title="复制 Mermaid">📊 Mermaid</button>

      {/* Spacer */}
      <div className="flex-1" />

      {/* Document name + dirty indicator */}
      <span className="text-xs text-[var(--text-muted)]">
        {docName}
        {isDirty && <span className="text-[var(--accent-orange)] ml-1">●</span>}
      </span>

      {/* Panel toggles */}
      <button
        onClick={() => uiStore.toggleLeftPanel()}
        className={`toolbar-btn ${uiStore.leftPanelOpen ? 'text-[var(--accent-blue)]' : ''}`}
        title="切换策略目录"
      >
        ☰
      </button>
      <button
        onClick={() => uiStore.toggleRightPanel()}
        className={`toolbar-btn ${uiStore.rightPanelOpen ? 'text-[var(--accent-blue)]' : ''}`}
        title="切换属性面板"
      >
        ⚙
      </button>

      <SaveDialog
        open={saveOpen}
        doc={store.document}
        onSave={handleSaveConfirm}
        onClose={() => setSaveOpen(false)}
      />
    </div>
  );
}

// Inline toolbar button style
const style = document.createElement('style');
style.textContent = `
  .toolbar-btn {
    padding: 2px 8px;
    font-size: 11px;
    border-radius: 4px;
    border: 1px solid transparent;
    background: transparent;
    color: var(--text-secondary);
    cursor: pointer;
    white-space: nowrap;
    transition: all 0.15s;
  }
  .toolbar-btn:hover {
    background: var(--bg-tertiary);
    border-color: var(--border-primary);
    color: var(--text-primary);
  }
`;
document.head.appendChild(style);

function generateMermaid(doc: import('../types/flow').FlowDocument): string {
  const f = doc.flow;
  const lines: string[] = ['```mermaid', 'flowchart TD'];
  lines.push('  %% 颜色样式');
  lines.push('  classDef indicator fill:#1a2332,stroke:#42a5f5,color:#90caf9');
  lines.push('  classDef buy fill:#1a2e1a,stroke:#66bb6a,color:#a5d6a7');
  lines.push('  classDef risk fill:#2e1a1a,stroke:#ef5350,color:#ef9a9a');
  lines.push('  classDef sizer fill:#2e261a,stroke:#ffa726,color:#ffcc80');

  const byType: Record<string, typeof f.nodes> = {};
  for (const n of f.nodes) {
    (byType[n.type] ??= []).push(n);
  }

  for (const [type, nodes] of Object.entries(byType)) {
    const label = { INDICATOR: '指标计算', BUY: '买入触发', SELL: '卖出信号', RISK: '仓位管理', SIZER: '仓位限制' }[type] || type;
    lines.push(`  subgraph ${type}["${label}"]`);
    for (const n of nodes) {
      lines.push(`    ${n.id}["${n.name}"]`);
    }
    lines.push('  end');
  }

  for (const e of f.edges) {
    const label = e.label ? `|"${e.label}"|` : '';
    lines.push(`  ${e.source} -->${label} ${e.target}`);
  }

  for (const n of f.nodes) {
    const cls = NODE_TYPE_MERMAID_CLASS[n.type] || '';
    if (cls) lines.push(`  class ${n.id} ${cls}`);
  }

  lines.push('```');
  return lines.join('\n');
}
