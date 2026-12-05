"""风险模型领域服务：字段、状态和动作来自业务配置，模型验收动作对接回测差异清单。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class RiskModelService(BaseModuleService):
    MODULE = "risk_model"
    ENTITY = "风险模型"
    OPERATION_TERM = "模型确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["模型版本", "训练样本", "准确率值", "部署日期", "负责人", "附注"]
    REQUIRED_FIELDS = ["模型版本", "训练样本", "准确率值"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"模型确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        # 「模型验收」必须选用回测差异清单，验收逻辑由回测领域服务统一处理，
        # 且它自行管理跨集合事务，不能套用基类的单模块 edit 包裹。
        if action == "模型验收":
            from app.services.backtest import backtest_service

            return backtest_service.accept_via_action(entry_id, remark)
        return super().run_action(entry_id, action, remark)
