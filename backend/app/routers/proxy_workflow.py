"""补偿代办核验专项的语义化接口。

路径同时提供中文业务概念对应的多组别名（连字符/下划线/常见英文命名），
核心规则全部在 ``app.proxy_flow.ProxyFlow``，路由层不做业务判断。

注意：本路由必须在通用 ``/api/{module}`` 动态路由之前注册（见 routers/__init__.py）。
"""
from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Request

from app.proxy_flow import proxy_flow

router = APIRouter(prefix="/api", tags=["补偿代办授权流程"])


def _register(paths: list[str], handler: Callable[..., Any], methods: list[str]) -> None:
    for path in paths:
        router.add_api_route(path, handler, methods=methods)


def _page(rows: list[dict[str, Any]], query: dict[str, str]) -> dict[str, Any]:
    page = max(1, int(query.get("page", "1") or "1"))
    size = min(200, max(1, int(query.get("size", "20") or "20")))
    total = len(rows)
    return {"items": rows[(page - 1) * size:page * size], "total": total, "page": page, "size": size}


def _filter_rows(rows: list[dict[str, Any]], query: dict[str, str], fields: list[str]) -> list[dict[str, Any]]:
    result = rows
    for field in fields:
        expected = (query.get(field) or "").strip()
        if expected:
            needle = expected.casefold()
            result = [r for r in result if needle in str(r.get(field, "")).casefold()]
    status = (query.get("status") or query.get("状态") or "").strip()
    if status:
        result = [r for r in result if r.get("status") == status or r.get("状态") == status]
    keyword = (query.get("keyword") or "").strip()
    if keyword:
        needle = keyword.casefold()
        result = [
            r for r in result
            if any(needle in str(v).casefold() for v in r.values() if isinstance(v, (str, int, float)))
        ]
    return result


def _action_values(body: dict[str, Any]) -> dict[str, Any]:
    values = body.get("values")
    return values if isinstance(values, dict) else body


# ── 场户代办凭据 ──────────────────────────────────────────────────────

def list_credentials(request: Request) -> dict[str, Any]:
    query = {k: v for k, v in request.query_params.items()}
    rows = _filter_rows(
        proxy_flow.wf.list_rows("credential"), query,
        ["凭据编号", "场户编号", "场户名称", "代办人", "经办事项", "状态"],
    )
    return _page(rows, query)


def issue_credential(body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.issue_credential(body or {})


def verify_credential_get(request: Request) -> dict[str, Any]:
    return proxy_flow.verify_credential({k: v for k, v in request.query_params.items()})


def verify_credential_post(body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.verify_credential(body or {})


def get_credential(ref: str) -> dict[str, Any]:
    cred = proxy_flow.resolve_credential(ref)
    if cred is None:
        return {"ok": False, "message": f"代办凭据 {ref} 不存在", "code": "CREDENTIAL_NOT_FOUND"}
    return {"ok": True, "message": "ok", "entry": cred, "credential": cred}


def revoke_credential(ref: str, body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.revoke_credential(ref, body or {})


def credential_action(ref: str, body: dict[str, Any] = None) -> dict[str, Any]:
    body = body or {}
    action = str(body.get("action") or "").strip()
    from app.services.proxy_credential import ProxyCredentialService
    service = ProxyCredentialService()
    entry, message = service.run_action(ref, action, _action_values(body), body.get("remark"))
    return {"ok": entry is not None, "message": message, "entry": entry}


_register(["/proxy-credentials", "/proxy_credentials", "/farm-proxy-credentials",
           "/farm_proxy_credentials", "/agency-credentials", "/agency_credentials",
           "/agent-credentials", "/credentials", "/daiban-credentials"],
          list_credentials, ["GET"])
_register(["/proxy-credentials", "/proxy_credentials", "/farm-proxy-credentials",
           "/agency-credentials", "/agent-credentials", "/credentials"],
          issue_credential, ["POST"])
_register(["/proxy-credentials/verify", "/proxy_credentials/verify",
           "/credentials/verify", "/proxy-workflow/verify-credential"],
          verify_credential_get, ["GET"])
_register(["/proxy-credentials/verify", "/proxy_credentials/verify",
           "/credentials/verify", "/proxy-workflow/verify-credential"],
          verify_credential_post, ["POST"])
# 静态 verify 已先注册；下面的 {ref} 路由不会抢先匹配。
_register(["/proxy-credentials/{ref}", "/proxy_credentials/{ref}",
           "/farm-proxy-credentials/{ref}", "/agency-credentials/{ref}",
           "/credentials/{ref}"], get_credential, ["GET"])
_register(["/proxy-credentials/{ref}/revoke", "/proxy_credentials/{ref}/revoke",
           "/proxy-credentials/{ref}/withdraw", "/proxy_credentials/{ref}/withdraw",
           "/proxy-credentials/{ref}/recall", "/proxy_credentials/{ref}/收回",
           "/credentials/{ref}/revoke"], revoke_credential, ["POST"])
_register(["/proxy-credentials/{ref}/actions", "/proxy_credentials/{ref}/actions",
           "/credentials/{ref}/actions"], credential_action, ["POST"])


# ── 补偿经办授权回执 ──────────────────────────────────────────────────

def list_receipts(request: Request) -> dict[str, Any]:
    query = {k: v for k, v in request.query_params.items()}
    rows = _filter_rows(
        proxy_flow.wf.list_rows("receipt"), query,
        ["回执编号", "凭据编号", "场户编号", "场户名称", "代办人", "原代办人", "经办事项", "状态"],
    )
    return _page(rows, query)


def sign_receipt(body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.sign_receipt(body or {})


def get_receipt(ref: str) -> dict[str, Any]:
    receipt = proxy_flow.resolve_receipt(ref)
    if receipt is None:
        return {"ok": False, "message": f"授权回执 {ref} 不存在", "code": "RECEIPT_NOT_FOUND"}
    return {"ok": True, "message": "ok", "entry": receipt, "receipt": receipt}


def receipt_action(ref: str, body: dict[str, Any] = None) -> dict[str, Any]:
    body = body or {}
    action = str(body.get("action") or "").strip()
    from app.services.compensation_auth_receipt import CompensationAuthReceiptService
    service = CompensationAuthReceiptService()
    entry, message = service.run_action(ref, action, _action_values(body), body.get("remark"))
    return {"ok": entry is not None, "message": message, "entry": entry}


_register(["/compensation-auth-receipts", "/compensation_auth_receipts",
           "/auth-receipts", "/auth_receipts", "/authorization-receipts",
           "/compensation-receipts", "/compensation_receipts", "/proxy-receipts",
           "/receipts", "/compensation-auth-receipt"],
          list_receipts, ["GET"])
_register(["/compensation-auth-receipts", "/compensation_auth_receipts",
           "/auth-receipts", "/authorization-receipts", "/compensation-receipts",
           "/proxy-receipts", "/receipts"], sign_receipt, ["POST"])
_register(["/compensation-auth-receipts/{ref}", "/compensation_auth_receipts/{ref}",
           "/auth-receipts/{ref}", "/authorization-receipts/{ref}",
           "/compensation-receipts/{ref}", "/receipts/{ref}"], get_receipt, ["GET"])
_register(["/compensation-auth-receipts/{ref}/actions",
           "/compensation_auth_receipts/{ref}/actions",
           "/auth-receipts/{ref}/actions", "/receipts/{ref}/actions"],
          receipt_action, ["POST"])


# ── 补偿代办申请 ─────────────────────────────────────────────────────

def list_applications(request: Request) -> dict[str, Any]:
    query = {k: v for k, v in request.query_params.items()}
    rows = _filter_rows(
        proxy_flow.wf.list_rows("application"), query,
        ["申请编号", "事项编号", "补偿事项", "场户编号", "场户名称", "代办人",
         "凭据编号", "回执编号", "受理席", "状态"],
    )
    return _page(rows, query)


def submit_application(body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.submit_application(body or {})


def get_application(ref: str) -> dict[str, Any]:
    app = proxy_flow.resolve_application(ref)
    if app is None:
        return {"ok": False, "message": f"代办申请 {ref} 不存在", "code": "APPLICATION_NOT_FOUND"}
    acceptance = None
    if app.get("受理记录id"):
        acceptance = proxy_flow.wf.get_row("acceptance", int(app["受理记录id"]))
    return {"ok": True, "message": "ok", "entry": app, "application": app, "acceptance": acceptance}


def review_application(ref: str, body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.submit_review(ref, _action_values(body or {}))


def continue_application(ref: str, body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.continue_application(ref, _action_values(body or {}))


def route_application(ref: str, body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.route_application(ref, _action_values(body or {}))


def application_action(ref: str, body: dict[str, Any] = None) -> dict[str, Any]:
    body = body or {}
    action = str(body.get("action") or "").strip()
    from app.services.compensation_application import CompensationApplicationService
    service = CompensationApplicationService()
    entry, message = service.run_action(ref, action, _action_values(body), body.get("remark"))
    return {"ok": entry is not None, "message": message, "entry": entry}


_register(["/compensation-applications", "/compensation_applications",
           "/proxy-applications", "/proxy_applications", "/compensation-application",
           "/proxy-application", "/agency-applications", "/daiban-applications"],
          list_applications, ["GET"])
_register(["/compensation-applications", "/compensation_applications",
           "/proxy-applications", "/proxy_applications", "/compensation-application",
           "/agency-applications"], submit_application, ["POST"])
_register(["/compensation-applications/{ref}", "/compensation_applications/{ref}",
           "/proxy-applications/{ref}", "/proxy_applications/{ref}"],
          get_application, ["GET"])
_register(["/compensation-applications/{ref}/submit-review",
           "/compensation_applications/{ref}/submit-review",
           "/compensation-applications/{ref}/send-review",
           "/compensation-applications/{ref}/review",
           "/compensation-applications/{ref}/送审",
           "/proxy-applications/{ref}/submit-review"], review_application, ["POST"])
_register(["/compensation-applications/{ref}/continue",
           "/compensation_applications/{ref}/continue",
           "/compensation-applications/{ref}/continue-handling",
           "/compensation-applications/{ref}/继续办理",
           "/proxy-applications/{ref}/continue"], continue_application, ["POST"])
_register(["/compensation-applications/{ref}/route",
           "/compensation_applications/{ref}/route",
           "/compensation-applications/{ref}/return-desk",
           "/compensation-applications/{ref}/route-to-desk",
           "/compensation-applications/{ref}/送回受理席"], route_application, ["POST"])
_register(["/compensation-applications/{ref}/actions",
           "/compensation_applications/{ref}/actions",
           "/proxy-applications/{ref}/actions"], application_action, ["POST"])


# ── 补偿受理记录 ─────────────────────────────────────────────────────

def list_acceptances(request: Request) -> dict[str, Any]:
    query = {k: v for k, v in request.query_params.items()}
    rows = _filter_rows(
        proxy_flow.wf.list_rows("acceptance"), query,
        ["受理编号", "事项编号", "补偿事项", "场户编号", "场户名称", "原代办人",
         "当前代办人", "凭据编号", "回执编号", "受理席", "状态"],
    )
    return _page(rows, query)


def get_acceptance(ref: str) -> dict[str, Any]:
    acc = proxy_flow.resolve_acceptance(ref)
    if acc is None:
        return {"ok": False, "message": f"受理记录 {ref} 不存在", "code": "ACCEPTANCE_NOT_FOUND"}
    return {"ok": True, "message": "ok", "entry": acc, "acceptance": acc}


def continue_acceptance(ref: str, body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.continue_acceptance(ref, _action_values(body or {}))


_register(["/compensation-acceptances", "/compensation_acceptances",
           "/acceptance-records", "/acceptance_records", "/compensation-cases",
           "/acceptances"], list_acceptances, ["GET"])
_register(["/compensation-acceptances/{ref}", "/compensation_acceptances/{ref}",
           "/acceptance-records/{ref}", "/acceptances/{ref}"], get_acceptance, ["GET"])
_register(["/compensation-acceptances/{ref}/continue",
           "/compensation_acceptances/{ref}/continue",
           "/compensation-acceptances/{ref}/continue-handling",
           "/compensation-acceptances/{ref}/受理续办"], continue_acceptance, ["POST"])


# ── 跨实体编排：切换受理 / 据回执登记档案 / 同名对照 / 演练场景 / 闸门 ──

def switch_authorization(body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.switch_authorization(body or {})


def resolve_cluster(body: dict[str, Any] = None) -> dict[str, Any]:
    body = body or {}
    app_ref = body.get("application_id") or body.get("申请编号") or body.get("ref")
    if app_ref:
        return proxy_flow.accept_application(app_ref, body)
    return proxy_flow.switch_authorization(body)


def register_compensation(body: dict[str, Any] = None) -> dict[str, Any]:
    try:
        archive = proxy_flow.register_archive_from_receipt(body or {})
    except Exception as exc:  # BusinessRuleError 等统一转业务响应
        return {"ok": False, "message": getattr(exc, "message", str(exc)),
                "code": getattr(exc, "code", "RULE_REJECTED")}
    return proxy_flow._ok(f"补偿档案 #{archive['id']} 已据授权回执登记并完成受理续办",
                          archive, archive=archive)


def seed_scenario() -> dict[str, Any]:
    return proxy_flow.seed_scenario()


def farms_by_name(name: str) -> dict[str, Any]:
    result = proxy_flow.same_name_check({"场户名称": name})
    return {"ok": True, "name": name, "farms": result.get("same_name_farms", [])}


def same_name_check(body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.same_name_check(body or {})


def arm_hold(body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.arm_hold(body or {})


def release_hold(body: dict[str, Any] = None) -> dict[str, Any]:
    return proxy_flow.release_hold(body or {})


def list_holds() -> dict[str, Any]:
    return {"ok": True, "holds": proxy_flow.gates.list_gates()}


def get_hold(key: str) -> dict[str, Any]:
    gate = proxy_flow.gates.status(key)
    if gate is None:
        return {"ok": False, "message": f"闸门 {key} 不存在", "code": "HOLD_NOT_FOUND"}
    return {"ok": True, "hold": gate}


def workflow_index() -> dict[str, Any]:
    return {
        "ok": True,
        "workflow": "compensation-proxy-authorization",
        "collections": {
            "credentials": len(proxy_flow.wf.list_rows("credential")),
            "receipts": len(proxy_flow.wf.list_rows("receipt")),
            "applications": len(proxy_flow.wf.list_rows("application")),
            "acceptances": len(proxy_flow.wf.list_rows("acceptance")),
            "farm_directory": len(proxy_flow.wf.list_rows("farm_directory")),
        },
        "endpoints": [
            "GET/POST /api/proxy-credentials",
            "POST /api/proxy-credentials/{ref}/revoke",
            "POST /api/proxy-credentials/verify",
            "GET/POST /api/compensation-auth-receipts",
            "GET/POST /api/compensation-applications",
            "POST /api/compensation-applications/{ref}/submit-review",
            "POST /api/compensation-applications/{ref}/continue",
            "POST /api/compensation-applications/{ref}/route",
            "GET/POST /api/compensation-acceptances",
            "POST /api/compensation-workflow/switch",
            "POST /api/compensation-workflow/register-compensation",
            "POST /api/proxy-workflow/seed-scenario",
            "GET /api/farms/by-name/{name}",
            "POST /api/proxy-workflow/same-name-check",
            "POST /api/proxy-workflow/hold",
            "POST /api/proxy-workflow/release",
        ],
    }


_register(["/compensation-workflow/switch", "/proxy-workflow/switch"],
          switch_authorization, ["POST"])
_register(["/compensation-workflow/resolve", "/proxy-workflow/resolve"],
          resolve_cluster, ["POST"])
_register(["/compensation-workflow/register-compensation",
           "/compensation-workflow/register-archive",
           "/proxy-workflow/register-compensation"], register_compensation, ["POST"])
_register(["/proxy-workflow/seed-scenario", "/compensation-workflow/seed-scenario"],
          seed_scenario, ["POST"])
_register(["/farms/by-name/{name}", "/farm-register/by-name/{name}",
           "/farm_register/by-name/{name}"], farms_by_name, ["GET"])
_register(["/proxy-workflow/same-name-check", "/compensation-workflow/same-name-check",
           "/proxy-credentials/same-name-check"], same_name_check, ["POST"])
_register(["/proxy-workflow/hold", "/proxy-workflow/gate/arm", "/holds/arm"],
          arm_hold, ["POST"])
_register(["/proxy-workflow/release", "/proxy-workflow/gate/release", "/holds/release"],
          release_hold, ["POST"])
_register(["/proxy-workflow/holds", "/holds"], list_holds, ["GET"])
_register(["/proxy-workflow/holds/{key}", "/holds/{key}"], get_hold, ["GET"])
_register(["/proxy-workflow", "/compensation-workflow"], workflow_index, ["GET"])
