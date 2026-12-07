"""扑杀补偿领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

专项扩展：补偿档案登记时若携带「补偿经办授权回执编号」，则据回执完成
代办手续核验、唯一受理切换与受理续办，并把原代办人/办理范围/受理编号
等链路字段随补偿档案持久化。
"""
from __future__ import annotations

from typing import Any

from app.proxy_flow import add_event, proxy_flow
from app.services.base import BaseModuleService
from app.store import store


class CompensationFundService(BaseModuleService):
    MODULE = "compensation_fund"
    ENTITY = "补偿档案"
    OPERATION_TERM = "损失核算"
    ACTION_HOLD = None
    LIST_FIELDS = ["关联疫情", "补偿对象", "扑杀数量", "补偿标准", "补偿金额", "经办人", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["关联疫情", "补偿对象", "扑杀数量"]
    STATUS_ORDER = ["待核算", "已核算", "已公示", "已发放", "有异议"]
    ACTION_RULES = {"损失核算": "已核算", "公示确认": "已公示", "发放补偿": "已发放", "处理异议": "有异议"}
    NEGATIVE_ACTIONS = []

    RECEIPT_KEYS = (
        "授权回执编号", "补偿经办授权回执编号", "经办授权回执编号", "回执编号",
        "receipt_no", "receipt_id",
    )
    VERIFY_ACTIONS = {"核验代办授权", "核验授权回执", "核验代办手续", "核验回执", "verify_proxy"}
    CONTINUE_ACTIONS = {"受理续办", "据回执续办", "凭回执受理", "continue_with_receipt"}
    SIGN_RECEIPT_ACTIONS = {"签出授权回执", "签发授权回执", "签出回执", "签发回执", "sign_receipt"}

    def _receipt_ref(self, values: dict[str, Any]) -> str:
        for key in self.RECEIPT_KEYS:
            if values.get(key) not in (None, ""):
                return str(values[key]).strip()
        return ""

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        receipt_ref = self._receipt_ref(values)
        if receipt_ref:
            # 据补偿经办授权回执办理补偿受理续办：内部完成核验、唯一受理与档案落库。
            archive = proxy_flow.register_archive_from_receipt(values)
            return archive, []
        return super().create_entry(values)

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

        if action in self.SIGN_RECEIPT_ACTIONS:
            sign_values = dict(values)
            sign_values.setdefault("场户编号", entry.get("场户编号") or "")
            sign_values.setdefault("补偿事项", entry.get("关联疫情") or entry.get("备注说明") or "")
            result = proxy_flow.sign_receipt(sign_values)
            if not result.get("ok"):
                return None, result["message"]
            receipt = result["entry"]
            entry["授权回执编号"] = receipt.get("回执编号")
            entry["授权回执"] = {
                "回执编号": receipt.get("回执编号"),
                "凭据编号": receipt.get("凭据编号"),
                "原代办人": receipt.get("原代办人"),
                "办理范围": receipt.get("办理范围"),
            }
            return entry, result["message"]

        if action in self.VERIFY_ACTIONS:
            ref = self._receipt_ref({**entry, **values})
            if not ref:
                return None, "该补偿档案未关联补偿经办授权回执，无法核验补偿代办手续"
            receipt = proxy_flow.resolve_receipt(ref)
            if receipt is None:
                return None, f"补偿经办授权回执 {ref} 不存在"
            check = proxy_flow.verify_credential({
                "凭据编号": receipt.get("凭据编号"),
                "场户编号": entry.get("场户编号") or receipt.get("场户编号"),
                "经办事项": receipt.get("经办事项"),
                "事项编号": receipt.get("事项编号"),
            })
            entry["授权核验"] = {
                "ok": check.get("ok"),
                "message": check.get("message"),
                "code": check.get("code"),
                "回执编号": receipt.get("回执编号"),
                "原代办人": receipt.get("原代办人") or receipt.get("代办人"),
                "办理范围": receipt.get("办理范围"),
                "场户编号": receipt.get("场户编号"),
            }
            if check.get("ok"):
                return entry, f"补偿代办手续核验通过：{check['message']}；原代办人 {receipt.get('原代办人')}"
            return entry, f"补偿代办手续核验未通过：{check['message']}"

        if action in self.CONTINUE_ACTIONS:
            ref = self._receipt_ref({**entry, **values})
            if not ref:
                return None, "受理续办需提供补偿经办授权回执编号"
            receipt = proxy_flow.resolve_receipt(ref)
            if receipt is None:
                return None, f"补偿经办授权回执 {ref} 不存在"
            acc = None
            if receipt.get("受理记录id"):
                acc = proxy_flow.wf.get_row("acceptance", int(receipt["受理记录id"]))
            if acc is None:
                switched = proxy_flow.switch_authorization({"receipt_no": ref})
                if not switched.get("ok"):
                    return None, switched.get("message", "受理切换失败")
                acc = switched["acceptance"]
            acc["compensation_fund_id"] = entry_id
            if acc.get("状态") == "已受理":
                acc["状态"] = "办理中"
                acc["status"] = "办理中"
            add_event(acc, "受理续办", str(values.get("operator") or acc.get("受理人") or "补偿经办员"),
                      f"补偿档案 #{entry_id} 据回执 {ref} 办理受理续办")
            proxy_flow.wf.update("acceptance", acc)
            entry["授权回执编号"] = ref
            entry["受理编号"] = acc.get("受理编号", "")
            entry["受理记录id"] = acc.get("id")
            entry["原代办人"] = acc.get("原代办人", "")
            entry["办理范围"] = acc.get("办理范围", "")
            return entry, f"已据回执 {ref} 办理补偿受理续办，受理记录 {acc.get('受理编号')} 继续流转"

        return super()._run_action(entry_id, action, values, remark)
