"""业务路由汇总：通用资源路由按模块 key 分派到独立业务服务；
候选分类器批量回测拥有独立的对账/验收接口（含批量审核路径别名），
需先于动态资源路由注册。

``ROUTERS`` 保持“路由模块”列表约定，``app.main`` 逐个取 ``module.router``
注册；顺序即路由匹配顺序，回测显式路径必须排在动态资源路径之前。
"""
from __future__ import annotations

from app.routers import backtest, batch_alias, resource

ROUTERS = [backtest, batch_alias, resource]
