"""装配：把请求级会话喂给 `wiring.py` 里那份对象图。

对象图本身不在这里 —— worker 装的是同一张，两边共用 `notification/wiring.py`，理由写在那个
文件上。这里只负责把 `SessionDep` 接上去，以及给出测试要 override 的那几个函数名。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.notification.delivery import DeliveryService
from app.modules.notification.inbox import InboxService
from app.modules.notification.preference import PreferenceService
from app.modules.notification.publish import PublishService
from app.modules.notification.wiring import (
    build_delivery_service,
    build_inbox_service,
    build_preference_service,
    build_publish_service,
)


def get_inbox_service(session: SessionDep) -> InboxService:
    return build_inbox_service(session)


def get_publish_service(session: SessionDep) -> PublishService:
    return build_publish_service(session)


def get_preference_service(session: SessionDep) -> PreferenceService:
    return build_preference_service(session)


def get_delivery_service(session: SessionDep) -> DeliveryService:
    return build_delivery_service(session)


InboxServiceDep = Annotated[InboxService, Depends(get_inbox_service)]
PreferenceServiceDep = Annotated[PreferenceService, Depends(get_preference_service)]
PublishServiceDep = Annotated[PublishService, Depends(get_publish_service)]
DeliveryServiceDep = Annotated[DeliveryService, Depends(get_delivery_service)]
