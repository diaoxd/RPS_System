import { create } from 'zustand';

interface NavigationEntry {
  flowId: string;
  flowName: string;
  parentNodeId: string | null; // null = root
}

interface UIState {
  // Panels
  leftPanelOpen: boolean;
  rightPanelOpen: boolean;
  leftPanelWidth: number;
  rightPanelWidth: number;

  // Selection
  selectedNodeId: string | null;
  selectedEdgeId: string | null;

  // Navigation (for nested sub-flows)
  navStack: NavigationEntry[];
  currentFlowId: string;

  // Drag state
  isDragging: boolean;

  // Actions
  toggleLeftPanel: () => void;
  toggleRightPanel: () => void;
  setLeftPanelWidth: (w: number) => void;
  setRightPanelWidth: (w: number) => void;
  selectNode: (id: string | null) => void;
  selectEdge: (id: string | null) => void;
  setDragging: (v: boolean) => void;

  // Navigation actions
  pushNav: (entry: NavigationEntry) => void;
  popNavTo: (index: number) => void;
  resetNav: () => void;
}

export const useUIStore = create<UIState>((set, get) => ({
  leftPanelOpen: true,
  rightPanelOpen: true,
  leftPanelWidth: 280,
  rightPanelWidth: 320,
  selectedNodeId: null,
  selectedEdgeId: null,
  navStack: [],
  currentFlowId: 'root',
  isDragging: false,

  toggleLeftPanel: () => set((s) => ({ leftPanelOpen: !s.leftPanelOpen })),
  toggleRightPanel: () => set((s) => ({ rightPanelOpen: !s.rightPanelOpen })),
  setLeftPanelWidth: (w) => set({ leftPanelWidth: w }),
  setRightPanelWidth: (w) => set({ rightPanelWidth: w }),

  selectNode: (id) => set({ selectedNodeId: id, selectedEdgeId: null }),
  selectEdge: (id) => set({ selectedEdgeId: id, selectedNodeId: null }),
  setDragging: (v) => set({ isDragging: v }),

  pushNav: (entry) =>
    set((s) => ({
      navStack: [...s.navStack, entry],
      currentFlowId: entry.flowId,
      selectedNodeId: null,
      selectedEdgeId: null,
    })),

  popNavTo: (index) => {
    const { navStack } = get();
    if (index < 0) {
      set({ navStack: [], currentFlowId: 'root', selectedNodeId: null, selectedEdgeId: null });
      return;
    }
    const newStack = navStack.slice(0, index + 1);
    set({
      navStack: newStack,
      currentFlowId: newStack[newStack.length - 1]?.flowId ?? 'root',
      selectedNodeId: null,
      selectedEdgeId: null,
    });
  },

  resetNav: () => set({ navStack: [], currentFlowId: 'root', selectedNodeId: null, selectedEdgeId: null }),
}));
