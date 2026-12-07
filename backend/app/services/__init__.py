"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.farm_register import FarmRegisterService
from app.services.vaccine_manage import VaccineManageService
from app.services.immunity_record import ImmunityRecordService
from app.services.antibody_test import AntibodyTestService
from app.services.outbreak_report import OutbreakReportService
from app.services.cull_disposal import CullDisposalService
from app.services.epidemic_zone import EpidemicZoneService
from app.services.quarantine_check import QuarantineCheckService
from app.services.disinfect_work import DisinfectWorkService
from app.services.monitor_survey import MonitorSurveyService
from app.services.emergency_supply import EmergencySupplyService
from app.services.personnel_train import PersonnelTrainService
from app.services.lab_accredit import LabAccreditService
from app.services.data_reporting import DataReportingService
from app.services.cross_border import CrossBorderService
from app.services.compensation_fund import CompensationFundService
from app.services.risk_assessment import RiskAssessmentService
from app.services.annual_summary import AnnualSummaryService
from app.services.proxy_credential import ProxyCredentialService
from app.services.compensation_auth_receipt import CompensationAuthReceiptService
from app.services.compensation_application import CompensationApplicationService
from app.services.compensation_acceptance import CompensationAcceptanceService

SERVICES: dict[str, BaseModuleService] = {
    "farm_register": FarmRegisterService(),
    "vaccine_manage": VaccineManageService(),
    "immunity_record": ImmunityRecordService(),
    "antibody_test": AntibodyTestService(),
    "outbreak_report": OutbreakReportService(),
    "cull_disposal": CullDisposalService(),
    "epidemic_zone": EpidemicZoneService(),
    "quarantine_check": QuarantineCheckService(),
    "disinfect_work": DisinfectWorkService(),
    "monitor_survey": MonitorSurveyService(),
    "emergency_supply": EmergencySupplyService(),
    "personnel_train": PersonnelTrainService(),
    "lab_accredit": LabAccreditService(),
    "data_reporting": DataReportingService(),
    "cross_border": CrossBorderService(),
    "compensation_fund": CompensationFundService(),
    "risk_assessment": RiskAssessmentService(),
    "annual_summary": AnnualSummaryService(),
    # 补偿代办核验专项新增模块
    "proxy_credential": ProxyCredentialService(),
    "compensation_auth_receipt": CompensationAuthReceiptService(),
    "compensation_application": CompensationApplicationService(),
    "compensation_acceptance": CompensationAcceptanceService(),
}

# 同一领域对象可能被测试/前端以不同 key 访问，统一映射到同一服务实例。
_ALIAS_GROUPS: list[tuple[BaseModuleService, list[str]]] = [
    (SERVICES["proxy_credential"], [
        "proxy_credentials", "proxy_certificate", "proxy_certificates",
        "farm_proxy", "farm_proxy_credential", "farm_agent", "farm_agency",
        "agency_credential", "agency_credentials", "agent_credential",
        "agent_credentials", "entrust_credential", "proxy_voucher",
        "daiban_credential", "farm_proxy_certificate",
        "场户代办凭据", "代办凭据", "代办凭证",
    ]),
    (SERVICES["compensation_auth_receipt"], [
        "compensation_auth_receipts", "compensation_receipt", "compensation_receipts",
        "auth_receipt", "auth_receipts", "authorization_receipt", "authorization_receipts",
        "compensation_authorization", "compensation_proxy_receipt", "proxy_receipt",
        "proxy_receipts", "commission_receipt",
        "补偿经办授权回执", "授权回执", "经办授权回执", "补偿授权回执",
    ]),
    (SERVICES["compensation_application"], [
        "compensation_applications", "proxy_application", "proxy_applications",
        "compensation_proxy_application", "proxy_apply", "compensation_apply",
        "agency_application", "agent_application", "daiban_application",
        "补偿代办申请", "代办申请", "补偿申请", "代办申请记录",
    ]),
    (SERVICES["compensation_acceptance"], [
        "compensation_acceptances", "acceptance_record", "acceptance_records",
        "compensation_case", "compensation_cases", "proxy_acceptance",
        "受理记录", "补偿受理记录", "补偿受理", "受理档案",
    ]),
]

ALIAS_SERVICES: dict[str, BaseModuleService] = {}
for _service, _aliases in _ALIAS_GROUPS:
    for _alias in _aliases:
        ALIAS_SERVICES[_alias] = _service


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module) or ALIAS_SERVICES.get(module)
