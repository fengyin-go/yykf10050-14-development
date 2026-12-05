"""批量审核入口别名路由。

需求口径中“候选分类器批量回测的入口”属于批量审核模块，因此把
``/api/backtest/*`` 的同一组处理函数等价挂载到 ``/api/batch/backtest/*``，
方便按批量审核的资源路径对接；业务逻辑仍只在 ``app.services.backtest``。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.routers.backtest import (
    accept_model,
    available_samples,
    catalog,
    create_diff_list,
    create_run,
    get_run,
    list_diff_lists,
    list_runs,
    reconcile_run,
    retry_run,
    trace_evaluation,
)

router = APIRouter(tags=["批量回测·批量审核入口别名"])

_ALIAS_ROUTES: list[tuple[str, object, list[str]]] = [
    ("/api/batch/backtest/catalog", catalog, ["GET"]),
    ("/api/batch/backtest", list_runs, ["GET"]),
    ("/api/batch/backtest", create_run, ["POST"]),
    ("/api/batch/backtest/runs", list_runs, ["GET"]),
    ("/api/batch/backtest/runs/{run_id}", get_run, ["GET"]),
    ("/api/batch/backtest/runs/{run_id}/retry", retry_run, ["POST"]),
    ("/api/batch/backtest/runs/{run_id}/reconciliation", reconcile_run, ["GET"]),
    ("/api/batch/backtest/runs/{run_id}/diff-lists", create_diff_list, ["POST"]),
    ("/api/batch/backtest/diff-lists", list_diff_lists, ["GET"]),
    ("/api/batch/backtest/available-samples", available_samples, ["GET"]),
    ("/api/batch/backtest/acceptance", accept_model, ["POST"]),
    ("/api/batch/backtest/evaluations/{evaluation_ref}", trace_evaluation, ["GET"]),
]

for _path, _handler, _methods in _ALIAS_ROUTES:
    router.add_api_route(_path, _handler, methods=_methods)
