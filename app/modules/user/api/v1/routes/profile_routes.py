"""个人中心 v1 路由，对应 RuoYi SysProfileController。

路径沿用 RuoYi 的 `/system/user/profile`，改密码那条是 `updatePwd`，头像那条是 `avatar`。

**这四条只挂 `CurrentUserDep`，一个权限码都不卡**：改的是自己那一行，谁都该进得来。用户
id 只从会话取，请求体里没有这个字段。头像那条尤其不能去要 `system:oss:upload` —— 那个码是
发给能管文件库的人的，卡上之后普通用户换不了自己的头像。

RuoYi 那边每条写接口还挂着 `DataPermissionHelper.ignore(...)`，因为"改自己"不该被数据权限
拦住，而它的 `SysUserMapper.updateById` 是标了数据权限的。本项目的数据权限只标在列表和那条
反推越权的 count 上（见 `infra/db/data_scope.py`），按主键读写自己那一行本来就不过滤，这里
不需要对应的豁免。**新增个人中心接口时别去调管理端的用例入口**：那些入口是要过数据权限的，
一个数据范围配成"本部门"的人会因此改不了自己的资料。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, UploadFile

from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.response import R
from app.modules.auth.dependencies import CurrentUserDep, allow_self_view
from app.modules.user.api.deps import UserBindingLoaderDep, UserProfileServiceDep
from app.modules.user.api.v1.schemas import (
    AvatarResponse,
    UserPasswordChangeRequest,
    UserProfileRequest,
    UserProfileResponse,
)
from app.modules.user.dependencies import UserServiceDep
from app.modules.user.ports import AvatarUpload

router = APIRouter(
    prefix="/system/user/profile",
    tags=["system-user-profile"],
    route_class=OperLogRoute,
    # 本模块的手机号和邮箱按 system:user:edit 脱敏，而这几条回的都是调用者自己那一行。
    # 挂在 router 上而不是逐条挂：新增的个人中心接口回的同样是本人数据，漏挂的表现是那个人
    # 看不见自己的手机号。
    dependencies=[allow_self_view()],
)


# 查询接口不标 @oper_log
@router.get("", response_model=R[UserProfileResponse], summary="获取个人信息")
async def get_profile(
    session: CurrentUserDep, users: UserServiceDep, loader: UserBindingLoaderDep
) -> R[UserProfileResponse]:
    """本人那一行，加上他的角色名和岗位名拼成的两个串。"""
    item = await users.get_profile(session.user_id)
    return R.ok(UserProfileResponse.of(item, await loader.of(item)))


@router.put("", response_model=R[UserProfileResponse], summary="修改个人信息")
@oper_log("个人信息", business_type=BusinessType.UPDATE)
async def update_profile(
    body: UserProfileRequest,
    session: CurrentUserDep,
    service: UserProfileServiceDep,
    loader: UserBindingLoaderDep,
) -> R[UserProfileResponse]:
    """改自己的昵称、邮箱、手机号、性别。

    RuoYi 回的是 `R<Void>`，这里回改完的那一份，和本模块新增、修改用户两条接口一致：改完昵称
    右上角要立刻显示新的，前端不用再打一次 `GET /profile`。
    """
    item = await service.update(session.user_id, body.to_draft())
    return R.ok(UserProfileResponse.of(item, await loader.of(item)), msg="修改成功")


@router.put("/updatePwd", response_model=R[None], summary="修改密码")
# oldPassword / newPassword 都按子串命中自动脱敏，不用再写 exclude_params
@oper_log("个人信息", business_type=BusinessType.UPDATE)
async def update_password(
    body: UserPasswordChangeRequest, session: CurrentUserDep, service: UserProfileServiceDep
) -> R[None]:
    """改自己的密码。旧密码对不上、新旧密码相同都拒。"""
    await service.change_password(
        session.user_id, old_password=body.old_password, new_password=body.new_password
    )
    return R.ok(msg="修改成功")


@router.post("/avatar", response_model=R[AvatarResponse], summary="头像上传")
@oper_log("用户头像", business_type=BusinessType.UPDATE)
async def upload_avatar(
    session: CurrentUserDep,
    service: UserProfileServiceDep,
    # 表单字段名照抄 RuoYi 的 `@RequestPart("avatarfile")`，改了前端就传不上来
    avatarfile: Annotated[UploadFile, File(description="头像图片")],
) -> R[AvatarResponse]:
    """换掉自己的头像。文件落进对象存储，`sys_user.avatar` 记的是它的文件 id。

    图片本身不会进操作日志：`@oper_log` 采的是请求参数，而 multipart 的那一段是二进制。

    回 200 不回 201，和 RuoYi 一致。这次请求的结果是这个人的头像变了，新建的那条文件记录只是
    副产物。
    """
    stored = await service.change_avatar(
        session.user_id,
        AvatarUpload(
            original_name=avatarfile.filename or "",
            content_type=avatarfile.content_type,
            size=avatarfile.size,
            source=avatarfile,
        ),
    )
    return R.ok(AvatarResponse.from_stored(stored), msg="上传成功")
