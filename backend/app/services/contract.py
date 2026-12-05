"""合同登记领域服务：字段、状态和动作来自业务配置，材料状态流转在本模块扩展。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def apply_material_action(entry: dict[str, Any], action: str, remark: str | None = None) -> str:
    """对合同记录执行材料类动作，就地修改并返回可读回执。

    * ``材料更正``：已核定合同收到材料更正，登记版本与说明，核定/流程状态不变；
    * ``标记材料失效``：合同材料不可再用于回测与验收统计，登记失效原因。
    """
    code = entry.get("合同编号", entry.get("id"))
    records = entry.setdefault("材料记录", [])
    stamp = now_text()
    note = (remark or "").strip()

    if action == "材料更正":
        version = int(entry.get("材料版本", 1) or 1) + 1
        note = note or "收到已核定合同的材料更正，已登记更正内容"
        entry["材料状态"] = "材料有效"
        entry["材料版本"] = version
        entry["材料更正说明"] = note
        records.append({"time": stamp, "action": "材料更正", "note": note, "version": version})
        return f"合同 {code} 的材料更正已登记（材料版本 v{version}），原核定状态与在线评估保持不变"

    if action == "标记材料失效":
        if entry.get("材料状态") == "材料失效":
            return f"合同 {code} 已处于材料失效状态，无需重复标记"
        note = note or "回测对账期间收到材料失效通知，该合同材料不可核对"
        entry["材料状态"] = "材料失效"
        entry["material_invalid"] = True
        entry["材料失效原因"] = note
        entry["材料失效时间"] = stamp
        entry["abnormal"] = True
        records.append({"time": stamp, "action": "标记材料失效", "note": note})
        return f"合同 {code} 已标记为材料失效；回测对账与模型验收将排除该合同样例或要求重新生成可用样本清单"

    return f"动作「{action}」不属于合同材料流转范围"


class ContractService(BaseModuleService):
    MODULE = "contract"
    ENTITY = "合同"
    OPERATION_TERM = "合同确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["合同编号", "合同名称", "签约主体", "签订日期", "负责人", "附注", "材料状态"]
    REQUIRED_FIELDS = ["合同编号", "合同名称", "签约主体"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"合同确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    # 材料类动作不改变合同审批状态，由本服务在通用状态流转之前处理。
    MATERIAL_ACTIONS = {"材料更正", "标记材料失效"}

    def _run_action(
        self,
        entry_id: int,
        action: str,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action in self.MATERIAL_ACTIONS:
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            message = apply_material_action(entry, action, remark)
            return entry, message
        return super()._run_action(entry_id, action, remark)
