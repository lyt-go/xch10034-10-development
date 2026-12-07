"""场户代办凭据模块：县级人员从场户登记签发/撤回凭据。"""
from __future__ import annotations

from typing import Any

from app.proxy_flow import proxy_flow
from app.services.workflow_adapter import WorkflowModuleService


class ProxyCredentialService(WorkflowModuleService):
    MODULE = "proxy_credential"
    ENTITY = "场户代办凭据"
    WF_COLLECTION = "credential"
    LIST_FIELDS = ["凭据编号", "场户编号", "场户名称", "代办人", "经办事项", "事项编号",
                   "签发人", "签发日期", "状态"]
    REQUIRED_FIELDS = ["场户编号", "代办人", "经办事项"]
    STATUS_ORDER = ["有效", "已撤回", "已收回", "已换发", "已失效"]
    ACTION_RULES = {
        "撤回凭据": "已撤回",
        "收回凭据": "已撤回",
        "换发凭据": "已换发",
    }

    REVOKE_ACTIONS = {
        "撤回凭据", "撤回", "撤回场户代办凭据", "收回凭据", "收回",
        "吊销凭据", "revoke", "revoke_credential",
    }
    REPLACE_ACTIONS = {
        "换发凭据", "换发", "负责人交接换发", "replace", "replace_credential",
    }

    def create_flow(self, values: dict[str, Any]) -> dict[str, Any]:
        return proxy_flow.issue_credential(values)

    def handle_action(self, action: str, entry_id: int, values: dict[str, Any],
                      remark: str | None) -> dict[str, Any] | None:
        if action in self.REVOKE_ACTIONS:
            return proxy_flow.revoke_credential(entry_id, values)
        if action in self.REPLACE_ACTIONS:
            old = proxy_flow.resolve_credential(entry_id)
            if old is None:
                return proxy_flow._fail(f"代办凭据 {entry_id} 不存在", "CREDENTIAL_NOT_FOUND")
            new_agent = str(values.get("代办人") or values.get("新代办人")
                           or values.get("agent") or "").strip()
            if not new_agent:
                return proxy_flow._fail("换发凭据需提供新代办人姓名（values.代办人）", "MISSING_FIELDS",
                                        missing=["代办人"])
            merged = {
                "场户编号": old.get("场户编号"),
                "场户名称": old.get("场户名称"),
                "所在区域": old.get("所在区域"),
                "负责人": values.get("新负责人") or old.get("负责人"),
                "代办人": new_agent,
                "代办人证件号": values.get("代办人证件号") or old.get("代办人证件号"),
                "经办事项": values.get("经办事项") or old.get("经办事项"),
                "事项编号": values.get("事项编号") or old.get("事项编号"),
                "补偿事项": values.get("补偿事项") or old.get("补偿事项"),
                "授权范围": values.get("授权范围") or old.get("授权范围"),
                "签发人": values.get("签发人") or "县级经办员",
                "replace_of": old.get("凭据编号"),
            }
            if remark:
                merged["备注"] = remark
            return proxy_flow.issue_credential(merged)
        return None
