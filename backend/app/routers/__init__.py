"""业务路由汇总。

布置分区资料交换有专用领域路由，必须排在通用资源路由之前注册：
通用路由含 /api/{module} 动态段，后注册会抢先匹配 /api/zone_exchange/*。
"""
from __future__ import annotations

from app.routers import resource, zone_exchange

ROUTERS = [zone_exchange, resource]
