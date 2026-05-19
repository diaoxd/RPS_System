# -*- coding: utf-8 -*-
"""
反射 bt_framework.examples.sub_strategies 目录，生成策略目录 JSON 供前端使用。
"""

import os
import sys
import json
import inspect
import importlib
import pkgutil

# Ensure parent project is importable
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Package to scan, with node type mapping
PKG_SPECS = [
    ("bt_framework.examples.sub_strategies.indicators", "INDICATOR"),
    ("bt_framework.examples.sub_strategies.buy", "BUY"),
    ("bt_framework.examples.sub_strategies.sell", "SELL"),
    ("bt_framework.examples.sub_strategies.risk", "RISK"),  # also contains SIZER classes
]

CATEGORY_LABELS = {
    "INDICATOR": ("指标计算 (Indicator)", "📊"),
    "BUY": ("买入触发 (Buy)", "📈"),
    "SELL": ("卖出信号 (Sell)", "📉"),
    "RISK": ("仓位管理 (Risk)", "🛡️"),
    "SIZER": ("仓位限制 (Sizer)", "💰"),
}

# Only expose these classes (whitelist)
EXCLUDE_CLASSES = {"SubStrategy", "RiskRule", "PositionSizer", "MALines", "MA5", "MA10", "MA20", "MA60",
                    "LongUpperShadow", "BearishEngulfing", "YangBao"}

INCLUDE_ONLY = {
    "indicators": ["MA5_10_20_60", "AllKlinePatterns", "ProtAdjLine"],
    "buy": ["SilentBoxBreakout", "BoxBreakout", "CrossMA5", "PullbackMA5", "MATrendScore",
            "LimitUpGene", "MA60Uptrend", "MABullishAlignment", "MABullishRelaxed", "MACDGoldenCross"],
    "sell": ["ProtAdjCross", "CloseBelowMA5"],
    "risk": ["OddLotClear", "ThreeLevelProfitTake", "KlineRiskReduce", "MA60DowntrendMA5Clear",
             "MA20ImmediateClear", "MA5BreachWithRecovery", "MA20BreachWithRecovery", "MA20FinalClear",
             "MA60DeviationSizer"],
}


def _infer_param_type(default_value):
    if isinstance(default_value, bool):
        return "bool"
    if isinstance(default_value, int):
        return "int"
    if isinstance(default_value, float):
        return "float"
    if isinstance(default_value, str):
        return "string"
    if isinstance(default_value, (list, tuple)):
        return "string"  # serialized
    return "string"


def _inspect_strategy_class(cls, module_name: str) -> dict:
    """从一个策略类提取元数据"""
    name = cls.__name__

    # Try to create an instance once (for name, required_columns, etc.)
    instance = None
    try:
        instance = cls()
    except Exception:
        pass

    full_name = name
    if instance:
        full_name = getattr(instance, 'name', name)

    # Default params from __init__ signature
    default_params = {}
    param_defs = []
    try:
        sig = inspect.signature(cls.__init__)
        for pname, param in sig.parameters.items():
            if pname == 'self':
                continue
            if param.default is not inspect.Parameter.empty:
                default_params[pname] = param.default
                param_defs.append({
                    "key": pname,
                    "label": pname,
                    "type": _infer_param_type(param.default),
                    "default": param.default,
                    "description": "",
                })
    except (ValueError, TypeError):
        pass

    # Required columns
    required_columns = []
    if instance:
        try:
            rc = getattr(instance, 'required_columns', [])
            if callable(rc):
                rc = rc()
            required_columns = list(rc) if rc else []
        except Exception:
            pass

    if not required_columns:
        rc = getattr(cls, 'required_columns', None)
        if rc is not None and not isinstance(rc, property) and not callable(rc):
            try:
                required_columns = list(rc)
            except Exception:
                pass

    return {
        "id": name.lower().replace('_', '-'),
        "name": name,
        "fullName": full_name,
        "description": (cls.__doc__ or "").strip().split('\n')[0] if cls.__doc__ else "",
        "strategyRef": {
            "module": module_name,
            "class": name,
            "defaultParams": default_params,
        },
        "params": param_defs,
        "requiredColumns": required_columns,
        "outputColumns": [],
    }


def _discover_classes_in_package(package_name: str) -> list:
    """Walk all sub-modules in a package and return classes defined in them."""
    results = []
    try:
        pkg = importlib.import_module(package_name)
    except ImportError as e:
        print(f"[WARN] Cannot import {package_name}: {e}")
        return results

    pkg_path = os.path.dirname(pkg.__file__) if hasattr(pkg, '__file__') and pkg.__file__ else None
    if not pkg_path:
        return results

    for _, module_name, _ in pkgutil.iter_modules([pkg_path]):
        full_module_name = f"{package_name}.{module_name}"
        try:
            sub_mod = importlib.import_module(full_module_name)
        except ImportError as e:
            print(f"[WARN] Cannot import {full_module_name}: {e}")
            continue

        for cls_name, cls_obj in inspect.getmembers(sub_mod, inspect.isclass):
            if cls_name in EXCLUDE_CLASSES:
                continue
            if cls_obj.__module__ != full_module_name:
                continue
            results.append((cls_name, cls_obj, full_module_name))

    return results


def _classify_node_type(cls_name: str, module_name: str, pkg_type: str) -> str:
    """Determine the node type for a class based on name and module."""
    # SIZER classes are in the risk package
    if 'sizer' in cls_name.lower() or 'Sizer' in cls_name:
        return "SIZER"
    if pkg_type == "INDICATOR":
        return "INDICATOR"
    if pkg_type == "BUY":
        return "BUY"
    if pkg_type == "SELL":
        return "SELL"
    if pkg_type == "RISK":
        return "RISK"
    return pkg_type


def generate_catalog() -> dict:
    """生成完整的策略目录 JSON"""
    categories = []

    for pkg_name, default_type in PKG_SPECS:
        classes = _discover_classes_in_package(pkg_name)
        pkg_dir = pkg_name.split('.')[-1]
        allowed = INCLUDE_ONLY.get(pkg_dir, [])

        if not classes:
            continue

        # Group by actual node type
        typed_items: dict[str, list] = {}

        for cls_name, cls_obj, mod_name in classes:
            if allowed and cls_name not in allowed:
                continue
            node_type = _classify_node_type(cls_name, mod_name, default_type)
            try:
                item = _inspect_strategy_class(cls_obj, mod_name)
                item["nodeType"] = node_type
                typed_items.setdefault(node_type, []).append(item)
            except Exception as e:
                print(f"[WARN] Cannot inspect {cls_name}: {e}")

        for node_type, items in typed_items.items():
            label, icon = CATEGORY_LABELS.get(node_type, (node_type, ""))
            categories.append({
                "type": node_type,
                "label": label,
                "icon": icon,
                "items": sorted(items, key=lambda x: x["name"]),
            })

    return {"categories": categories, "savedPackages": []}


if __name__ == "__main__":
    catalog = generate_catalog()
    print(json.dumps(catalog, ensure_ascii=False, indent=2))
