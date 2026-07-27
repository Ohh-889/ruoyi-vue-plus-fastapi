"""订单 v1 路由。

接口层只做三件事：解析入参 → 调用例 → 转响应。**这个文件里没有一个 if。**
"订单能不能取消"这种判断一旦出现在这里，后台管理和定时关单就会各写一遍，迟早不一致。

领域异常也不在这里 try/except：`api/errors.py` 登记了映射，异常处理器统一转成 HTTP，
并套上 `{code, msg, data}` 信封。所以这里也没有一个 `R.fail`——只有 `R.ok`。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.response import R
from app.modules.order.api.v1.deps import OrderRepositoryDep, SerialGeneratorDep
from app.modules.order.api.v1.schemas import (
    CancelOrderRequest,
    CreateOrderRequest,
    OrderResponse,
)
from app.modules.order.application import commands, queries

# route_class 不从父路由继承，每个 router 都要自己声明
router = APIRouter(prefix="/orders", tags=["order"], route_class=OperLogRoute)


@router.post("", response_model=R[OrderResponse], status_code=201)
@oper_log("订单管理", business_type=BusinessType.INSERT)
async def create_order(
    body: CreateOrderRequest,
    repo: OrderRepositoryDep,
    serials: SerialGeneratorDep,
) -> R[OrderResponse]:
    view = await commands.place_order(body.to_input(), repo=repo, serials=serials)
    return R.ok(OrderResponse.from_view(view))


@router.post("/{serial}/pay", response_model=R[OrderResponse])
@oper_log("订单管理", business_type=BusinessType.UPDATE)
async def pay_order(serial: str, repo: OrderRepositoryDep) -> R[OrderResponse]:
    view = await commands.pay_order(serial, repo=repo)
    return R.ok(OrderResponse.from_view(view))


@router.post("/{serial}/cancel", response_model=R[OrderResponse])
@oper_log("订单管理", business_type=BusinessType.UPDATE)
async def cancel_order(
    serial: str,
    body: CancelOrderRequest,
    repo: OrderRepositoryDep,
) -> R[OrderResponse]:
    view = await commands.cancel_order(serial, body.reason, repo=repo)
    return R.ok(OrderResponse.from_view(view))


# 查询接口**不标** @oper_log：日志表会被查询撑爆，而且查询没有审计价值（CLAUDE.md 4.1）
@router.get("/{serial}", response_model=R[OrderResponse])
async def get_order(serial: str, repo: OrderRepositoryDep) -> R[OrderResponse]:
    view = await queries.get_order(serial, repo=repo)
    return R.ok(OrderResponse.from_view(view))
