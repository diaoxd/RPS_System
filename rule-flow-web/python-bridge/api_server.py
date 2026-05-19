# -*- coding: utf-8 -*-
"""
FastAPI 桥接服务 — 为前端规则流编辑器提供验证、Mermaid 导出、策略目录等 API。
启动: python api_server.py
"""

import os
import sys
import json

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from strategy_catalog import generate_catalog
from flow_to_strategy import validate_flow_json, flow_json_to_mermaid, flow_json_to_strategy_flow

app = FastAPI(title="Rule Flow Bridge", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class FlowDocumentPayload(BaseModel):
    version: str = "1.0"
    metadata: dict = {}
    flow: dict = {}
    subFlows: dict = {}


# ── API ──

@app.get("/api/catalog")
def get_catalog():
    """返回策略目录 JSON"""
    return generate_catalog()


@app.post("/api/flow/validate")
def validate_flow(payload: FlowDocumentPayload):
    """验证规则流"""
    doc = payload.model_dump()
    errors = validate_flow_json(doc)
    return {"valid": len(errors) == 0, "errors": errors}


@app.post("/api/flow/mermaid")
def generate_mermaid(payload: FlowDocumentPayload):
    """生成 Mermaid 流程图"""
    doc = payload.model_dump()
    try:
        mermaid = flow_json_to_mermaid(doc)
        return {"mermaid": mermaid}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/flow/plan")
def get_execution_plan(payload: FlowDocumentPayload):
    """获取执行计划"""
    doc = payload.model_dump()
    try:
        flow = flow_json_to_strategy_flow(doc)
        plan = flow.execution_plan()
        stages = []
        for si, stage in enumerate(plan):
            stages.append({
                "stage": si + 1,
                "parallel": len(stage) > 1,
                "nodes": [
                    {"id": n.id, "name": n.name, "type": n.node_type.value,
                     "depends": n.depends, "description": n.description}
                    for n in stage
                ],
            })
        return {"name": flow.name, "stages": stages}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    print(f"Starting Rule Flow Bridge on http://localhost:8520")
    uvicorn.run(app, host="127.0.0.1", port=8520)
