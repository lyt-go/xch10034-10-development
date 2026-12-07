"""代办授权流程的通用模块适配器基类。

把 ``app.proxy_flow.ProxyFlow`` 的集合包装成既有 ``BaseModuleService``
契约，使 /api/{module} 的列表、登记、动作接口与工作台 UI 可以直接复用。
"""
from __future__ import annotations

from typing import Any

from app.proxy_flow import BusinessRuleError, proxy_flow
from app.services.base import BaseModuleService


class WorkflowModuleService(BaseModuleService):
    WF_COLLECTION = ""
    ENTITY = "代办业务记录"

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(proxy_flow.wf.list_rows(self.WF_COLLECTION))
        for field, expected in (filters or {}).items():
            if field not in self.LIST_FIELDS:
                continue
            needle = expected.casefold()
            rows = [
                row for row in rows
                if needle in str(row.get(field, "")).casefold()
            ]
        if keyword:
            needle = keyword.casefold()
            rows = [
                row for row in rows
                if any(needle in str(value).casefold()
                       for value in row.values() if isinstance(value, (str, int, float)))
            ]
        if status:
            rows = [row for row in rows if row.get("status") == status or row.get("状态") == status]
        rows.sort(key=lambda row: int(row.get("id", 0)), reverse=False)
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return proxy_flow.resolve(self.WF_COLLECTION, entry_id)

    def create_flow(self, values: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        result = self.create_flow(values)
        if result.get("ok"):
            return result.get("entry"), []
        if result.get("code") == "MISSING_FIELDS":
            return None, list(result.get("missing") or self.REQUIRED_FIELDS)
        raise BusinessRuleError(result.get("message", "登记失败"), result.get("code", "RULE_REJECTED"))

    def handle_action(
        self, action: str, entry_id: int, values: dict[str, Any], remark: str | None
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        try:
            result = self.handle_action(action.strip(), entry_id, values, remark)
        except BusinessRuleError as exc:
            return None, exc.message
        if result is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if not result.get("ok"):
            return None, result.get("message", "操作失败")
        return result.get("entry"), result.get("message", "操作成功")
