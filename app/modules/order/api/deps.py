"""本模块的装配点：把端口接上具体实现。

整个模块里唯一一处 domain 的 Protocol 和 infrastructure 的实现同时出现的地方。
应用层只声明自己要一个 `OrderRepository`，谁来满足它是接口层在请求边界上决定的。

好处在测试里最明显：`app.dependency_overrides[get_order_repository] = ...` 换成内存实现，
接口测试就完全不需要 redis。

放 `api/` 根上而不是 `api/v1/`：装配的是端口和实现，出 v2 也不会出现第二份。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep
from app.modules.order.domain.ports import SerialGenerator
from app.modules.order.domain.repositories import OrderRepository
from app.modules.order.infrastructure.repositories import RedisOrderRepository
from app.modules.order.infrastructure.serials import RedisSerialGenerator


def get_order_repository(redis: RedisDep) -> OrderRepository:
    return RedisOrderRepository(redis)


def get_serial_generator(redis: RedisDep) -> SerialGenerator:
    return RedisSerialGenerator(redis)


OrderRepositoryDep = Annotated[OrderRepository, Depends(get_order_repository)]
SerialGeneratorDep = Annotated[SerialGenerator, Depends(get_serial_generator)]
