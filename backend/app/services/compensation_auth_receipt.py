"""补偿经办授权回执模块：按凭据授权范围签出，快照原代办人与办理范围。"""
from __future__ import annotations

from typing import Any

from app.proxy_flow import proxy_flow
from app.services.workflow_adapter import WorkflowModuleService


class CompensationAuthReceiptService(WorkflowModuleService):
    MODULE = "compensation_auth_receipt"
    ENTITY = "补偿经办授权回执"
    WF_COLLECTION = "receipt"
    LIST_FIELDS = ["回执编号", "凭据编号", "场户编号", "场户名称", "代办人", "原代办人",
                   "经办事项", "事项编号", "办理范围", "签出人", "签出时间", "状态"]
    REQUIRED_FIELDS = ["凭据编号"]
    STATUS_ORDER = ["已签出", "已使用", "已注销"]
    ACTION_RULES = {"使用回执": "已使用", "注销回执": "已注销"}

    USE_ACTIONS = {"使用回执", "关联受理", "使用", "use", "use_receipt"}
    CANCEL_ACTIONS = {"注销回执", "注销", "作废回执", "cancel", "cancel_receipt"}

    def create_flow(self, values: dict[str, Any]) -> dict[str, Any]:
        return proxy_flow.sign_receipt(values)

    def handle_action(self, action: str, entry_id: int, values: dict[str, Any],
                      remark: str | None) -> dict[str, Any] | None:
        if action in self.USE_ACTIONS:
            if remark and not values.get("remark"):
                values = {**values, "remark": remark}
            return proxy_flow.use_receipt(entry_id, values)
        if action in self.CANCEL_ACTIONS:
            if remark and not values.get("revoke_reason"):
                values = {**values, "revoke_reason": remark}
            return proxy_flow.cancel_receipt(entry_id, values)
        return None
