"""养殖场登记领域服务：场户档案 + 场户代办凭据签发/收回 + 负责人交接。

代办凭据的领域规则集中在 ``app.proxy_flow``，本服务只负责把场户档案
上下文（场户编号/名称/区域/负责人）带入签发与收回动作，并在场户档案上
留痕最新凭据编号与代办手续记录。
"""
from __future__ import annotations

from typing import Any

from app.proxy_flow import proxy_flow, today_text
from app.services.base import BaseModuleService
from app.store import store


class FarmRegisterService(BaseModuleService):
    MODULE = "farm_register"
    ENTITY = "场户档案"
    OPERATION_TERM = "确认登记"
    ACTION_HOLD = None
    LIST_FIELDS = ["场户编号", "场户名称", "所在区域", "养殖畜种", "存栏数量", "负责人", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["场户编号", "场户名称", "所在区域"]
    STATUS_ORDER = ["待登记", "已登记", "正常运营", "暂停运营", "已注销"]
    ACTION_RULES = {"确认登记": "已登记", "标记运营": "正常运营", "暂停运营": "暂停运营", "注销场户": "已注销"}
    NEGATIVE_ACTIONS = []

    CREDENTIAL_ACTIONS = {
        "签发代办凭据", "签发场户代办凭据", "签发凭据", "签发代办凭证",
        "代办凭据签发", "issue_proxy_credential", "issue_credential",
    }
    REVOKE_ACTIONS = {
        "撤回代办凭据", "收回代办凭据", "撤回场户代办凭据", "撤回凭据",
        "收回凭据", "revoke_credential", "revoke_proxy_credential",
    }
    HANDOVER_ACTIONS = {
        "负责人交接", "交接负责人", "变更负责人", "负责人变更", "办理交接", "handover",
    }

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action in self.CREDENTIAL_ACTIONS:
            merged = {
                "场户编号": entry.get("场户编号"),
                "场户名称": entry.get("场户名称"),
                "所在区域": entry.get("所在区域"),
                "负责人": entry.get("负责人"),
                **values,
            }
            result = proxy_flow.issue_credential(
                merged, operator=str(values.get("签发人") or "县级经办员")
            )
            if not result.get("ok"):
                return None, result["message"]
            cred = result["entry"]
            entry["凭据编号"] = cred["凭据编号"]
            entry["代办凭据编号"] = cred["凭据编号"]
            entry["代办人"] = cred["代办人"]
            entry.setdefault("代办凭据编号列表", []).append(cred["凭据编号"])
            entry.setdefault("代办手续记录", []).append({
                "时间": cred.get("签发时间"),
                "动作": "签发代办凭据",
                "凭据编号": cred["凭据编号"],
                "代办人": cred["代办人"],
                "经办事项": cred.get("经办事项"),
                "签发人": cred.get("签发人"),
            })
            return entry, result["message"]

        if action in self.REVOKE_ACTIONS:
            ref = (
                values.get("凭据编号")
                or values.get("credential_no")
                or entry.get("凭据编号")
                or (entry.get("代办凭据编号列表") or [None])[-1]
            )
            if not ref:
                return None, "收回凭据需在动作参数中提供凭据编号（values.凭据编号）"
            result = proxy_flow.revoke_credential(ref, values)
            if not result.get("ok"):
                return None, result["message"]
            cred = result["entry"]
            entry.setdefault("代办手续记录", []).append({
                "时间": cred.get("撤回时间"),
                "动作": "撤回代办凭据",
                "凭据编号": cred.get("凭据编号"),
                "代办人": cred.get("代办人"),
                "撤回原因": cred.get("撤回原因"),
            })
            return entry, result["message"]

        if action in self.HANDOVER_ACTIONS:
            new_owner = str(
                values.get("新负责人") or values.get("新任负责人")
                or values.get("负责人") or values.get("new_owner") or ""
            ).strip()
            if not new_owner:
                return None, "负责人交接需提供新负责人姓名（values.新负责人）"
            old_owner = str(entry.get("负责人", "") or "").strip()
            entry.setdefault("负责人变更记录", []).append({
                "原负责人": old_owner,
                "新负责人": new_owner,
                "交接日期": today_text(),
                "交接人": str(values.get("交接人") or values.get("operator") or "县级人员"),
                "说明": remark or str(values.get("交接说明") or values.get("备注说明") or "")
                or "场户负责人交接；在途代办申请、已受理回执与原代办人留痕继续有效",
            })
            entry["负责人"] = new_owner
            return entry, (
                f"场户 {entry.get('场户编号')}（{entry.get('场户名称')}）负责人已由 {old_owner or '—'} "
                f"交接为 {new_owner}；在途申请可继续或送回受理席，既有回执仍记录原代办人"
            )

        return super()._run_action(entry_id, action, values, remark)
