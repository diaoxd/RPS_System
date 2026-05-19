# -*- coding: utf-8 -*-
"""
将前端 FlowJson 转换为 StrategyFlow → ComposedStrategy，可直接用于回测引擎。
"""

import os
import sys
import json
import importlib

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from bt_framework.examples.strategy_flow import StrategyFlow, FlowNode, NodeType


def resolve_strategy(strategy_ref: dict):
    """根据 module + class 引用，动态实例化子策略"""
    module_name = strategy_ref.get("module", "")
    class_name = strategy_ref.get("class", "")

    if not module_name or not class_name:
        raise ValueError(f"Invalid strategy ref: {strategy_ref}")

    mod = importlib.import_module(module_name)
    cls = getattr(mod, class_name)

    params = strategy_ref.get("params") or strategy_ref.get("defaultParams") or {}
    # Filter out params that don't match __init__ signature (like subFlowId)
    import inspect
    sig_params = set()
    try:
        for p in inspect.signature(cls.__init__).parameters:
            sig_params.add(p)
    except (ValueError, TypeError):
        pass
    filtered = {k: v for k, v in params.items() if k in sig_params and k != 'self'}

    try:
        instance = cls(**filtered)
    except TypeError as e:
        print(f"[WARN] Cannot instantiate {class_name} with {filtered}: {e}")
        instance = cls()
    return instance


def flow_json_to_strategy_flow(doc: dict) -> StrategyFlow:
    """将 FlowDocument JSON 转换为 StrategyFlow"""
    flow_data = doc.get("flow", {})
    sub_flows = doc.get("subFlows", {})

    flow_name = flow_data.get("name", doc.get("metadata", {}).get("name", "未命名策略"))
    strategy_flow = StrategyFlow(flow_name)

    # Process nodes
    for node_def in flow_data.get("nodes", []):
        node_id = node_def["id"]
        node_name = node_def.get("name", node_id)
        node_type_str = node_def.get("type", "INDICATOR")

        # SUBFLOW nodes are handled specially — they reference a sub-flow
        if node_type_str == "SUBFLOW":
            sub_flow_id = node_def.get("params", {}).get("subFlowId")
            if sub_flow_id and sub_flow_id in sub_flows:
                sub_doc = {"flow": sub_flows[sub_flow_id], "subFlows": sub_flows}
                try:
                    child_flow = flow_json_to_strategy_flow(sub_doc)
                    child_strategy = child_flow.to_strategy()
                    node = FlowNode(
                        node_id, node_name, NodeType.INDICATOR,
                        strategy=child_strategy,
                        depends=[],
                        description=node_def.get("description", ""),
                    )
                    strategy_flow.add(node)
                except Exception as e:
                    print(f"[WARN] Failed to build sub-flow {sub_flow_id}: {e}")
            continue

        # START / END nodes are decorative, skip
        if node_type_str in ("START", "END"):
            continue

        # Map string type to NodeType enum
        nt = NodeType(node_type_str.lower())

        # Resolve strategy instance
        strategy_ref = node_def.get("strategyRef", {})
        params_override = node_def.get("params", {})

        # Merge params into strategy ref for resolution
        merged_ref = dict(strategy_ref)
        merged_ref["params"] = params_override

        strategy_instance = None
        try:
            strategy_instance = resolve_strategy(merged_ref)
        except Exception as e:
            print(f"[WARN] Cannot resolve strategy for node {node_id}: {e}")

        # Determine dependencies from edges
        depends = []
        for edge in flow_data.get("edges", []):
            if edge.get("target") == node_id:
                depends.append(edge.get("source"))

        node = FlowNode(
            node_id, node_name, nt,
            strategy=strategy_instance,
            depends=depends,
            description=node_def.get("description", ""),
        )
        strategy_flow.add(node)

    return strategy_flow


def validate_flow_json(doc: dict) -> list:
    """验证 FlowDocument JSON，返回错误列表"""
    errors = []
    try:
        flow = flow_json_to_strategy_flow(doc)
        errors = flow.validate()
    except Exception as e:
        errors.append(str(e))
    return errors


def flow_json_to_mermaid(doc: dict) -> str:
    """将 FlowDocument JSON 转为 Mermaid 字符串"""
    flow = flow_json_to_strategy_flow(doc)
    mermaid_str, _ = flow.to_mermaid()
    return mermaid_str


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python flow_to_strategy.py <flow.json> [--mermaid] [--validate]")
        sys.exit(1)

    with open(sys.argv[1], 'r', encoding='utf-8') as f:
        doc = json.load(f)

    if '--validate' in sys.argv:
        errors = validate_flow_json(doc)
        if errors:
            print("Validation errors:")
            for e in errors:
                print(f"  - {e}")
        else:
            print("Validation OK")
    elif '--mermaid' in sys.argv:
        print(flow_json_to_mermaid(doc))
    else:
        flow = flow_json_to_strategy_flow(doc)
        flow.print_plan()
        strategy = flow.to_strategy()
        print(f"\nStrategy: {strategy.name}")
        print(f"  Buy subs: {[s.name for s in strategy._buy_subs]}")
        print(f"  Risk rules: {[r.name for r in strategy.risk_rules]}")
