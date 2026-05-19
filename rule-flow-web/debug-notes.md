# 规则流编辑器 — 开发排错记录

## 1. 新拖入节点覆盖已有节点（所有节点堆叠在原点）

**现象**：从左侧目录拖入新策略到画布，新节点会覆盖原有节点，所有节点挤在一起。

**原因**：三处代码缺陷叠加：
- `FlowNodeDef` 类型没有 `position` 字段，节点位置无处持久化
- `flowStore.addNode()` 接收了 `position` 参数但直接丢弃，未存入 `FlowNodeDef`
- `flowToReactFlow()` 硬编码 `position: { x: 0, y: 0 }`，所有节点的位置都写死为原点

**修复**（涉及4个文件）：
1. `src/types/flow.ts` — `FlowNodeDef` 接口增加 `position?: { x: number; y: number }`
2. `src/store/flowStore.ts` — `addNode()` 将 `position` 写入节点：`{ ...def, id, position: position || { x: 0, y: 0 } }`
3. `src/services/flowSerializer.ts` — `flowToReactFlow()` 改为 `position: fn.position ?? { x: 0, y: 0 }`
4. `src/canvas/FlowCanvas.tsx` — `onNodesChange` 中拖拽结束后调用 `store.updateNode(ch.id, { position: ch.position })` 持久化新位置

---

## 2. 连接点（Handle）太小看不清，用户不知道怎么连线

**现象**：节点顶部/底部的连接圆点 12px，深色背景下几乎不可见。

**原因**：Handle 尺寸小（`!w-3 !h-3`）、颜色与背景融为一体、无交互反馈。

**修复**（`src/canvas/nodes/BaseFlowNode.tsx` + `SubFlowNode.tsx`）：
- 尺寸加大：`!w-3.5 !h-3.5`
- 增加发光效果：`boxShadow: 0 0 6px ${colors.border}80`
- 悬停放大：`hover:!w-5 hover:!h-5 transition-all`
- 背景色使用 `--bg-primary` 提高对比度

---

## 3. 缺少策略流起点和终点标记

**现象**：画布上没有流程起止标记，DAG 流程不完整。

**修复**：
- `src/services/flowSerializer.ts` — `flowToReactFlow()` 末尾自动追加 START（`__start__`）和 END（`__end__`）两个 `startEndNode` 类型节点，不可删除
- `src/canvas/nodes/StartEndNode.tsx` — 起点展示 ▶ 三角、终点展示 ■ 方块，白线圆圈包裹

---

## 4. 起点/终点不能拖动（第1次尝试）

**现象**：起点完全拖不动，终点可以拖但拖动终点时起点也跟着动。

**原因**：
- 终点 `draggable: false`（遗漏修改），但用户反而说终点能动起点不能——说明 `draggable` 属性不是根因
- 真正原因：`selectable: false` 在某些 ReactFlow 版本下会阻止节点接收鼠标事件
- 拖动终点时起点跟着动：`onNodesChange` 跳过了 START/END 的 store 更新，但没有调 `applyNodeChanges`，ReactFlow 内部状态未更新；而 store 更新（即使无效）触发了重渲染，`_computeBounds` 重新计算位置把起点弹回

**修复**：
- 起点/终点都设 `selectable: true`
- `onNodesChange` 中引入 `applyNodeChanges` + `rfInstance.setNodes()` 处理所有节点位置变更

---

## 5. 起点/终点仍然不能拖动（第2次尝试 — applyNodeChanges 与 nodes prop 冲突）

**现象**：改完后起点和终点都不能拖动了。

**原因**：ReactFlow 同时处于两种模式冲突：
- **受控模式**：传了 `nodes` prop（通过 `useMemo` 从 `flowToReactFlow` 计算）
- **非受控操作**：又在 `onNodesChange` 里调了 `rfInstance.setNodes()`
- 当 store 更新触发重渲染时，`nodes` prop 的新值覆盖了 `setNodes` 的修改

**修复**：放弃 `applyNodeChanges` 方案，改用本地 `useState` 管理起点/终点位置：
- `startPos` / `endPos` 状态独立于 store，拖拽时只更新本地 state
- 通过 `flowToReactFlow(flowData, startPos, endPos)` 将位置传入，不再动态计算
- `onNodesChange` 中对 `__start__` / `__end__` 只调 `setStartPos` / `setEndPos`，不碰 store

---

## 6. 拖动业务节点时起点和终点跟着动

**现象**：拖拽任意业务节点调整位置时，起点和终点也跟着跳。

**原因**：`_computeBounds()` 根据所有业务节点的包围盒动态计算起点/终点位置。当任一业务节点被拖动，包围盒改变，起点/终点位置随之重算。

**修复**：彻底去掉 `_computeBounds`：
- 起点/终点改用固定初始位置 `(70, -70)` 和 `(70, 200)`
- `flowToReactFlow()` 接收 `startPos`/`endPos` 参数，不再内部计算
- 新增节点或拖动业务节点都不会影响起点/终点位置
- 只有用户手动拖动起点/终点时，才通过本地 state 更新其位置

---

## 关键教训

1. **ReactFlow 的 nodes prop 是受控的**：不要同时传 `nodes` prop 又调 `setNodes()`，两者会冲突。要么用 prop 受控，要么用 `setNodes` 非受控，二选一。
2. **`selectable: false` 可能阻止拖拽**：在不同 ReactFlow 版本中，`selectable: false` 可能连带禁用节点交互，如需禁止选中但允许拖拽，用 CSS `pointer-events` 更可控。
3. **不要让布局算法依赖动态数据**：起点/终点的位置应该由用户控制或固定，不应该根据业务节点位置动态计算，否则任何节点移动都会引发连锁反应。
4. **Handle 视觉反馈很重要**：连接点是用户交互的核心入口，必须有足够的视觉存在感（大小、发光、悬停效果）。\n\n---\n\n## 7. 左侧目录缺乏层级关系，所有策略混在一起\n\n**现象**：目录面板中所有策略平铺展示，没有层级感。仓位管理（RISK）策略 "柔和在一起"，无法看出哪些 RISK 跟在买入后、哪些跟在卖出后。策略项卡片过大，占用太多空间。\n\n**原因**：\n- CatalogItem 同时展示名称和描述文字，每个条目占两行高度\n- 分组没有折叠/展开功能，所有分组都同时展开，长列表不易导航\n- 视觉层级只有一个分组标题+平铺条目，缺乏树状缩进或阶段顺序感\n\n**修复**（`CatalogPanel.tsx` + `CatalogItem.tsx` 重写）：\n1. 分组标题改为可点击按钮，点击折叠/展开，▶ 箭头旋转指示状态\n2. 策略项只显示名称（`text-[11px]` 单行），去掉描述文字\n3. hover 时通过 HTML `title` 属性显示完整信息：全名、描述、参数列表、所需数据列\n4. 分组按执行阶段排序：INDICATOR → BUY → SELL → RISK → SIZER\n5. 每个分组标题右侧显示策略数量计数\n\n### 与四阶段执行模型的对应\n\n| 阶段 | 目录分组 | 执行逻辑 |\n|------|---------|--------|\n| Phase 1 | 指标计算 | 并行计算，为后续提供数据列 |\n| Phase 2 | 买入触发 | OR/AND 组合产生买入信号 |\n| Phase 3 | 仓位限制 | 在买入时限制单票最大预算 |\n| Phase 4 | 仓位管理 | 顺序执行，任一清仓则停止后续 |\n\n买入时：BUY 信号触发 → SIZER 限制预算 → 执行买入\n持仓中：RISK 规则按顺序监控（碎股→利润→K线→均线破位→最终清仓）\n卖出时：SELL 信号触发 → 执行卖出
