"""补偿受理记录模块：同一补偿事项唯一有效受理，支持切换授权关联与受理续办。"""
from __future__ import annotations

from typing import Any

from app.proxy_flow import add_event, proxy_flow
from app.services.workflow_adapter import WorkflowModuleService


class CompensationAcceptanceService(WorkflowModuleService):
    MODULE = "compensation_acceptance"
    ENTITY = "补偿受理记录"
    WF_COLLECTION = "acceptance"
    LIST_FIELDS = ["受理编号", "事项编号", "补偿事项", "场户编号", "场户名称", "原代办人",
                   "当前代办人", "凭据编号", "回执编号", "办理范围", "受理席", "受理人",
                   "受理时间", "状态"]
    REQUIRED_FIELDS = ["受理编号"]
    STATUS_ORDER = ["待受理", "已受理", "办理中", "已归档", "已撤销"]
    ACTION_RULES = {
        "受理续办": "办理中",
        "切换授权记录": "已受理",
        "归档备案": "已归档",
    }

    CONTINUE_ACTIONS = {"受理续办", "继续办理", "继续", "continue", "continue_acceptance"}
    SWITCH_ACTIONS = {"切换授权记录", "切换受理记录", "切换授权", "switch", "switch_authorization"}
    ARCHIVE_ACTIONS = {"归档备案", "归档", "办结归档", "archive"}

    def create_flow(self, values: dict[str, Any]) -> dict[str, Any]:
        return proxy_flow._fail(
            "补偿受理记录须凭补偿经办授权回执经「受理/切换授权记录」动作生成，不能直接登记",
            "ACCEPTANCE_VIA_RECEIPT",
        )

    def handle_action(self, action: str, entry_id: int, values: dict[str, Any],
                      remark: str | None) -> dict[str, Any] | None:
        if action in self.CONTINUE_ACTIONS:
            return proxy_flow.continue_acceptance(entry_id, values)
        if action in self.SWITCH_ACTIONS:
            # 行上动作时以该受理记录为锚点。
            merged = {**values, "acceptance_id": entry_id}
            return proxy_flow.switch_authorization(merged)
        if action in self.ARCHIVE_ACTIONS:
            acc = proxy_flow.resolve_acceptance(entry_id)
            if acc is None:
                return proxy_flow._fail(f"受理记录 {entry_id} 不存在", "ACCEPTANCE_NOT_FOUND")
            acc["状态"] = "已归档"
            acc["status"] = "已归档"
            add_event(acc, "归档备案", str(values.get("operator") or acc.get("受理人") or "补偿经办"),
                      remark or "补偿受理记录归档")
            proxy_flow.wf.update(self.WF_COLLECTION, acc)
            return proxy_flow._ok(f"受理记录 {acc.get('受理编号')} 已归档", acc, acceptance=acc)
        return None
