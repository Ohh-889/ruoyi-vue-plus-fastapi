"""装配：本模块几个服务的对象图，**HTTP 和 worker 共用这一份**。

这里是纯函数，参数只有会话，不带任何 FastAPI 的东西。两个入口各自往上包一层：

    api/deps.py            build_x(session) 外面套 Depends(SessionDep)  → 请求级会话
    core/taskqueue/handlers.py   build_x(session) 外面套自己开的会话     → 任务级会话

分出来的理由是这两条路装的是同一张图。以前 `DeliveryService` 的适配器表和模板注册表在两边
各写一遍，`AudienceResolver` 的仓储也是，改一处漏一处就会出现"接口投递走邮件、后台补投不
走"这种只在某一条路上复现的故障。

受众展开接的是 `DeptRepository` 而不是 `DeptService`：只需要"这棵子树有哪些部门 id"，而
`DeptService` 的装配要用到用户模块（部门列表要显示负责人名字），从那边拿会成环。
仓储只要一个会话，没有这个问题。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.mail import get_mailer
from app.modules.dept.repository import DeptRepository
from app.modules.notification.audience import AudienceResolver
from app.modules.notification.channels.mail import MailAdapter
from app.modules.notification.constants import Channel
from app.modules.notification.delivery import DeliveryService
from app.modules.notification.fanout import Fanout
from app.modules.notification.inbox import InboxService
from app.modules.notification.preference import PreferenceService
from app.modules.notification.publish import PublishService
from app.modules.notification.repository import PreferenceRepository
from app.modules.notification.templates import get_registry


def build_audience_resolver(session: AsyncSession) -> AudienceResolver:
    return AudienceResolver(session, DeptRepository(session))


def build_channel_adapters() -> dict[Channel, Any]:
    """P0 只注册邮件。

    短信的适配器接口、载荷类型、注册点全部就位，但不注册 —— 规则里出现 sms 时投递器会把
    那条标成 cancelled 并记 "渠道未启用"，不报错也不占重试额度。P1 打开短信只是在这里加一行，
    HTTP 和 worker 两条路一起生效。
    """
    return {Channel.EMAIL: MailAdapter(get_mailer())}


def build_delivery_service(session: AsyncSession) -> DeliveryService:
    return DeliveryService(session, adapters=build_channel_adapters(), templates=get_registry())


def build_publish_service(session: AsyncSession) -> PublishService:
    return PublishService(session, audience=build_audience_resolver(session))


def build_fanout(session: AsyncSession) -> Fanout:
    """只有 worker 用得着：扇出是后台分块跑的，没有对应的 HTTP 接口。

    仍然摆在这里，因为它和 `build_publish_service` 共用同一个受众展开器 —— 两处各建一个的话，
    "谁该收到这条消息"会出现两套算法。
    """
    return Fanout(
        session,
        audience=build_audience_resolver(session),
        preferences=PreferenceRepository(session),
    )


def build_inbox_service(session: AsyncSession) -> InboxService:
    return InboxService(session)


def build_preference_service(session: AsyncSession) -> PreferenceService:
    return PreferenceService(session)
