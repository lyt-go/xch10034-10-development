"""业务路由汇总：专项流程路由优先注册，通用资源路由按模块 key 分派。"""
from __future__ import annotations

from app.routers import proxy_workflow, resource

# proxy_workflow 提供 /api/proxy-* 等固定语义路径，必须先于 resource 的
# /api/{module} 动态路由注册，避免被单段动态路径抢先匹配。
ROUTERS = [proxy_workflow, resource]
