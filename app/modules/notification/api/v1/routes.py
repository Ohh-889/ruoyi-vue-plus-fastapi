"""通知模块 v1 路由。

分两组：`/notification/*` 是收件人自己的收件箱，`/notification/msg/*` 是管理端。

# 一条红线

收件箱四张表不带 tenant_id（见 models.py），`user_id` 这道闸是唯一的越权防线。所以
**任何接口签名里都不许出现 user_id 参数**，一律从 `CurrentUserDep` 取。要看别人的收件箱
没有这个功能；要统计就按 msg_id 聚合。

# 权限

管理端接口挂的是 `SuperAdminDep`，**本模块是唯一还这样的**：其余模块的码都是从 RuoYi 的
`@SaCheckPermission` 逐条抄过来的，而这个模块 RuoYi 没有，码得自己定，还要同时在
`sys_menu` 里种出对应的菜单和按钮行，否则配得出角色也点不动。这件事单独做。

# 固定路径要声明在 `/{msg_id}` 之前

FastAPI 按声明顺序匹配，反过来的话 `sync`、`counts` 会被当成 msg_id 传进去，然后一律 422。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.dependencies import CurrentUserDep, SuperAdminDep
from app.modules.notification.api.deps import (
    InboxServiceDep,
    PreferenceServiceDep,
    PublishServiceDep,
)
from app.modules.notification.api.v1.schemas import (
    AudiencePreviewResponse,
    CatalogEntryResponse,
    CountsResponse,
    InboxItemResponse,
    InboxListQuery,
    MsgIdsRequest,
    MsgListQuery,
    MsgResponse,
    MsgRevisionResponse,
    MsgSaveRequest,
    MsgStatsResponse,
    PreferenceResponse,
    PreferenceUpdateRequest,
    PublishRequest,
    ReviseRequest,
    RevokeImpactResponse,
    RevokeRequest,
    SyncQuery,
    SyncResponse,
)
from app.modules.notification.api.v1.schemas.inbox import (
    InboxDetailResponse,
    WriteResultResponse,
)

router = APIRouter(prefix="/notification", tags=["notification"], route_class=OperLogRoute)

MsgIdPath = Annotated[int, Path(gt=0, description="消息ID")]


# ==================== 收件箱（当前登录用户自己的） ====================


@router.get("/sync", response_model=R[SyncResponse], summary="增量对账")
async def sync(
    query: Annotated[SyncQuery, Query()],
    user: CurrentUserDep,
    service: InboxServiceDep,
) -> R[SyncResponse]:
    """增量拉取变更。

    一个接口同时解决：重复推送（changeSeq <= 游标直接丢）、断线补齐、多设备已读同步、
    未读数漂移（每次返回权威值）、落后太多（truncated 全量重载）。

    客户端把返回的 inboxCursor 存下来，下次带上。**不要自己算游标** —— 服务端返回的值
    保证不会跳过任何行。
    """
    view = await service.sync(user.user_id, user.tenant_id, inbox=query.inbox, bcast=query.bcast)
    return R.ok(SyncResponse.from_view(view))


@router.get("/counts", response_model=R[CountsResponse], summary="未读数与待处理数")
async def counts(user: CurrentUserDep, service: InboxServiceDep) -> R[CountsResponse]:
    """徽标显示 unreadThreads（会话数），分组头显示 unread（行数）。"""
    return R.ok(CountsResponse.from_view(await service.counts(user.user_id)))


@router.get("/list", response_model=R[Page[InboxItemResponse]], summary="收件箱列表")
async def list_inbox(
    query: Annotated[InboxListQuery, Query()],
    user: CurrentUserDep,
    service: InboxServiceDep,
) -> R[Page[InboxItemResponse]]:
    """分页列表。默认按 entrySeq 倒序，**优先级不参与排序**。

    紧急消息要突出就单独查一次（category/priority 筛选），不插队到主列表 —— 按优先级排会
    让翻页错位，因为服务端没法从"上一页最后一条"推出下一页从哪开始。
    """
    result = await service.page(user.user_id, query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(InboxItemResponse.from_view), query=query))


@router.post("/read", response_model=R[WriteResultResponse], summary="批量标记已读")
async def mark_read(
    body: MsgIdsRequest, user: CurrentUserDep, service: InboxServiceDep
) -> R[WriteResultResponse]:
    result = await service.mark_read(user.user_id, body.msg_ids)
    return R.ok(
        WriteResultResponse(
            affected=result.affected,
            change_seq=result.change_seq,
            counts=CountsResponse.from_view(result.counts),
        )
    )


@router.post("/unread", response_model=R[WriteResultResponse], summary="批量取消已读")
async def mark_unread(
    body: MsgIdsRequest, user: CurrentUserDep, service: InboxServiceDep
) -> R[WriteResultResponse]:
    """已读是可逆的 —— 用户会拿它当"稍后处理"。"""
    result = await service.mark_unread(user.user_id, body.msg_ids)
    return R.ok(
        WriteResultResponse(
            affected=result.affected,
            change_seq=result.change_seq,
            counts=CountsResponse.from_view(result.counts),
        )
    )


@router.post("/read-all", response_model=R[WriteResultResponse], summary="全部已读")
async def mark_all_read(user: CurrentUserDep, service: InboxServiceDep) -> R[WriteResultResponse]:
    result = await service.mark_all_read(user.user_id)
    return R.ok(
        WriteResultResponse(
            affected=result.affected,
            change_seq=result.change_seq,
            counts=CountsResponse.from_view(result.counts),
        )
    )


@router.post("/dismiss", response_model=R[WriteResultResponse], summary="批量从视图移除")
async def dismiss(
    body: MsgIdsRequest, user: CurrentUserDep, service: InboxServiceDep
) -> R[WriteResultResponse]:
    """不删数据 —— 审计和统计还要用，只是不再出现在列表里。"""
    result = await service.dismiss(user.user_id, body.msg_ids)
    return R.ok(
        WriteResultResponse(
            affected=result.affected,
            change_seq=result.change_seq,
            counts=CountsResponse.from_view(result.counts),
        )
    )


@router.post("/broadcast/{msg_id}/read", response_model=R[None], summary="标记一条全员公告已读")
async def read_broadcast(
    msg_id: MsgIdPath, user: CurrentUserDep, service: InboxServiceDep
) -> R[None]:
    """全员公告走读扩散，没有收件箱行，已读态惰性写在单独一张表上。"""
    await service.read_broadcast(user.user_id, msg_id)
    return R.ok(msg="已读")


# ==================== 渠道偏好 ====================


@router.get("/preference", response_model=R[PreferenceResponse], summary="渠道偏好")
async def get_preference(
    user: CurrentUserDep, service: PreferenceServiceDep
) -> R[PreferenceResponse]:
    """返回**完整矩阵**（默认值 + 用户覆盖 + locked 标记），不是"用户改过的那几项"。

    `locked=true` 的项前端置灰。哪些渠道不可关是系统策略，由服务端说 —— 前端硬编码的话，
    两边对不上时用户能关掉一个"其实关不掉"的渠道，然后抱怨设置没生效。
    """
    return R.ok(PreferenceResponse.from_cells(await service.matrix(user.user_id)))


@router.put("/preference", response_model=R[PreferenceResponse], summary="修改一项渠道偏好")
@oper_log("通知偏好", business_type=BusinessType.UPDATE)
async def put_preference(
    body: PreferenceUpdateRequest, user: CurrentUserDep, service: PreferenceServiceDep
) -> R[PreferenceResponse]:
    """改一项，返回改完之后的完整矩阵（省掉前端再拉一次）。

    锁定的组合会被拒 —— 服务端也要挡，只靠前端置灰的话直接调接口就绕过去了。
    """
    cells = await service.put(user.user_id, body.intent, body.channel, body.state)
    return R.ok(PreferenceResponse.from_cells(cells), msg="已保存")


# ==================== 管理端 ====================
# 前缀是 /notification/msg，声明在收件箱的 /{msg_id} 之前


@router.get("/msg/list", response_model=R[Page[MsgResponse]], summary="消息列表（管理端）")
async def list_msgs(
    query: Annotated[MsgListQuery, Query()],
    _admin: SuperAdminDep,
    service: PublishServiceDep,
) -> R[Page[MsgResponse]]:
    result = await service.page(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(MsgResponse.from_model), query=query))


@router.get("/msg/catalog", response_model=R[list[CatalogEntryResponse]], summary="通知目录")
async def catalog(_admin: SuperAdminDep) -> R[list[CatalogEntryResponse]]:
    """从规则注册表**生成**的目录：系统会在什么时候通知谁、走哪些渠道。

    生成的目录严格优于手写清单 —— 它不会和实现脱节。手写的三个月后一定有几条对不上，
    而且没人知道哪条是对的。产品和实施最常问的就是这个。
    """
    from app.modules.notification.rules import registered_event_types, rule_for

    entries = []
    for event_type in registered_event_types():
        rule = rule_for(event_type)
        if rule is None:  # pragma: no cover - registered_event_types 保证取得到
            continue
        entries.append(
            CatalogEntryResponse(
                event_type=rule.event_type,
                category=rule.category.value,
                intent=rule.intent.value,
                priority=rule.priority,
                template=rule.template,
                channels={
                    str(getattr(k, "value", k)): [c.value for c in v]
                    for k, v in rule.channels.items()
                },
                locked_channels={
                    str(getattr(k, "value", k)): [c.value for c in v]
                    for k, v in rule.locked_channels.items()
                },
            )
        )
    return R.ok(entries)


@router.post(
    "/msg",
    response_model=R[MsgResponse],
    status_code=HTTPStatus.CREATED,
    summary="新建草稿",
)
@oper_log("通知消息", business_type=BusinessType.INSERT)
async def create_draft(
    body: MsgSaveRequest, _admin: SuperAdminDep, service: PublishServiceDep
) -> R[MsgResponse]:
    msg = await service.create_draft(body.to_draft())
    return R.ok(MsgResponse.from_model(msg), msg="草稿已保存")


@router.put("/msg/{msg_id}", response_model=R[MsgResponse], summary="修改草稿")
@oper_log("通知消息", business_type=BusinessType.UPDATE)
async def update_draft(
    msg_id: MsgIdPath,
    body: MsgSaveRequest,
    _admin: SuperAdminDep,
    service: PublishServiceDep,
) -> R[MsgResponse]:
    """改草稿。发布前修改是简单情况，不校验已发布那套禁改字段。"""
    return R.ok(MsgResponse.from_model(await service.update_draft(msg_id, body.to_draft())))


@router.delete("/msg/{msg_id}", response_model=R[None], summary="删除草稿")
@oper_log("通知消息", business_type=BusinessType.DELETE)
async def delete_draft(
    msg_id: MsgIdPath, _admin: SuperAdminDep, service: PublishServiceDep
) -> R[None]:
    """**只有草稿能删。** 已发布的走撤回 —— 那是状态不是删除，历史和审计都要留。"""
    await service.delete_draft(msg_id)
    return R.ok(msg="删除成功")


@router.get("/msg/{msg_id}/stats", response_model=R[MsgStatsResponse], summary="送达统计")
async def stats(
    msg_id: MsgIdPath, _admin: SuperAdminDep, service: PublishServiceDep
) -> R[MsgStatsResponse]:
    """送达 / 已读 / 已处理 + 各外部渠道的投递状态。

    送达数就是收件箱行数。全员公告走读扩散、没有收件箱行，所以 isBroadcast=true 时这几个数
    都是 0 —— 界面上要显示"全员公告不统计送达"，不是显示 0。
    """
    return R.ok(MsgStatsResponse.from_view(await service.stats(msg_id)))


@router.get(
    "/msg/{msg_id}/revisions",
    response_model=R[list[MsgRevisionResponse]],
    summary="修订历史",
)
async def revisions(
    msg_id: MsgIdPath, _admin: SuperAdminDep, service: PublishServiceDep
) -> R[list[MsgRevisionResponse]]:
    """存的是**前值**：第 N 条回答"第 N 版当时长什么样"。

    公告是有法律效力的东西（HR 通知、制度变更、价格调整），"我当时收到的是哪个版本"
    会被追究。
    """
    rows = await service.revisions(msg_id)
    return R.ok([MsgRevisionResponse.from_model(r) for r in rows])


@router.get(
    "/msg/{msg_id}/audience-preview",
    response_model=R[AudiencePreviewResponse],
    summary="发布前受众预览",
)
async def preview_audience(
    msg_id: MsgIdPath, _admin: SuperAdminDep, service: PublishServiceDep
) -> R[AudiencePreviewResponse]:
    """**发布前必须看这个。** 不知道要发给多少人就发布，是这类系统最常见的事故源。"""
    return R.ok(AudiencePreviewResponse.from_view(await service.preview_audience(msg_id)))


@router.post("/msg/{msg_id}/publish", response_model=R[MsgResponse], summary="发布或定时发布")
@oper_log("通知消息", business_type=BusinessType.OTHER)
async def publish(
    msg_id: MsgIdPath,
    body: PublishRequest,
    _admin: SuperAdminDep,
    service: PublishServiceDep,
) -> R[MsgResponse]:
    """不传 scheduledAt 就立即发；传了就定时发，**再调一次就是改期**（幂等）。"""
    msg = await service.publish(msg_id, scheduled_at=body.scheduled_at)
    hint = "已发布" if body.scheduled_at is None else "已排期"
    return R.ok(MsgResponse.from_model(msg), msg=hint)


@router.post("/msg/{msg_id}/cancel-schedule", response_model=R[MsgResponse], summary="取消定时发布")
@oper_log("通知消息", business_type=BusinessType.OTHER)
async def cancel_schedule(
    msg_id: MsgIdPath, _admin: SuperAdminDep, service: PublishServiceDep
) -> R[MsgResponse]:
    return R.ok(MsgResponse.from_model(await service.cancel_schedule(msg_id)), msg="已取消排期")


@router.put("/msg/{msg_id}/revise", response_model=R[MsgResponse], summary="修订已发布的消息")
@oper_log("通知消息", business_type=BusinessType.UPDATE)
async def revise(
    msg_id: MsgIdPath,
    body: ReviseRequest,
    _admin: SuperAdminDep,
    service: PublishServiceDep,
) -> R[MsgResponse]:
    """默认静默修订（改错别字不该把收件人再炸一遍）；renotify=true 才重置已读并重走渠道。

    expectedRevision 对不上会 409 —— 说明有人在你编辑期间改过，前端要重新加载。
    """
    msg = await service.revise(
        msg_id,
        body.to_draft(),
        expected_revision=body.expected_revision,
        renotify=body.renotify,
        change_note=body.change_note,
    )
    return R.ok(MsgResponse.from_model(msg), msg="已修订")


@router.get(
    "/msg/{msg_id}/revoke-impact",
    response_model=R[RevokeImpactResponse],
    summary="撤回影响预览",
)
async def revoke_impact(
    msg_id: MsgIdPath, _admin: SuperAdminDep, service: PublishServiceDep
) -> R[RevokeImpactResponse]:
    """撤回前必须展示：**已发出的邮件撤不回来**。

    界面要把 alreadySent 原样写出来，比如"已发送的 3,204 封邮件无法撤回"。不说清楚的话，
    发布者以为撤回了，而敏感内容已经躺在几千个邮箱里。
    """
    return R.ok(RevokeImpactResponse.from_view(await service.revoke_impact(msg_id)))


@router.post("/msg/{msg_id}/revoke", response_model=R[MsgResponse], summary="撤回")
@oper_log("通知消息", business_type=BusinessType.OTHER)
async def revoke(
    msg_id: MsgIdPath,
    body: RevokeRequest,
    _admin: SuperAdminDep,
    service: PublishServiceDep,
) -> R[MsgResponse]:
    """撤回是状态不是删除 —— 历史、审计、"当时发了什么"都要留。"""
    return R.ok(MsgResponse.from_model(await service.revoke(msg_id, body.reason)), msg="已撤回")


@router.get("/msg/{msg_id}", response_model=R[MsgResponse], summary="消息详情（管理端）")
async def get_msg(
    msg_id: MsgIdPath, _admin: SuperAdminDep, service: PublishServiceDep
) -> R[MsgResponse]:
    """和收件箱的 detail 不是一回事 —— 这条不要求你是收件人，看的是消息本身。"""
    return R.ok(MsgResponse.from_model(await service.get(msg_id)))


# 收件箱详情放最后：前面那些固定路径得先匹配上
@router.get("/{msg_id}", response_model=R[InboxDetailResponse], summary="收件箱条目详情")
async def detail(
    msg_id: MsgIdPath, user: CurrentUserDep, service: InboxServiceDep
) -> R[InboxDetailResponse]:
    """**不自动标记已读。**

    GET 有副作用等于不可缓存、不可重试，而且"预览"和"已读"无法区分。已读是显式的
    POST /notification/read。
    """
    view, body = await service.detail(user.user_id, msg_id)
    payload = InboxDetailResponse(**InboxItemResponse.from_view(view).model_dump(by_alias=True))
    return R.ok(payload.model_copy(update={"body": body}))
