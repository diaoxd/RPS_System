import type { FlowDocument } from '../types/flow';

const BASE_URL = '/api';

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error((err as { detail?: string }).detail || res.statusText);
  }
  return res.json();
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`);
  if (!res.ok) {
    throw new Error(res.statusText);
  }
  return res.json();
}

export async function validateFlowOnServer(doc: FlowDocument): Promise<{ valid: boolean; errors: string[] }> {
  return post('/flow/validate', doc);
}

export async function generateMermaidOnServer(doc: FlowDocument): Promise<string> {
  const result = await post<{ mermaid: string }>('/flow/mermaid', doc);
  return result.mermaid;
}

export async function getExecutionPlan(doc: FlowDocument): Promise<{
  name: string;
  stages: { stage: number; parallel: boolean; nodes: { id: string; name: string; type: string }[] }[];
}> {
  return post('/flow/plan', doc);
}

export async function getCatalog() {
  return get<{
    categories: { type: string; label: string; icon: string; items: unknown[] }[];
    savedPackages: unknown[];
  }>('/catalog');
}

export async function checkHealth(): Promise<boolean> {
  try {
    const res = await get<{ status: string }>('/health');
    return res.status === 'ok';
  } catch {
    return false;
  }
}
