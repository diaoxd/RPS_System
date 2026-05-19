import type { FlowDocument } from '../types/flow';

export function exportDocument(doc: FlowDocument) {
  const json = JSON.stringify(doc, null, 2);
  const blob = new Blob([json], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${doc.metadata.name}_${Date.now()}.flow.json`;
  a.click();
  URL.revokeObjectURL(url);
}

export function importDocument(json: string): FlowDocument {
  const doc = JSON.parse(json) as FlowDocument;
  if (!doc.version || !doc.flow) {
    throw new Error('无效的规则流文件格式');
  }
  return doc;
}
