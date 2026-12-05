"""候选分类器批量回测接口：整组回测、单项续做、对账差异清单、模型验收与评估回查。

所有业务判断在 ``app.services.backtest`` 中完成，路由层只做参数分派；
业务校验失败统一返回 ``{ok: false, message}``，与通用资源动作接口一致。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.backtest import BacktestError, backtest_service

router = APIRouter(prefix="/api/backtest", tags=["批量回测"])


class RunRequest(BaseModel):
    # 元素可以是数据库 id（1..8 / 1..2）或业务编号（BTS-01 / CAND-A）。
    sample_ids: list[Any] = Field(default_factory=list)
    model_ids: list[Any] = Field(default_factory=list)
    sample_codes: list[str] = Field(default_factory=list)
    model_codes: list[str] = Field(default_factory=list)
    group_name: str | None = None

    def sample_refs(self) -> list[Any] | None:
        refs = list(self.sample_ids) + list(self.sample_codes)
        return refs or None

    def model_refs(self) -> list[Any] | None:
        refs = list(self.model_ids) + list(self.model_codes)
        return refs or None


class RetryRequest(BaseModel):
    item_ids: list[Any] = Field(default_factory=list)
    sample_ids: list[Any] = Field(default_factory=list)
    model_ids: list[Any] = Field(default_factory=list)


class DiffListRequest(BaseModel):
    model_id: Any | None = None


class AcceptanceRequest(BaseModel):
    model_id: Any | None = None
    diff_list_id: Any
    actor: str | None = None


class MaterialRequest(BaseModel):
    contract_id: Any
    state: str = "材料失效"
    reason: str | None = None


def _fail(exc: BacktestError) -> dict[str, Any]:
    return {"ok": False, "message": str(exc)}


@router.get("/catalog")
def catalog() -> dict[str, Any]:
    return backtest_service.catalog()


@router.get("/samples")
def list_samples() -> dict[str, Any]:
    return {"ok": True, "items": backtest_service.samples()}


@router.get("/models")
def list_models() -> dict[str, Any]:
    return {"ok": True, "items": backtest_service.models()}


@router.post("/runs")
def create_run(payload: RunRequest) -> dict[str, Any]:
    try:
        run = backtest_service.create_run(
            sample_refs=payload.sample_refs(),
            model_refs=payload.model_refs(),
            group_name=payload.group_name,
        )
    except BacktestError as exc:
        return _fail(exc)
    overall = run["summary"]["overall"]
    return {
        "ok": True,
        "message": (
            f"回测 {run['回测编号']} 已完成：{overall['total']} 个回测项，"
            f"升级 {overall['upgraded']}、降级 {overall['downgraded']}、"
            f"一致 {overall['consistent']}、失败 {overall['failed']}、排除 {overall['excluded']}"
        ),
        "run": run,
        "summary": run["summary"],
    }


@router.get("/runs")
def list_runs() -> dict[str, Any]:
    return {"ok": True, "items": backtest_service.list_runs()}


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    run = backtest_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"回测批次 {run_id} 不存在")
    return {"ok": True, "run": run, "summary": run.get("summary", {})}


@router.post("/runs/{run_id}/retry")
def retry_run(run_id: str, payload: RetryRequest) -> dict[str, Any]:
    try:
        run = backtest_service.retry_items(
            run_id,
            item_ids=payload.item_ids or None,
            sample_refs=payload.sample_ids or None,
            model_refs=payload.model_ids or None,
        )
    except BacktestError as exc:
        return _fail(exc)
    failed = [it for it in run["items"] if it.get("status") == "失败"]
    message = f"已单独续做选中回测项；当前仍失败 {len(failed)} 项，失败项退出原因保持可查。"
    return {"ok": True, "message": message, "run": run, "summary": run["summary"]}


@router.get("/runs/{run_id}/reconciliation")
def reconcile_run(run_id: str, model_id: str | None = None) -> dict[str, Any]:
    try:
        recon = backtest_service.reconcile(run_id, model_id)
    except BacktestError as exc:
        return _fail(exc)
    return {"ok": True, **recon}


@router.post("/runs/{run_id}/diff-lists")
def create_diff_list(run_id: str, payload: DiffListRequest) -> dict[str, Any]:
    try:
        diff_list = backtest_service.create_diff_list(run_id, payload.model_id)
    except BacktestError as exc:
        return _fail(exc)
    return {
        "ok": True,
        "message": f"差异清单 {diff_list['清单编号']} 已生成，可在模型验收中选用。",
        "diff_list": diff_list,
    }


@router.get("/diff-lists")
def list_diff_lists() -> dict[str, Any]:
    return {"ok": True, "items": backtest_service.list_diff_lists()}


@router.get("/diff-lists/{list_id}")
def get_diff_list(list_id: str) -> dict[str, Any]:
    diff_list = backtest_service.get_diff_list(list_id)
    if diff_list is None:
        raise HTTPException(status_code=404, detail=f"差异清单 {list_id} 不存在")
    return {"ok": True, "diff_list": diff_list}


@router.get("/available-samples")
def available_samples() -> dict[str, Any]:
    return {"ok": True, "sample_list": backtest_service.available_sample_list()}


@router.post("/material")
def set_material(payload: MaterialRequest) -> dict[str, Any]:
    try:
        entry = backtest_service.set_contract_material(
            payload.contract_id, payload.state, payload.reason
        )
    except BacktestError as exc:
        return _fail(exc)
    message = entry.pop("_material_message", "材料状态已更新")
    return {"ok": True, "message": message, "entry": entry}


@router.post("/acceptance")
def accept_model(payload: AcceptanceRequest) -> dict[str, Any]:
    try:
        acceptance = backtest_service.accept_model(
            model_ref=payload.model_id,
            diff_list_ref=payload.diff_list_id,
            actor=payload.actor or "风险模型验收",
        )
    except BacktestError as exc:
        return _fail(exc)
    return {
        "ok": True,
        "message": f"模型验收 {acceptance['验收编号']} 已完成并选用差异清单 {acceptance['diff_list_no']}",
        "acceptance": acceptance,
    }


@router.get("/acceptances")
def list_acceptances() -> dict[str, Any]:
    return {"ok": True, "items": backtest_service.list_acceptances()}


@router.get("/runs/{run_id}/trace")
def trace_run(run_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, **backtest_service.trace_run(run_id)}
    except BacktestError as exc:
        return _fail(exc)


@router.get("/evaluations/{evaluation_ref}")
def trace_evaluation(evaluation_ref: str) -> dict[str, Any]:
    try:
        return {"ok": True, **backtest_service.trace_evaluation(evaluation_ref)}
    except BacktestError as exc:
        return _fail(exc)
