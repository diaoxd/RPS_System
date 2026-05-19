let counter = 0;
export function generateId(): string {
  return `n_${Date.now()}_${++counter}`;
}
