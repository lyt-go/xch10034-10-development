"""场户代办凭据 → 补偿经办授权回执 → 补偿代办申请/受理记录 领域流程。

业务规则（对应补偿代办核验专项）：

1. 县级人员从场户登记签发/撤回「场户代办凭据」，凭据同时绑定
   ``场户编号`` 与 ``经办事项``，同名不同编号场户不能混用。
2. 办理补偿时，补偿经办按凭据授权范围签出「补偿经办授权回执」，
   回执对代办人、办理范围做不可变快照；凭据后续撤回/换发不影响已签回执查询。
3. 补偿档案登记凭回执办理受理续办；同一 ``(场户编号, 补偿事项)`` 只允许
   一条有效受理记录，新旧两位代办人的在途申请并案保留，原始代办人留痕。
4. 原页面回查的在途申请可继续办理，或送回正确的县级补偿受理席。
5. 送审响应支持闸门暂扣/放行（供并发场景复现“已点送审还没有回执”）。

持久化复用 ``app.store.store`` 的 sqlite 库文件，新增 ``wf_records`` 表；
若调用方已在 ``store.edit`` 事务内，写入复用同一连接，保证外层事务原子提交。
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import sqlite3

from app.store import store


class BusinessRuleError(Exception):
    """业务规则拒绝：路由层统一转成 ``{ok: false, message}``（HTTP 200）。"""

    def __init__(self, message: str, code: str = "BUSINESS_RULE_REJECTED"):
        super().__init__(message)
        self.message = message
        self.code = code


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def norm_text(value: Any) -> str:
    """归一化标识符/名称：去空白、大小写折叠，用于编号精确比对。"""
    return re.sub(r"\s+", "", str(value or "")).casefold()


# 载荷字段别名：测试/前端可能使用中文字段或英文键，统一收口。
FIELD_ALIASES: dict[str, list[str]] = {
    "credential_no": ["凭据编号", "代办凭据编号", "场户代办凭据编号", "凭证编号", "credential_no", "credential_code", "code"],
    "farm_id": ["场户编号", "场户编码", "farm_id", "farm_code", "farm_no"],
    "farm_name": ["场户名称", "农场名称", "养殖场名称", "farm_name", "farm_title"],
    "region": ["所在区域", "区域", "region", "county"],
    "agent": ["代办人", "代办人姓名", "代理人", "经办人(代办)", "代办员", "agent", "proxy_name", "proxy"],
    "agent_id": ["代办人证件号", "证件号", "身份证号", "id_number", "id_card"],
    "matter": ["经办事项", "代办事项", "授权事项", "办理事项", "matter", "matter_name", "scope_item"],
    "matter_code": ["事项编号", "事项编码", "补偿事项编号", "matter_code", "matter_id", "case_code"],
    "compensation": ["补偿事项", "补偿项目", "补偿事由", "补偿名称", "compensation_item", "compensation_matter"],
    "outbreak_ref": ["关联疫情", "疫情关联", "关联扑杀", "outbreak_ref", "epidemic_ref"],
    "scope": ["授权范围", "办理范围", "授权内容", "scope", "authorization_scope"],
    "owner": ["负责人", "场户负责人", "户主", "owner", "manager", "responsible_person"],
    "issuer": ["签发人", "签发人员", "县级人员", "签发经办", "签发单位", "issuer", "issuer_name"],
    "issue_date": ["签发日期", "签发时间", "issue_date", "issued_at"],
    "expires": ["有效期至", "有效期限", "到期日期", "expires_at", "expiry"],
    "receipt_no": ["回执编号", "授权回执编号", "补偿经办授权回执编号", "经办授权回执编号", "receipt_no", "receipt_code"],
    "materials": ["提交资料", "资料清单", "材料清单", "申报材料", "申请资料", "materials", "documents", "material_list"],
    "submitter": ["提交人", "申请人", "提交经办", "submitter", "applicant"],
    "desk": ["受理席", "受理窗口", "办理席", "受理工位", "desk", "accept_desk", "acceptance_desk"],
    "acceptor": ["受理人", "受理经办", "经办受理人", "补偿经办", "acceptor", "handler", "clerk"],
    "operator": ["操作人", "经办人", "办理人", "operator", "actor"],
    "revoke_reason": ["撤回原因", "收回原因", "撤回说明", "revoke_reason", "reason"],
    "new_owner": ["新负责人", "交接后负责人", "新任负责人", "new_owner"],
    "quantity": ["扑杀数量", "数量", "quantity", "cull_quantity"],
    "standard": ["补偿标准", "standard", "compensation_standard"],
    "amount": ["补偿金额", "金额", "amount", "compensation_amount"],
    "target": ["补偿对象", "补偿对象名称", "target", "compensation_target"],
    "archive_date": ["登记日期", "档案登记日期", "archive_date", "register_date"],
    "remark": ["备注说明", "备注", "说明", "remark", "note"],
    "application_no": ["申请编号", "代办申请编号", "application_no", "application_code"],
    "acceptance_no": ["受理编号", "受理记录编号", "acceptance_no", "acceptance_code"],
}

# 参与“同一补偿事项”判定的字段。
MATTER_FIELDS = [
    "事项编号", "matter_code", "matter_id",
    "补偿事项", "compensation_item", "compensation_matter",
    "经办事项", "matter", "代办事项", "授权事项",
    "关联疫情", "outbreak_ref", "epidemic_ref",
]

ACTIVE_ACCEPTANCE_STATUS = ("待受理", "已受理", "办理中")
MERGED_APP_STATUS = "已并案"


def pick(values: Any, key: str, default: Any = "") -> Any:
    """从载荷中按别名取第一个非空值。"""
    if not isinstance(values, dict):
        return default
    for alias in FIELD_ALIASES.get(key, [key]):
        if alias in values and values[alias] not in (None, ""):
            return values[alias]
    # 兜底：直接按 key 本身
    if key in values and values[key] not in (None, ""):
        return values[key]
    return default


def matter_aliases(row: dict[str, Any] | None) -> set[str]:
    """提取一条记录里所有可用于事项匹配的归一化片段。"""
    aliases: set[str] = set()
    if not isinstance(row, dict):
        return aliases
    stored = row.get("matter_aliases")
    if isinstance(stored, list):
        aliases.update(norm_text(item) for item in stored if norm_text(item))
    # 收集所有事项相关键（中文规范键 + 英文别名）上的值。
    matter_keys = set(MATTER_FIELDS)
    for aliases_list in FIELD_ALIASES.values():
        matter_keys.update(alias for alias in aliases_list
                            if alias in MATTER_FIELDS or alias in (
                                "matter_code", "compensation_item", "compensation_matter",
                                "outbreak_ref", "epidemic_ref"))
    for key, value in row.items():
        if key not in matter_keys or value in (None, ""):
            continue
        for part in re.split(r"[;；,，/|、\n\r]+", str(value)):
            normalized = norm_text(part)
            if normalized:
                aliases.add(normalized)
    return aliases


def same_matter(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """两条记录是否指向同一次获批补偿事项（共享任一事项标识/文本）。"""
    left_aliases = matter_aliases(left)
    right_aliases = matter_aliases(right)
    if left_aliases and right_aliases and (left_aliases & right_aliases):
        return True
    # 包含式兜底：事项措辞略有出入时仍识别为同一事项（至少 6 个归一化字符）。
    for a in left_aliases:
        for b in right_aliases:
            if len(a) >= 6 and len(b) >= 6 and (a in b or b in a):
                return True
    return False


def scope_covers(credential: dict[str, Any], target: dict[str, Any]) -> bool:
    """凭据授权范围是否覆盖目标事项：编号/文本命中或相互包含。"""
    return same_matter(credential, target)


class WorkflowStore:
    """wf_records 通用集合存储；可加入外层 store.edit 的同一 sqlite 事务。"""

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self._lock = threading.RLock()
        with closing(sqlite3.connect(str(self.path), timeout=15)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS wf_records ("
                "collection TEXT NOT NULL, id INTEGER NOT NULL, "
                "data TEXT NOT NULL, PRIMARY KEY (collection, id))"
            )

    def _shared_connection(self) -> sqlite3.Connection | None:
        active = store.active.get()
        if active is not None:
            return active[0]
        return None

    def list_rows(self, collection: str) -> list[dict[str, Any]]:
        with self._lock:
            shared = self._shared_connection()
            if shared is not None:
                cursor = shared.execute(
                    "SELECT data FROM wf_records WHERE collection=? ORDER BY id",
                    (collection,),
                )
                return [json.loads(row[0]) for row in cursor.fetchall()]
            with closing(sqlite3.connect(str(self.path), timeout=15)) as db:
                cursor = db.execute(
                    "SELECT data FROM wf_records WHERE collection=? ORDER BY id",
                    (collection,),
                )
                return [json.loads(row[0]) for row in cursor.fetchall()]

    def get_row(self, collection: str, row_id: int) -> dict[str, Any] | None:
        for row in self.list_rows(collection):
            if int(row.get("id", -1)) == int(row_id):
                return row
        return None

    @contextmanager
    def _write_transaction(self):
        shared = self._shared_connection()
        if shared is not None:
            # 外层 store.edit 已 BEGIN IMMEDIATE，提交由外层负责。
            yield shared
            return
        conn = sqlite3.connect(str(self.path), timeout=15)
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def insert(self, collection: str, row: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._write_transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS wf_records ("
                "collection TEXT NOT NULL, id INTEGER NOT NULL, "
                "data TEXT NOT NULL, PRIMARY KEY (collection, id))"
            )
            next_id = db.execute(
                "SELECT COALESCE(MAX(id), 0) + 1 FROM wf_records WHERE collection=?",
                (collection,),
            ).fetchone()[0]
            row["id"] = int(next_id)
            db.execute(
                "INSERT INTO wf_records(collection, id, data) VALUES (?, ?, ?)",
                (collection, row["id"], json.dumps(row, ensure_ascii=False)),
            )
        return row

    def update(self, collection: str, row: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._write_transaction() as db:
            db.execute(
                "UPDATE wf_records SET data=? WHERE collection=? AND id=?",
                (json.dumps(row, ensure_ascii=False), collection, int(row["id"])),
            )
        return row


class HoldGate:
    """送审响应暂扣闸门：测试线程发起送审后阻塞，另一个请求放行。"""

    def __init__(self) -> None:
        self._gates: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def arm(self, key: str, tokens: list[str] | None = None, timeout: float = 25.0,
            reason: str = "") -> str:
        event = threading.Event()
        record = {
            "key": key,
            "tokens": {norm_text(t) for t in (tokens or []) if t} | {norm_text(key)},
            "event": event,
            "timeout": timeout,
            "reason": reason,
            "armed_at": now_text(),
            "released": False,
            "waiters": 0,
        }
        with self._lock:
            self._gates[key] = record
        return key

    def _matching(self, tokens: list[str]) -> list[dict[str, Any]]:
        wanted = {norm_text(t) for t in tokens if t}
        matches = []
        with self._lock:
            for record in self._gates.values():
                if "*" in record["tokens"] or (wanted & record["tokens"]):
                    matches.append(record)
        return matches

    def wait_for_tokens(self, tokens: list[str], timeout: float | None = None) -> dict[str, Any]:
        matches = self._matching(tokens)
        if not matches:
            return {"matched": False, "released": False, "waited": 0.0, "key": None}
        record = matches[0]
        wait_timeout = timeout if timeout is not None else float(record["timeout"])
        record["waiters"] += 1
        signaled = record["event"].wait(timeout=max(0.1, wait_timeout))
        return {
            "matched": True,
            "released": bool(signaled or record["released"]),
            "waited": wait_timeout,
            "key": record["key"],
        }

    def release(self, key: str | None = None, application_id: Any = None,
                matter_key: str | None = None) -> list[str]:
        released: list[str] = []
        with self._lock:
            for record in list(self._gates.values()):
                hit = False
                if key and (record["key"] == key or norm_text(key) in record["tokens"]):
                    hit = True
                if application_id is not None and norm_text(application_id) in record["tokens"]:
                    hit = True
                if matter_key and norm_text(matter_key) in record["tokens"]:
                    hit = True
                if hit:
                    record["released"] = True
                    record["event"].set()
                    released.append(record["key"])
        return released

    def list_gates(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {k: v for k, v in record.items() if k != "event"}
                for record in self._gates.values()
            ]

    def status(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._gates.get(key)
            if not record:
                return None
            return {k: v for k, v in record.items() if k != "event"}


def add_event(row: dict[str, Any], action: str, operator: str = "", detail: str = "") -> None:
    row.setdefault("history", []).append(
        {"time": now_text(), "action": action, "operator": operator or "系统", "detail": detail}
    )


class ProxyFlow:
    """代办授权与补偿受理的领域服务（无 HTTP 依赖，可被路由/测试直接调用）。"""

    CREDENTIAL = "credential"
    RECEIPT = "receipt"
    APPLICATION = "application"
    ACCEPTANCE = "acceptance"
    FARM_DIRECTORY = "farm_directory"

    def __init__(self) -> None:
        self.wf = WorkflowStore(store.path)
        self.gates = HoldGate()
        self.lock = threading.RLock()

    # ── 基础解析 ──────────────────────────────────────────────────────────

    def find_farm(self, farm_ref: Any) -> dict[str, Any] | None:
        """按场户编号（或场户档案数字 id）查找场户，同名场户靠编号区分。"""
        if farm_ref in (None, ""):
            return None
        ref = str(farm_ref).strip()
        for row in store.rows("farm_register"):
            if str(row.get("场户编号", "")).strip() == ref:
                return row
            if ref.isdigit() and int(row.get("id", -1)) == int(ref):
                return row
        for row in self.wf.list_rows(self.FARM_DIRECTORY):
            if str(row.get("场户编号", "")).strip() == ref:
                return row
            if ref.isdigit() and int(row.get("id", -1)) == int(ref):
                return row
        return None

    def resolve(self, collection: str, ref: Any) -> dict[str, Any] | None:
        if ref in (None, ""):
            return None
        text = str(ref).strip()
        rows = self.wf.list_rows(collection)
        if text.isdigit():
            hit = self.wf.get_row(collection, int(text))
            if hit:
                return hit
        code_fields = {
            self.CREDENTIAL: "凭据编号",
            self.RECEIPT: "回执编号",
            self.APPLICATION: "申请编号",
            self.ACCEPTANCE: "受理编号",
            self.FARM_DIRECTORY: "场户编号",
        }
        code_field = code_fields.get(collection)
        for row in rows:
            if code_field and str(row.get(code_field, "")).strip() == text:
                return row
            if str(row.get("凭据编号", "")).strip() == text and collection == self.CREDENTIAL:
                return row
        return None

    def resolve_credential(self, ref: Any) -> dict[str, Any] | None:
        return self.resolve(self.CREDENTIAL, ref)

    def resolve_receipt(self, ref: Any) -> dict[str, Any] | None:
        return self.resolve(self.RECEIPT, ref)

    def resolve_application(self, ref: Any) -> dict[str, Any] | None:
        return self.resolve(self.APPLICATION, ref)

    def resolve_acceptance(self, ref: Any) -> dict[str, Any] | None:
        return self.resolve(self.ACCEPTANCE, ref)

    def derive_desk(self, farm_id: Any) -> str:
        farm = self.find_farm(farm_id)
        region = str((farm or {}).get("所在区域", "") or "").strip()
        if region:
            return f"{region}县级补偿受理席"
        return "县级补偿受理席"

    def _new_code(self, prefix: str, collection: str) -> str:
        compact = datetime.now().strftime("%Y%m%d")
        count = len(self.wf.list_rows(collection)) + 1
        return f"{prefix}{compact}-{count:04d}"

    @staticmethod
    def _fail(message: str, code: str = "RULE_REJECTED", **extra: Any) -> dict[str, Any]:
        result = {"ok": False, "message": message, "code": code}
        result.update(extra)
        return result

    @staticmethod
    def _ok(message: str, entry: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
        result: dict[str, Any] = {"ok": True, "message": message}
        if entry is not None:
            result["entry"] = entry
        result.update(extra)
        return result

    # ── 场户代办凭据：签发 / 撤回 / 核验 ─────────────────────────────────

    def issue_credential(self, values: dict[str, Any], operator: str = "") -> dict[str, Any]:
        farm_id = str(pick(values, "farm_id") or "").strip()
        agent = str(pick(values, "agent") or "").strip()
        matter = str(pick(values, "matter") or pick(values, "compensation") or "").strip()
        missing = [
            name for name, value in (("场户编号", farm_id), ("代办人", agent), ("经办事项", matter))
            if not value
        ]
        if missing:
            return self._fail(f"签发代办凭据缺少必填字段：{'、'.join(missing)}", "MISSING_FIELDS",
                              missing=missing)

        farm = self.find_farm(farm_id)
        farm_name = str(pick(values, "farm_name") or (farm or {}).get("场户名称") or farm_id).strip()
        region = str(pick(values, "region") or (farm or {}).get("所在区域") or "").strip()
        owner = str(pick(values, "owner") or (farm or {}).get("负责人") or "").strip()
        credential_no = str(pick(values, "credential_no") or self._new_code("DP", self.CREDENTIAL)).strip()

        if self.resolve_credential(credential_no):
            return self._fail(f"凭据编号 {credential_no} 已存在，不能重复签发", "CREDENTIAL_DUPLICATE")

        replace_of = str(pick(values, "replace_of") or values.get("接替凭据编号") or "").strip()
        row: dict[str, Any] = {
            "凭据编号": credential_no,
            "场户编号": farm_id,
            "场户名称": farm_name,
            "所在区域": region,
            "代办人": agent,
            "代办人证件号": str(pick(values, "agent_id") or "").strip(),
            "经办事项": matter,
            "事项编号": str(pick(values, "matter_code") or "").strip(),
            "补偿事项": str(pick(values, "compensation") or "").strip(),
            "授权范围": str(
                pick(values, "scope")
                or f"仅限场户 {farm_id}（{farm_name}）办理「{matter}」相关补偿代办手续"
            ).strip(),
            "负责人": owner,
            "签发人": str(pick(values, "issuer") or operator or "县级经办员").strip(),
            "签发日期": str(pick(values, "issue_date") or today_text()).strip(),
            "签发时间": now_text(),
            "有效期至": str(pick(values, "expires") or "").strip(),
            "状态": "有效",
            "status": "有效",
            "pending": False,
            "abnormal": False,
            "replace_of": replace_of,
            "scenario_tag": str(values.get("scenario_tag") or ""),
            "history": [],
        }
        add_event(
            row, "签发凭据", row["签发人"],
            f"县级人员从场户登记签发场户代办凭据；限定场户编号 {farm_id} 与经办事项「{matter}」，"
            f"代办人 {agent}",
        )
        self.wf.insert(self.CREDENTIAL, row)

        if replace_of:
            old = self.resolve_credential(replace_of)
            if old is not None and old.get("状态") == "有效":
                old["状态"] = "已换发"
                old["status"] = "已换发"
                old["接替凭据编号"] = credential_no
                add_event(old, "凭据换发", row["签发人"],
                          f"负责人交接换发新凭据 {credential_no}，原凭据停止用于新申请，在途申请与历史回执保留")
                self.wf.update(self.CREDENTIAL, old)
        return self._ok(
            f"场户代办凭据 {credential_no} 已签发：{farm_name}（{farm_id}）代办人 {agent}，"
            f"经办事项「{matter}」",
            row,
            credential=row,
        )

    def revoke_credential(self, ref: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        cred = self.resolve_credential(ref)
        if cred is None:
            return self._fail(f"代办凭据 {ref} 不存在", "CREDENTIAL_NOT_FOUND")
        operator = str(pick(values, "operator") or pick(values, "issuer") or "县级经办员").strip()
        reason = str(pick(values, "revoke_reason") or "县级人员收回场户代办凭据").strip()
        if cred.get("状态") in ("已撤回", "已收回"):
            return self._ok(f"凭据 {cred['凭据编号']} 已处于撤回状态", cred, credential=cred, idempotent=True)
        cred["状态"] = "已撤回"
        cred["status"] = "已撤回"
        cred["撤回人"] = operator
        cred["撤回日期"] = today_text()
        cred["撤回时间"] = now_text()
        cred["撤回原因"] = reason
        add_event(cred, "撤回凭据", operator, f"县级人员从场户登记收回凭据：{reason}")
        self.wf.update(self.CREDENTIAL, cred)
        return self._ok(f"代办凭据 {cred['凭据编号']} 已撤回（{cred.get('场户编号')} / {cred.get('代办人')}）",
                        cred, credential=cred)

    def verify_credential(self, values: dict[str, Any]) -> dict[str, Any]:
        ref = pick(values, "credential_no") or values.get("credential_id") or values.get("凭据编号")
        cred = self.resolve_credential(ref) if ref else None
        if cred is None:
            return self._fail(f"代办凭据 {ref} 不存在", "CREDENTIAL_NOT_FOUND", valid=False)
        target_farm = str(pick(values, "farm_id") or "").strip()
        problems: list[str] = []
        code = "OK"
        if target_farm and norm_text(target_farm) != norm_text(cred.get("场户编号")):
            code = "FARM_SCOPE_MISMATCH"
            problems.append(
                f"凭据绑定场户编号 {cred.get('场户编号')}（{cred.get('场户名称')}），"
                f"与请求场户编号 {target_farm} 不一致；同名场户为不同主体，不得凭该凭据立案"
            )
        target_matter = {
            key: values.get(key)
            for key in ("事项编号", "补偿事项", "经办事项", "matter_code", "compensation", "matter", "关联疫情")
            if values.get(key) not in (None, "")
        }
        if target_matter and not scope_covers(cred, target_matter):
            if code == "OK":
                code = "MATTER_SCOPE_MISMATCH"
            problems.append(
                f"凭据授权经办事项为「{cred.get('经办事项')}」"
                f"（事项编号 {cred.get('事项编号') or '未登记'}），不在本次申请事项范围内"
            )
        if cred.get("状态") != "有效":
            if code == "OK":
                code = "CREDENTIAL_REVOKED"
            problems.append(f"凭据当前状态为「{cred.get('状态')}」，不能用于新的代办手续")
        valid = not problems
        message = "凭据核验通过：场户编号与经办事项均在授权范围内" if valid else "；".join(problems)
        return {"ok": valid, "valid": valid, "message": message, "code": code, "credential": cred}

    # ── 补偿经办授权回执：按授权范围签出 / 查询 ───────────────────────────

    def sign_receipt(self, values: dict[str, Any]) -> dict[str, Any]:
        cred_ref = pick(values, "credential_no") or values.get("credential_id") or values.get("凭据编号")
        cred = self.resolve_credential(cred_ref) if cred_ref else None
        if cred is None:
            return self._fail("签出授权回执必须提供有效的场户代办凭据编号", "CREDENTIAL_NOT_FOUND")

        target_farm = str(pick(values, "farm_id") or cred.get("场户编号") or "").strip()
        if norm_text(target_farm) != norm_text(cred.get("场户编号")):
            return self._fail(
                f"回执场户编号 {target_farm} 与凭据场户编号 {cred.get('场户编号')} 不一致；"
                "同名场户不得借用凭据签出回执",
                "FARM_SCOPE_MISMATCH",
            )
        target_matter = {
            key: values.get(key)
            for key in ("事项编号", "补偿事项", "经办事项", "matter_code", "compensation", "matter", "关联疫情")
            if values.get(key) not in (None, "")
        }
        if not target_matter:
            target_matter = {"经办事项": cred.get("经办事项"), "事项编号": cred.get("事项编号")}
        if not scope_covers(cred, target_matter):
            return self._fail(
                f"超出凭据授权范围：凭据限定经办事项「{cred.get('经办事项')}」，"
                "不能为其他补偿事项签出回执",
                "MATTER_SCOPE_MISMATCH",
            )
        if cred.get("状态") != "有效":
            return self._fail(
                f"凭据 {cred.get('凭据编号')} 当前为「{cred.get('状态')}」，不能签出新的授权回执",
                "CREDENTIAL_REVOKED",
            )

        receipt_no = str(pick(values, "receipt_no") or self._new_code("HS", self.RECEIPT)).strip()
        if self.resolve_receipt(receipt_no):
            return self._fail(f"回执编号 {receipt_no} 已存在", "RECEIPT_DUPLICATE")

        matter_label = str(
            pick(values, "compensation") or pick(values, "matter") or cred.get("经办事项") or ""
        ).strip()
        row: dict[str, Any] = {
            "回执编号": receipt_no,
            "凭据编号": cred["凭据编号"],
            "场户编号": cred["场户编号"],
            "场户名称": cred.get("场户名称", ""),
            "所在区域": cred.get("所在区域", ""),
            # 原代办人与办理范围做不可变快照：人员交接/凭据撤回后仍可查询。
            "代办人": cred.get("代办人", ""),
            "原代办人": cred.get("代办人", ""),
            "代办人证件号": cred.get("代办人证件号", ""),
            "经办事项": matter_label,
            "事项编号": str(pick(values, "matter_code") or cred.get("事项编号") or "").strip(),
            "补偿事项": matter_label,
            "关联疫情": str(pick(values, "outbreak_ref") or "").strip(),
            "办理范围": str(pick(values, "scope") or cred.get("授权范围") or "").strip(),
            "授权范围": cred.get("授权范围", ""),
            "签出人": str(pick(values, "acceptor") or pick(values, "operator") or "补偿经办员").strip(),
            "签出日期": today_text(),
            "签出时间": now_text(),
            "状态": "已签出",
            "status": "已签出",
            "pending": False,
            "abnormal": False,
            "关联申请编号": "",
            "受理编号": "",
            "受理记录id": None,
            "history": [],
        }
        add_event(
            row, "签出回执", row["签出人"],
            f"补偿经办按凭据 {cred['凭据编号']} 授权范围签出回执；"
            f"快照原代办人 {row['原代办人']}、办理范围「{row['办理范围']}」",
        )
        self.wf.insert(self.RECEIPT, row)
        return self._ok(f"补偿经办授权回执 {receipt_no} 已按授权范围签出", row, receipt=row)

    def use_receipt(self, ref: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        receipt = self.resolve_receipt(ref)
        if receipt is None:
            return self._fail(f"授权回执 {ref} 不存在", "RECEIPT_NOT_FOUND")
        if receipt.get("状态") == "已注销":
            return self._fail(f"回执 {receipt['回执编号']} 已注销，不能使用", "RECEIPT_REVOKED")
        app_ref = pick(values, "application_no") or values.get("application_id")
        if app_ref:
            app = self.resolve_application(app_ref)
            if app is not None:
                receipt["关联申请编号"] = app.get("申请编号", "")
        receipt["状态"] = "已使用"
        receipt["status"] = "已使用"
        add_event(receipt, "使用回执", str(pick(values, "operator") or receipt.get("签出人") or "补偿经办"),
                  "回执用于补偿受理续办")
        self.wf.update(self.RECEIPT, receipt)
        return self._ok(f"回执 {receipt['回执编号']} 已关联受理使用", receipt, receipt=receipt)

    def cancel_receipt(self, ref: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        receipt = self.resolve_receipt(ref)
        if receipt is None:
            return self._fail(f"授权回执 {ref} 不存在", "RECEIPT_NOT_FOUND")
        receipt["状态"] = "已注销"
        receipt["status"] = "已注销"
        add_event(receipt, "注销回执", str(pick(values, "operator") or "补偿经办"),
                  str(pick(values, "revoke_reason") or "注销授权回执"))
        self.wf.update(self.RECEIPT, receipt)
        return self._ok(f"回执 {receipt['回执编号']} 已注销（历史记录保留）", receipt, receipt=receipt)

    # ── 补偿代办申请：提交资料 / 送审（含暂扣闸门） ───────────────────────

    def _normalize_materials(self, raw: Any) -> tuple[str, list[str]]:
        if raw in (None, ""):
            return "", []
        if isinstance(raw, (list, tuple)):
            items = [str(item).strip() for item in raw if str(item).strip()]
            return "；".join(items), items
        text = str(raw).strip()
        items = [part.strip() for part in re.split(r"[;；\n]+", text) if part.strip()]
        return text, items

    def submit_application(self, values: dict[str, Any]) -> dict[str, Any]:
        farm_id = str(pick(values, "farm_id") or "").strip()
        agent = str(pick(values, "agent") or "").strip()
        matter_text = str(
            pick(values, "compensation") or pick(values, "matter") or pick(values, "matter_code")
            or pick(values, "outbreak_ref") or ""
        ).strip()
        missing = [
            name for name, value in (("场户编号", farm_id), ("代办人", agent),
                                     ("补偿事项/经办事项", matter_text)) if not value
        ]
        if missing:
            return self._fail(f"提交代办申请缺少必填字段：{'、'.join(missing)}", "MISSING_FIELDS",
                              missing=missing)

        farm = self.find_farm(farm_id)
        farm_name = str(pick(values, "farm_name") or (farm or {}).get("场户名称") or farm_id).strip()

        cred = None
        cred_ref = pick(values, "credential_no") or values.get("credential_id") or values.get("凭据编号")
        if cred_ref:
            cred = self.resolve_credential(cred_ref)
            if cred is None:
                return self._fail(f"代办凭据 {cred_ref} 不存在，无法提交代办申请", "CREDENTIAL_NOT_FOUND")
            if norm_text(cred.get("场户编号")) != norm_text(farm_id):
                return self._fail(
                    f"凭据属于场户 {cred.get('场户编号')}（{cred.get('场户名称')}），"
                    f"不能为场户 {farm_id}（{farm_name}）提交申请；同名场户授权互不通用",
                    "FARM_SCOPE_MISMATCH",
                )
            target = {k: values.get(k) for k in MATTER_FIELDS if values.get(k) not in (None, "")}
            if not scope_covers(cred, target or {"经办事项": matter_text}):
                return self._fail(
                    f"申请事项「{matter_text}」超出凭据「{cred.get('经办事项')}」授权范围",
                    "MATTER_SCOPE_MISMATCH",
                )
            if cred.get("状态") != "有效":
                return self._fail(f"凭据 {cred.get('凭据编号')} 已{cred.get('状态')}，不能提交新申请",
                                  "CREDENTIAL_REVOKED")

        receipt = None
        receipt_ref = pick(values, "receipt_no") or values.get("receipt_id") or values.get("回执编号")
        if receipt_ref:
            receipt = self.resolve_receipt(receipt_ref)
            if receipt is None:
                return self._fail(f"授权回执 {receipt_ref} 不存在", "RECEIPT_NOT_FOUND")
            if norm_text(receipt.get("场户编号")) != norm_text(farm_id):
                return self._fail("回执场户编号与申请场户编号不一致，拒绝受理关联", "FARM_SCOPE_MISMATCH")
            target = {k: values.get(k) for k in MATTER_FIELDS if values.get(k) not in (None, "")}
            if not scope_covers(receipt, target or {"经办事项": matter_text}):
                return self._fail("申请事项与授权回执办理范围不一致", "MATTER_SCOPE_MISMATCH")

        materials_text, materials_list = self._normalize_materials(pick(values, "materials"))
        app_no = str(pick(values, "application_no") or self._new_code("SQ", self.APPLICATION)).strip()
        if self.resolve_application(app_no):
            return self._fail(f"申请编号 {app_no} 已存在", "APPLICATION_DUPLICATE")

        desk = str(pick(values, "desk") or self.derive_desk(farm_id)).strip()
        row: dict[str, Any] = {
            "申请编号": app_no,
            "事项编号": str(pick(values, "matter_code") or (cred or {}).get("事项编号") or "").strip(),
            "补偿事项": matter_text,
            "经办事项": str(pick(values, "matter") or (cred or {}).get("经办事项") or matter_text).strip(),
            "关联疫情": str(pick(values, "outbreak_ref") or "").strip(),
            "场户编号": farm_id,
            "场户名称": farm_name,
            "所在区域": (farm or {}).get("所在区域", ""),
            "代办人": agent,
            "凭据编号": (cred or {}).get("凭据编号", str(cred_ref or "")),
            "凭据状态": (cred or {}).get("状态", ""),
            "回执编号": (receipt or {}).get("回执编号", str(receipt_ref or "")),
            "提交资料": materials_text,
            "材料清单": materials_list,
            "资料份数": len(materials_list) or (1 if materials_text else 0),
            "提交人": str(pick(values, "submitter") or agent).strip(),
            "提交时间": now_text(),
            "受理席": desk,
            "状态": "已提交",
            "status": "已提交",
            "pending": True,
            "abnormal": False,
            "送审响应状态": "未送审",
            "受理记录id": None,
            "受理编号": "",
            "重复处理": "",
            "canonical_acceptance_id": None,
            "history": [],
        }
        add_event(row, "提交资料", row["提交人"],
                  f"代办人 {agent} 提交 {row['资料份数']} 份资料；凭据 {row['凭据编号'] or '无'}；"
                  f"目标受理席 {desk}")
        self.wf.insert(self.APPLICATION, row)
        return self._ok(f"代办申请 {app_no} 已提交资料（{farm_name} / {agent}），可点击送审", row,
                        application=row)

    def submit_review(self, ref: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        app = self.resolve_application(ref)
        if app is None:
            return self._fail(f"代办申请 {ref} 不存在", "APPLICATION_NOT_FOUND")
        if app.get("状态") in ("已受理", "办理中", "已归档"):
            return self._ok(f"申请 {app['申请编号']} 已形成有效受理，无需重复送审", app,
                            application=app, already_accepted=True)

        if app.get("状态") != "送审中":
            app["状态"] = "送审中"
            app["status"] = "送审中"
            app["送审时间"] = now_text()
            app["pending"] = True
            add_event(app, "点击送审", app.get("代办人", ""), "代办人已点送审，补偿席尚未签出回执")
        # 先把“已点送审”落库：即使响应被闸门暂扣，原页面回查也应看到送审中。
        self.wf.update(self.APPLICATION, app)

        tokens = [str(app.get("id", "")), str(app.get("申请编号", "")), str(app.get("cluster_key", ""))]
        timeout_raw = values.get("hold_timeout")
        try:
            timeout = float(timeout_raw) if timeout_raw not in (None, "") else None
        except (TypeError, ValueError):
            timeout = None
        gate_result = self.gates.wait_for_tokens(tokens, timeout)

        held = False
        if gate_result["matched"]:
            held = True
            app["送审响应状态"] = "已放行" if gate_result["released"] else "等待超时自动放行"
            add_event(
                app, "送审响应", "系统",
                f"送审响应经暂扣闸门（{gate_result['key']}）后"
                f"{'放行' if gate_result['released'] else '超时放行'}",
            )
        elif values.get("hold") or values.get("hold_response") or values.get("暂扣"):
            # 顺序式测试也可以显式把送审响应置为暂扣，稍后用 release 类动作推进。
            held = True
            app["送审响应状态"] = "暂扣"
            add_event(app, "送审响应暂扣", "系统", "按演练设置暂扣本次送审响应，等待换人/重提场景推进")
        else:
            app["送审响应状态"] = "已送达"
            add_event(app, "送审送达", "系统", "送审请求已送达补偿受理席，等待核验授权并签出回执")
        self.wf.update(self.APPLICATION, app)
        return self._ok(
            f"申请 {app['申请编号']} 已送审（响应状态：{app['送审响应状态']}）",
            app, application=app, held=held, gate=gate_result,
        )

    def arm_hold(self, values: dict[str, Any]) -> dict[str, Any]:
        key = str(values.get("key") or values.get("hold_id") or f"hold-{uuid.uuid4().hex[:8]}")
        tokens: list[str] = []
        app_ref = values.get("application_id") or values.get("申请编号")
        if app_ref:
            app = self.resolve_application(app_ref)
            if app:
                tokens.extend([str(app.get("id")), app.get("申请编号", ""), app.get("cluster_key", "")])
                key = str(values.get("key") or f"hold-app-{app['id']}")
        if values.get("matter_key"):
            tokens.append(str(values["matter_key"]))
        tokens.extend(str(t) for t in (values.get("tokens") or []) if t)
        try:
            timeout = float(values.get("timeout") or os.environ.get("PROXY_HOLD_WAIT_TIMEOUT", "25"))
        except (TypeError, ValueError):
            timeout = 25.0
        self.gates.arm(key, tokens, timeout=timeout, reason=str(values.get("reason") or "场景暂扣"))
        return self._ok(f"送审暂扣闸门 {key} 已布防", {"key": key, "tokens": tokens, "timeout": timeout},
                        hold={"key": key, "tokens": tokens, "timeout": timeout})

    def release_hold(self, values: dict[str, Any]) -> dict[str, Any]:
        released = self.gates.release(
            key=values.get("key") or values.get("hold_id"),
            application_id=values.get("application_id") or values.get("申请编号"),
            matter_key=values.get("matter_key") or values.get("cluster_key"),
        )
        return self._ok(f"已放行闸门：{('、'.join(released) if released else '无匹配闸门')}",
                        {"released": released}, released=released)

    # ── 受理记录：唯一有效受理 / 切换 / 续办 / 回查路由 ───────────────────

    def _cluster(self, app: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        farm_key = norm_text(app.get("场户编号"))
        apps = [
            row for row in self.wf.list_rows(self.APPLICATION)
            if norm_text(row.get("场户编号")) == farm_key and same_matter(row, app)
        ]
        accs = [
            row for row in self.wf.list_rows(self.ACCEPTANCE)
            if norm_text(row.get("场户编号")) == farm_key and same_matter(row, app)
        ]
        return apps, accs

    def _find_receipt_for_app(self, app: dict[str, Any], values: dict[str, Any] | None = None
                              ) -> dict[str, Any] | None:
        values = values or {}
        ref = pick(values, "receipt_no") or values.get("receipt_id") or values.get("回执编号")
        if ref:
            receipt = self.resolve_receipt(ref)
            if receipt is not None:
                return receipt
        if app.get("回执编号"):
            receipt = self.resolve_receipt(app["回执编号"])
            if receipt is not None:
                return receipt
        for receipt in self.wf.list_rows(self.RECEIPT):
            if receipt.get("凭据编号") and receipt.get("凭据编号") == app.get("凭据编号"):
                if norm_text(receipt.get("场户编号")) == norm_text(app.get("场户编号")) and \
                        same_matter(receipt, app):
                    return receipt
        # 同事项最近签出的回执
        candidates = [
            r for r in self.wf.list_rows(self.RECEIPT)
            if norm_text(r.get("场户编号")) == norm_text(app.get("场户编号")) and same_matter(r, app)
        ]
        return sorted(candidates, key=lambda r: int(r.get("id", 0)), reverse=True)[0] if candidates else None

    def _build_acceptance(self, earliest: dict[str, Any], current: dict[str, Any],
                          receipt: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
        desk = str(pick(values, "desk") or current.get("受理席") or self.derive_desk(current.get("场户编号"))).strip()
        acceptor = str(pick(values, "acceptor") or receipt.get("签出人") or "补偿经办员").strip()
        acc_no = str(pick(values, "acceptance_no") or self._new_code("SL", self.ACCEPTANCE)).strip()
        row: dict[str, Any] = {
            "受理编号": acc_no,
            "事项编号": current.get("事项编号") or receipt.get("事项编号") or "",
            "补偿事项": current.get("补偿事项") or receipt.get("补偿事项") or current.get("经办事项", ""),
            "关联疫情": current.get("关联疫情") or receipt.get("关联疫情") or "",
            "场户编号": current["场户编号"],
            "场户名称": current.get("场户名称") or receipt.get("场户名称", ""),
            "所在区域": current.get("所在区域") or receipt.get("所在区域", ""),
            # 原始申请与原代办人永久留痕（负责人交接不改写）。
            "原始申请编号": earliest.get("申请编号", ""),
            "原始申请id": earliest.get("id"),
            "原代办人": earliest.get("代办人", ""),
            "原凭据编号": earliest.get("凭据编号", ""),
            "当前申请编号": current.get("申请编号", ""),
            "当前申请id": current.get("id"),
            "当前代办人": current.get("代办人", ""),
            "凭据编号": receipt.get("凭据编号") or current.get("凭据编号", ""),
            "回执编号": receipt.get("回执编号", ""),
            "办理范围": receipt.get("办理范围") or receipt.get("授权范围", ""),
            "受理席": desk,
            "受理席编码": "BC-COMP-DESK",
            "受理人": acceptor,
            "受理时间": now_text(),
            "状态": "已受理",
            "status": "已受理",
            "pending": False,
            "abnormal": False,
            "有效受理": True,
            "is_canonical": True,
            "compensation_fund_id": None,
            "history": [],
        }
        add_event(
            row, "受理", acceptor,
            f"据授权回执 {row['回执编号']} 受理；原始申请 {row['原始申请编号']}（原代办人 {row['原代办人']}），"
            f"当前授权关联申请 {row['当前申请编号']}（代办人 {row['当前代办人']}）；受理席 {desk}",
        )
        self.wf.insert(self.ACCEPTANCE, row)
        return row

    def _resolve_cluster_locked(self, target_app: dict[str, Any], values: dict[str, Any],
                                receipt: dict[str, Any]) -> dict[str, Any]:
        apps, accs = self._cluster(target_app)
        apps = sorted(apps, key=lambda a: int(a.get("id", 0)))
        earliest = apps[0] if apps else target_app

        active_accs = [a for a in accs if a.get("状态") in ACTIVE_ACCEPTANCE_STATUS
                       and a.get("有效受理", True)]
        canonical = sorted(active_accs, key=lambda a: int(a.get("id", 0)))[0] if active_accs else None

        if canonical is None:
            canonical = self._build_acceptance(earliest, target_app, receipt, values)
        else:
            # 已存在唯一受理：把本次授权关联切换上去，但原始代办人保持最早记录。
            canonical["当前申请编号"] = target_app.get("申请编号", "")
            canonical["当前申请id"] = target_app.get("id")
            canonical["当前代办人"] = target_app.get("代办人", "")
            canonical["凭据编号"] = receipt.get("凭据编号") or target_app.get("凭据编号", "")
            canonical["回执编号"] = receipt.get("回执编号", "")
            canonical["办理范围"] = receipt.get("办理范围") or canonical.get("办理范围", "")
            canonical["受理人"] = str(pick(values, "acceptor") or canonical.get("受理人") or "补偿经办员")
            canonical["受理席"] = str(pick(values, "desk") or canonical.get("受理席") or target_app.get("受理席", ""))
            canonical["有效受理"] = True
            canonical["is_canonical"] = True
            if not canonical.get("原始代办人"):
                canonical["原始申请编号"] = earliest.get("申请编号", "")
                canonical["原代办人"] = earliest.get("代办人", "")
                canonical["原凭据编号"] = earliest.get("凭据编号", "")
            add_event(canonical, "切换授权关联", canonical["受理人"],
                      f"补偿经办切换到授权 {canonical['回执编号']} 关联的受理记录继续办理；"
                      f"原代办人 {canonical['原代办人']} 保留")
            self.wf.update(self.ACCEPTANCE, canonical)

        # 回执标记使用并回链
        receipt["状态"] = "已使用"
        receipt["status"] = "已使用"
        receipt["关联申请编号"] = target_app.get("申请编号", "")
        receipt["受理编号"] = canonical.get("受理编号", "")
        receipt["受理记录id"] = canonical.get("id")
        self.wf.update(self.RECEIPT, receipt)

        # 目标申请进入已受理并回链
        target_app["状态"] = "已受理"
        target_app["status"] = "已受理"
        target_app["pending"] = False
        target_app["受理记录id"] = canonical["id"]
        target_app["受理编号"] = canonical["受理编号"]
        target_app["受理人"] = canonical["受理人"]
        target_app["受理时间"] = now_text()
        add_event(target_app, "受理", canonical["受理人"],
                  f"据回执 {receipt['回执编号']} 形成有效受理 {canonical['受理编号']}")
        self.wf.update(self.APPLICATION, target_app)

        # 同事项其他申请：保留记录与原代办，统一并案到唯一受理，不形成第二有效受理。
        duplicate_briefs: list[dict[str, Any]] = []
        for other in apps:
            if int(other.get("id", -1)) == int(target_app["id"]):
                continue
            other["受理记录id"] = canonical["id"]
            other["受理编号"] = canonical["受理编号"]
            other["canonical_acceptance_id"] = canonical["id"]
            if other.get("状态") not in ("已受理", "办理中", "已归档"):
                other["状态"] = MERGED_APP_STATUS
                other["status"] = MERGED_APP_STATUS
                other["pending"] = False
                other["重复处理"] = (
                    f"同一补偿事项已由受理 {canonical['受理编号']} 有效受理；"
                    "本笔在途申请并案保留，可从原页面回查继续或送回受理席，不重复形成受理"
                )
                add_event(other, "并案保留", canonical["受理人"], other["重复处理"])
            self.wf.update(self.APPLICATION, other)
            duplicate_briefs.append({
                "申请编号": other.get("申请编号"),
                "代办人": other.get("代办人"),
                "凭据编号": other.get("凭据编号"),
                "状态": other.get("状态"),
                "受理编号": canonical["受理编号"],
                "原代办人": other.get("代办人"),
            })

        # 兜底：若历史上产生过第二个有效受理，撤销多余受理，只留授权关联的一条。
        for other_acc in accs:
            if int(other_acc.get("id", -1)) == int(canonical["id"]):
                continue
            if other_acc.get("状态") in ACTIVE_ACCEPTANCE_STATUS and other_acc.get("有效受理", True):
                other_acc["状态"] = "已撤销"
                other_acc["status"] = "已撤销"
                other_acc["有效受理"] = False
                other_acc["撤销原因"] = (
                    f"同一补偿事项存在两位代办的受理，按规则仅保留 {canonical['受理编号']} "
                    "（授权关联）为唯一有效受理"
                )
                add_event(other_acc, "撤销重复受理", canonical.get("受理人", "补偿经办"),
                          other_acc["撤销原因"])
                self.wf.update(self.ACCEPTANCE, other_acc)

        return {"acceptance": canonical, "applications": apps, "duplicates": duplicate_briefs}

    def accept_application(self, ref: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        with self.lock:
            app = self.resolve_application(ref)
            if app is None:
                return self._fail(f"代办申请 {ref} 不存在", "APPLICATION_NOT_FOUND")
            receipt = self._find_receipt_for_app(app, values)
            if receipt is None:
                return self._fail(
                    "补偿档案登记/受理续办须先核验场户代办凭据，并按授权范围签出补偿经办授权回执",
                    "RECEIPT_REQUIRED",
                    application=app,
                )
            if norm_text(receipt.get("场户编号")) != norm_text(app.get("场户编号")) or \
                    not same_matter(receipt, app):
                return self._fail("授权回执与申请的场户编号/经办事项不匹配，拒绝受理", "SCOPE_MISMATCH")
            resolved = self._resolve_cluster_locked(app, values, receipt)
            return self._ok(
                f"补偿受理 {resolved['acceptance']['受理编号']} 已生效：同一事项仅一个有效受理，"
                f"原始代办人 {resolved['acceptance']['原代办人']} 已留痕",
                resolved["acceptance"],
                acceptance=resolved["acceptance"],
                application=app,
                duplicates=resolved["duplicates"],
            )

    def switch_authorization(self, values: dict[str, Any]) -> dict[str, Any]:
        """补偿经办切换到某个授权（凭据/回执/申请/受理）关联的受理记录继续办理。"""
        with self.lock:
            target_app: dict[str, Any] | None = None
            receipt: dict[str, Any] | None = None

            receipt_ref = pick(values, "receipt_no") or values.get("receipt_id") or values.get("回执编号")
            if receipt_ref:
                receipt = self.resolve_receipt(receipt_ref)
                if receipt is None:
                    return self._fail(f"授权回执 {receipt_ref} 不存在", "RECEIPT_NOT_FOUND")
                app_ref = values.get("application_id") or values.get("申请编号") or receipt.get("关联申请编号")
                if app_ref:
                    target_app = self.resolve_application(app_ref)
                if target_app is None and receipt.get("凭据编号"):
                    candidates = [
                        a for a in self.wf.list_rows(self.APPLICATION)
                        if a.get("凭据编号") == receipt.get("凭据编号")
                        and norm_text(a.get("场户编号")) == norm_text(receipt.get("场户编号"))
                        and same_matter(a, receipt)
                    ]
                    target_app = sorted(candidates, key=lambda a: int(a.get("id", 0)), reverse=True)[0] \
                        if candidates else None

            cred_ref = pick(values, "credential_no") or values.get("credential_id") or values.get("凭据编号")
            if target_app is None and cred_ref:
                cred = self.resolve_credential(cred_ref)
                if cred is None:
                    return self._fail(f"代办凭据 {cred_ref} 不存在", "CREDENTIAL_NOT_FOUND")
                app_ref = values.get("application_id") or values.get("申请编号")
                if app_ref:
                    target_app = self.resolve_application(app_ref)
                if target_app is None:
                    candidates = [
                        a for a in self.wf.list_rows(self.APPLICATION)
                        if a.get("凭据编号") == cred.get("凭据编号")
                    ]
                    target_app = sorted(candidates, key=lambda a: int(a.get("id", 0)), reverse=True)[0] \
                        if candidates else None
                if receipt is None:
                    receipt = self._find_receipt_for_app(target_app or {"场户编号": cred.get("场户编号")},
                                                         {"receipt_no": ""}) if target_app else None
                    if receipt is None and cred.get("状态") == "有效":
                        # 办理补偿时按授权范围当场签出回执。
                        signed = self.sign_receipt({
                            "凭据编号": cred.get("凭据编号"),
                            "场户编号": cred.get("场户编号"),
                            "事项编号": values.get("matter_code") or cred.get("事项编号"),
                            "补偿事项": values.get("补偿事项") or cred.get("经办事项"),
                            "受理人": pick(values, "acceptor") or pick(values, "operator"),
                        })
                        if signed.get("ok"):
                            receipt = signed["receipt"]

            app_ref = values.get("application_id") or values.get("申请编号")
            if target_app is None and app_ref:
                target_app = self.resolve_application(app_ref)

            acc_ref = values.get("acceptance_id") or values.get("受理编号") or pick(values, "acceptance_no")
            if target_app is None and acc_ref:
                acc = self.resolve_acceptance(acc_ref)
                if acc is not None:
                    target_app = self.resolve_application(acc.get("当前申请编号")) or \
                        self.resolve_application(acc.get("原始申请编号"))
                    receipt = self.resolve_receipt(acc.get("回执编号")) or receipt

            if target_app is None and receipt is not None:
                # 只有回执（例如补偿档案登记直接凭回执办理）时，据回执补建申请再受理。
                target_app = self._application_from_receipt(receipt, values)

            if target_app is None:
                return self._fail(
                    "未能根据所给授权定位关联的补偿受理记录（需提供回执编号/凭据编号/申请编号/受理编号）",
                    "ANCHOR_NOT_FOUND",
                )
            if receipt is None:
                receipt = self._find_receipt_for_app(target_app, values)
            if receipt is None:
                return self._fail(
                    "该授权关联申请尚无可用于受理的补偿经办授权回执，请先按授权范围签出回执",
                    "RECEIPT_REQUIRED", application=target_app,
                    routing={"受理席": target_app.get("受理席"), "动作": "签出回执后再切换受理"},
                )
            if norm_text(receipt.get("场户编号")) != norm_text(target_app.get("场户编号")) or \
                    not same_matter(receipt, target_app):
                return self._fail("授权与受理记录的场户/事项不匹配，已阻止切换", "SCOPE_MISMATCH")

            resolved = self._resolve_cluster_locked(target_app, values, receipt)
            apps, accs = self._cluster(target_app)
            return self._ok(
                f"补偿经办已切换到授权 {receipt['回执编号']} 关联的受理记录 "
                f"{resolved['acceptance']['受理编号']} 继续办理；同事项仅一个受理有效",
                resolved["acceptance"],
                acceptance=resolved["acceptance"],
                application=target_app,
                duplicates=resolved["duplicates"],
                cluster={
                    "场户编号": target_app.get("场户编号"),
                    "事项": target_app.get("补偿事项") or target_app.get("经办事项"),
                    "applications": [
                        {k: a.get(k) for k in ("id", "申请编号", "代办人", "凭据编号", "回执编号",
                                               "状态", "送审响应状态", "受理编号")}
                        for a in sorted(apps, key=lambda a: int(a.get("id", 0)))
                    ],
                    "acceptances": [
                        {k: a.get(k) for k in ("id", "受理编号", "原代办人", "当前代办人", "回执编号",
                                               "状态", "有效受理", "is_canonical")}
                        for a in sorted(accs, key=lambda a: int(a.get("id", 0)))
                    ],
                },
            )

    def continue_application(self, ref: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        app = self.resolve_application(ref)
        if app is None:
            return self._fail(f"代办申请 {ref} 不存在", "APPLICATION_NOT_FOUND")
        acc = None
        if app.get("受理记录id"):
            acc = self.wf.get_row(self.ACCEPTANCE, int(app["受理记录id"]))
        if acc is None:
            _, accs = self._cluster(app)
            active = [a for a in accs if a.get("状态") in ACTIVE_ACCEPTANCE_STATUS]
            acc = sorted(active, key=lambda a: int(a.get("id", 0)))[0] if active else None
        if acc is None:
            # 原页面回查但尚无受理：尝试凭回执受理，否则给出正确受理席路由。
            accepted = self.accept_application(app["id"], values)
            if accepted.get("ok"):
                acc = accepted["acceptance"]
            else:
                return self._ok(
                    f"申请 {app['申请编号']} 可回查，当前需送回 {app.get('受理席')} 办理："
                    f"{accepted.get('message')}",
                    app, application=app,
                    routing={"受理席": app.get("受理席"), "下一步": "送回受理席并核验授权回执"},
                    continued=False,
                )
        return self._continue_acceptance(acc, values, source_app=app)

    def route_application(self, ref: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        app = self.resolve_application(ref)
        if app is None:
            return self._fail(f"代办申请 {ref} 不存在", "APPLICATION_NOT_FOUND")
        desk = str(pick(values, "desk") or self.derive_desk(app.get("场户编号"))).strip()
        app["受理席"] = desk
        if app.get("状态") not in ("已受理", "办理中", "已归档"):
            app["状态"] = "已送回受理席"
            app["status"] = "已送回受理席"
        add_event(app, "送回受理席", str(pick(values, "operator") or "补偿经办"),
                  f"从原页面回查申请，送回正确受理席：{desk}")
        self.wf.update(self.APPLICATION, app)
        acc = None
        if app.get("受理记录id"):
            acc = self.wf.get_row(self.ACCEPTANCE, int(app["受理记录id"]))
        return self._ok(
            f"申请 {app['申请编号']} 已送回 {desk}，可在该受理席继续办理",
            app, application=app,
            routing={"受理席": desk, "受理席编码": "BC-COMP-DESK",
                     "受理编号": app.get("受理编号", ""), "目标受理记录": acc},
        )

    def continue_acceptance(self, ref: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        acc = self.resolve_acceptance(ref)
        if acc is None:
            return self._fail(f"受理记录 {ref} 不存在", "ACCEPTANCE_NOT_FOUND")
        return self._continue_acceptance(acc, values)

    def _continue_acceptance(self, acc: dict[str, Any], values: dict[str, Any],
                             source_app: dict[str, Any] | None = None) -> dict[str, Any]:
        archive = None
        archive_fields = {
            k: values.get(k) for k in (
                "补偿对象", "扑杀数量", "补偿标准", "补偿金额", "经办人", "登记日期", "备注说明",
                "target", "quantity", "standard", "amount", "operator", "archive_date", "remark",
                "关联疫情", "outbreak_ref",
            ) if values.get(k) not in (None, "")
        }
        if values.get("register_archive") or values.get("登记补偿档案") or archive_fields:
            archive = self.register_compensation_archive(acc, values)
            acc["compensation_fund_id"] = archive.get("id")
        if acc.get("状态") == "已受理":
            acc["状态"] = "办理中"
            acc["status"] = "办理中"
        add_event(
            acc, "受理续办", str(pick(values, "acceptor") or acc.get("受理人") or "补偿经办员"),
            f"补偿档案登记据回执 {acc.get('回执编号')} 办理受理续办"
            + (f"，已登记补偿档案 #{archive['id']}" if archive else "，受理记录继续流转"),
        )
        self.wf.update(self.ACCEPTANCE, acc)
        return self._ok(
            f"受理记录 {acc['受理编号']} 已继续办理（状态：{acc['状态']}）"
            + (f"，补偿档案 #{archive['id']} 已登记" if archive else ""),
            acc, acceptance=acc, archive=archive, source_application=source_app,
        )

    # ── 与既有 compensation_fund 模块衔接：据回执登记补偿档案 ─────────────

    def register_compensation_archive(self, acc: dict[str, Any],
                                      values: dict[str, Any] | None = None) -> dict[str, Any]:
        values = values or {}
        farm = self.find_farm(acc.get("场户编号"))
        owner = str((farm or {}).get("负责人") or values.get("负责人") or "").strip()
        farm_name = acc.get("场户名称") or (farm or {}).get("场户名称") or acc.get("场户编号", "")
        target = str(pick(values, "target") or (f"{owner}({farm_name})" if owner else farm_name)).strip()
        remark = str(pick(values, "remark") or (
            f"据补偿经办授权回执 {acc.get('回执编号')} 办理补偿受理续办；"
            f"原代办人 {acc.get('原代办人')}；办理范围：{acc.get('办理范围')}"
        )).strip()
        with store.edit("compensation_fund"):
            rows = store.rows("compensation_fund")
            archive_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            archive = {
                "id": archive_id,
                "status": "待核算",
                "pending": True,
                "abnormal": False,
                "关联疫情": str(pick(values, "outbreak_ref") or acc.get("关联疫情")
                                or f"{farm_name}-{acc.get('补偿事项', '补偿事项')}").strip(),
                "补偿对象": target,
                "扑杀数量": pick(values, "quantity") or "",
                "补偿标准": str(pick(values, "standard") or "").strip(),
                "补偿金额": pick(values, "amount") or "",
                "经办人": str(pick(values, "operator") or acc.get("受理人") or "补偿经办员").strip(),
                "登记日期": str(pick(values, "archive_date") or today_text()).strip(),
                "备注说明": remark,
                # 代办核验链路留痕字段（通用列表不展示但随档案持久化、可查询）。
                "场户编号": acc.get("场户编号", ""),
                "场户名称": farm_name,
                "授权回执编号": acc.get("回执编号", ""),
                "凭据编号": acc.get("凭据编号", ""),
                "受理编号": acc.get("受理编号", ""),
                "受理记录id": acc.get("id"),
                "原代办人": acc.get("原代办人", ""),
                "当前代办人": acc.get("当前代办人", ""),
                "办理范围": acc.get("办理范围", ""),
            }
            rows.append(archive)
        return archive

    def register_archive_from_receipt(self, values: dict[str, Any]) -> dict[str, Any]:
        """补偿档案登记入口：提供回执编号即完成 核验→切换/受理→档案登记。"""
        receipt_ref = pick(values, "receipt_no") or values.get("receipt_id") or values.get("回执编号")
        receipt = self.resolve_receipt(receipt_ref) if receipt_ref else None
        if receipt is None:
            raise BusinessRuleError("补偿档案登记必须提供有效的补偿经办授权回执编号", "RECEIPT_REQUIRED")
        # 找到/建立回执关联的受理记录
        acc = None
        if receipt.get("受理记录id"):
            acc = self.wf.get_row(self.ACCEPTANCE, int(receipt["受理记录id"]))
        if acc is None:
            switch = self.switch_authorization({
                "receipt_no": receipt["回执编号"],
                "register_archive": False,
                **{k: v for k, v in values.items() if k in ("受理人", "acceptor", "受理席", "desk")},
            })
            if not switch.get("ok"):
                raise BusinessRuleError(switch["message"], switch.get("code", "SCOPE_MISMATCH"))
            acc = switch["acceptance"]
        continued = self._continue_acceptance(acc, values)
        if not continued.get("ok"):
            raise BusinessRuleError(continued["message"], continued.get("code", "RULE_REJECTED"))
        return continued["archive"]

    # ── 同名场户对照与演练场景 ───────────────────────────────────────────

    def same_name_check(self, values: dict[str, Any]) -> dict[str, Any]:
        name = str(pick(values, "farm_name") or values.get("场户名称") or "").strip()
        farms: list[dict[str, Any]] = []
        if name:
            for row in store.rows("farm_register"):
                if str(row.get("场户名称", "")).strip() == name:
                    farms.append({k: row.get(k) for k in ("id", "场户编号", "场户名称", "所在区域", "负责人")})
            for row in self.wf.list_rows(self.FARM_DIRECTORY):
                if str(row.get("场户名称", "")).strip() == name:
                    farms.append({k: row.get(k) for k in ("id", "场户编号", "场户名称", "所在区域", "负责人")})
        target_farm = str(pick(values, "farm_id") or "").strip()
        credential = None
        cred_ref = pick(values, "credential_no") or values.get("凭据编号")
        if cred_ref:
            credential = self.resolve_credential(cred_ref)
        rejected: list[dict[str, Any]] = []
        if credential and target_farm:
            check = self.verify_credential({
                "凭据编号": credential.get("凭据编号"),
                "场户编号": target_farm,
                "经办事项": values.get("经办事项") or credential.get("经办事项"),
                "事项编号": values.get("事项编号") or credential.get("事项编号"),
            })
            if not check.get("valid"):
                rejected.append({"凭据编号": credential.get("凭据编号"), "代办人": credential.get("代办人"),
                                 "拒绝原因": check["message"], "code": check.get("code")})
        return self._ok(
            f"同名场户「{name}」共 {len(farms)} 个主体，凭场户编号严格区分"
            + (f"；{len(rejected)} 笔授权对目标场户被拒绝" if rejected else ""),
            {"same_name_farms": farms, "rejected_authorizations": rejected},
            same_name_farms=farms, rejected=rejected,
        )

    def seed_scenario(self) -> dict[str, Any]:
        """创建“同名两个场户 + 负责人交接 + 甲乙两代办”的标准演练数据（幂等）。"""
        fixtures = (
            {"场户编号": "FARM-TM-001", "场户名称": "同兴养殖场", "所在区域": "华东区A县",
             "养殖畜种": "肉鸡", "存栏数量": 3200, "负责人": "周同兴", "登记日期": "2026-08-08",
             "备注说明": "同名对照场景-甲场（负责人交接）"},
            {"场户编号": "FARM-TM-002", "场户名称": "同兴养殖场", "所在区域": "华东区B县",
             "养殖畜种": "肉鸡", "存栏数量": 2600, "负责人": "吴同兴", "登记日期": "2026-08-09",
             "备注说明": "同名对照场景-对照场（拒绝跨场授权）"},
        )
        added_directory: list[str] = []
        existing_dir = {r.get("场户编号") for r in self.wf.list_rows(self.FARM_DIRECTORY)}
        for farm in fixtures:
            if farm["场户编号"] not in existing_dir:
                self.wf.insert(self.FARM_DIRECTORY,
                                dict(farm, status="正常运营", pending=False, abnormal=False, _seed=True))
                added_directory.append(farm["场户编号"])
            # 同步进标准场户登记，便于从场户登记页面签发凭据
            if not any(str(r.get("场户编号")) == farm["场户编号"]
                       for r in store.rows("farm_register")):
                with store.edit("farm_register"):
                    rows = store.rows("farm_register")
                    rows.append({
                        "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
                        "status": "正常运营", "pending": False, "abnormal": False,
                        **farm,
                    })
        return self._ok(
            f"演练场景已就绪：同名场户 FARM-TM-001 / FARM-TM-002"
            f"（新增目录 {added_directory or '已存在'}）",
            {"farms": ["FARM-TM-001", "FARM-TM-002"], "added": added_directory},
            farms=["FARM-TM-001", "FARM-TM-002"],
        )

    def _application_from_receipt(self, receipt: dict[str, Any],
                                  values: dict[str, Any] | None = None) -> dict[str, Any]:
        """只有回执、没有申请记录时，据回执快照补建一笔代办申请以贯通受理。"""
        values = values or {}
        row = {
            "申请编号": str(pick(values, "application_no")
                            or f"SQ-R{receipt.get('id', 0)}-{datetime.now().strftime('%H%M%S')}"),
            "事项编号": receipt.get("事项编号", ""),
            "补偿事项": receipt.get("补偿事项") or receipt.get("经办事项", ""),
            "经办事项": receipt.get("经办事项", ""),
            "关联疫情": receipt.get("关联疫情", ""),
            "场户编号": receipt.get("场户编号", ""),
            "场户名称": receipt.get("场户名称", ""),
            "所在区域": receipt.get("所在区域", ""),
            "代办人": receipt.get("原代办人") or receipt.get("代办人", ""),
            "凭据编号": receipt.get("凭据编号", ""),
            "凭据状态": "有效",
            "回执编号": receipt.get("回执编号", ""),
            "提交资料": "据授权回执补录申请资料",
            "材料清单": ["授权回执"],
            "资料份数": 1,
            "提交人": receipt.get("原代办人", ""),
            "提交时间": now_text(),
            "受理席": receipt.get("受理席") or self.derive_desk(receipt.get("场户编号")),
            "状态": "已提交",
            "status": "已提交",
            "pending": True,
            "abnormal": False,
            "送审响应状态": "已送达",
            "受理记录id": None,
            "受理编号": "",
            "重复处理": "",
            "canonical_acceptance_id": None,
            "history": [],
        }
        add_event(row, "回执补建申请", receipt.get("签出人", "补偿经办"),
                  "补偿档案登记凭回执办理，系统据回执快照补建代办申请并进入受理")
        self.wf.insert(self.APPLICATION, row)
        return row


proxy_flow = ProxyFlow()
