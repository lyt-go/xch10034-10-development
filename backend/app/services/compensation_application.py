"""补偿代办申请模块：资料提交、送审（可暂扣）、受理、回查继续与送回受理席。"""
from __future__ import annotations

from typing import Any

from app.proxy_flow import add_event, now_text, proxy_flow
from app.services.workflow_adapter import WorkflowModuleService


class CompensationApplicationService(WorkflowModuleService):
    MODULE = "compensation_application"
    ENTITY = "补偿代办申请"
    WF_COLLECTION = "application"
    LIST_FIELDS = ["申请编号", "事项编号", "补偿事项", "经办事项", "场户编号", "场户名称",
                   "代办人", "凭据编号", "回执编号", "受理席", "送审响应状态", "状态"]
    REQUIRED_FIELDS = ["场户编号", "代办人", "补偿事项"]
    STATUS_ORDER = ["已提交", "送审中", "送回受理席", "已并案", "已受理", "办理中",
                    "重复不予受理", "已撤回"]
    ACTION_RULES = {
        "送审": "送审中",
        "受理": "已受理",
        "继续办理": "办理中",
        "送回受理席": "已送回受理席",
        "撤回申请": "已撤回",
    }

    REVIEW_ACTIONS = {"送审", "提交送审", "送审提交", "点击送审", "send_review", "submit_review"}
    ACCEPT_ACTIONS = {"受理", "受理续办", "据回执受理", "accept", "accept_application"}
    CONTINUE_ACTIONS = {"继续办理", "继续", "回查继续", "continue", "continue_application"}
    ROUTE_ACTIONS = {"送回受理席", "回送受理席", "送回正确受理席", "route", "route_to_desk"}
    WITHDRAW_ACTIONS = {"撤回申请", "撤回", "撤销申请", "withdraw"}

    def create_flow(self, values: dict[str, Any]) -> dict[str, Any]:
        return proxy_flow.submit_application(values)

    def handle_action(self, action: str, entry_id: int, values: dict[str, Any],
                      remark: str | None) -> dict[str, Any] | None:
        if action in self.REVIEW_ACTIONS:
            if remark:
                values = {**values, "remark": remark}
            return proxy_flow.submit_review(entry_id, values)
        if action in self.ACCEPT_ACTIONS:
            return proxy_flow.accept_application(entry_id, values)
        if action in self.CONTINUE_ACTIONS:
            return proxy_flow.continue_application(entry_id, values)
        if action in self.ROUTE_ACTIONS:
            return proxy_flow.route_application(entry_id, values)
        if action in self.WITHDRAW_ACTIONS:
            app = proxy_flow.resolve_application(entry_id)
            if app is None:
                return proxy_flow._fail(f"代办申请 {entry_id} 不存在", "APPLICATION_NOT_FOUND")
            if app.get("状态") in ("已受理", "办理中", "已归档"):
                return proxy_flow._fail("申请已形成有效受理，不能撤回；请走受理撤销流程",
                                        "APPLICATION_ACCEPTED")
            app["状态"] = "已撤回"
            app["status"] = "已撤回"
            add_event(app, "撤回申请", app.get("代办人", ""), remark or "代办人撤回申请")
            proxy_flow.wf.update(self.WF_COLLECTION, app)
            return proxy_flow._ok(f"申请 {app.get('申请编号')} 已撤回", app, application=app)
        return None
