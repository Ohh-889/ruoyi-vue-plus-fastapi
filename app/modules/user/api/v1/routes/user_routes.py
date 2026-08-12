"""用户管理 v1 路由，对应 RuoYi SysUserController。个人中心那几条在 `profile_routes.py`。

路径沿用 RuoYi 的驼峰写法（`getInfo`、`optionselect`、`resetPwd`、`changeStatus`、
`authRole`），改成别的写法要两个仓库一起发版。

带固定路径的几条都声明在 `/{user_id}` 前面。FastAPI 按声明顺序匹配，反过来的话 `list`、
`getInfo` 会被当成用户 id 传进去，然后一律 422。

导出和下载模板回的是 xlsx 文件流，本模块只有这两条不走 `R` 信封，理由写在 `export_users` 上。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, File, Form, Path, Query, UploadFile
from starlette.responses import Response

from app.config import get_settings
from app.core.excel import (
    XLSX_MEDIA_TYPE,
    ExcelFileTooLarge,
    open_workbook,
    read_batches,
    xlsx_response,
)
from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.dependencies import CurrentUserDep, require_perm
from app.modules.post.dependencies import PostServiceDep
from app.modules.role.dependencies import RoleServiceDep
from app.modules.user.api.deps import (
    UserAdminServiceDep,
    UserBindingLoaderDep,
    UserLabelsDep,
)
from app.modules.user.api.v1.schemas import (
    LABELS_CONTEXT_KEY,
    UserAuthRoleQuery,
    UserDetailResponse,
    UserExportRow,
    UserFilterQuery,
    UserImportResponse,
    UserImportRow,
    UserInfoResponse,
    UserListQuery,
    UserOptionQuery,
    UserPasswordRequest,
    UserResponse,
    UserSaveRequest,
    UserStatusRequest,
    UserUpdateRequest,
)
from app.modules.user.constants import UserPerm
from app.modules.user.dependencies import UserServiceDep
from app.modules.user.service import ImportTally, UserImport

router = APIRouter(prefix="/system/user", tags=["system-user"], route_class=OperLogRoute)

# 逗号分隔的一串用户 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
UserIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的用户ID")]

UserIdPath = Annotated[int, Path(gt=0, description="用户ID")]


def parse_user_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[UserResponse]],
    dependencies=[require_perm(UserPerm.LIST)],
    summary="获取用户列表",
)
async def list_users(
    query: Annotated[UserListQuery, Query()],
    service: UserServiceDep,
    loader: UserBindingLoaderDep,
) -> R[Page[UserResponse]]:
    """查询当前租户的用户。"""
    result = await service.list_users(query.to_filter(), query.to_window())
    bindings = await loader.load(result.records)
    return R.ok(
        Page.from_result(
            result.map(lambda item: UserResponse.from_item(item, bindings[item.id])), query=query
        )
    )


# 查询接口不标 @oper_log
@router.get("/getInfo", response_model=R[UserInfoResponse], summary="获取当前登录用户信息")
async def get_current_user_info(
    session: CurrentUserDep,
    users: UserServiceDep,
    loader: UserBindingLoaderDep,
) -> R[UserInfoResponse]:
    """登录后前端第一条要的接口：本人、他的权限标识和角色标识。

    不挂权限门禁——这是每个登录用户都要打的接口，挡了谁都进不去。

    授权原样回会话里那一份，不重新查库。查库回的是此刻的授权，而 `require_perm` 判的是
    签发令牌时存下的那一份，两边不是同一个东西：管理员刚给他加了权限，这条接口会立刻回
    新的，前端把按钮亮出来，他一点却是 403——按钮亮着接口不通，最难查的那一类。
    """
    item = await users.get_profile(session.user_id)
    return R.ok(
        UserInfoResponse.of(
            item,
            await loader.of(item),
            permissions=session.permissions,
            roles=session.roles,
        )
    )


# 查询接口不标 @oper_log
@router.get(
    "/optionselect",
    response_model=R[list[UserResponse]],
    dependencies=[require_perm(UserPerm.QUERY)],
    summary="获取用户选择框列表",
)
async def option_select(
    query: Annotated[UserOptionQuery, Query()],
    service: UserServiceDep,
    loader: UserBindingLoaderDep,
) -> R[list[UserResponse]]:
    """用户下拉框。只回没停用的，两个条件都不传就是本租户全部。"""
    users = await service.list_selectable(user_ids=query.to_user_ids(), dept_id=query.dept_id)
    bindings = await loader.load(users)
    return R.ok([UserResponse.from_item(item, bindings[item.id]) for item in users])


# 查询接口不标 @oper_log
@router.get(
    "/list/dept/{dept_id}",
    response_model=R[list[UserResponse]],
    dependencies=[require_perm(UserPerm.LIST)],
    summary="获取部门下的所有用户",
)
async def list_by_dept(
    dept_id: Annotated[int, Path(gt=0, description="部门ID")],
    service: UserServiceDep,
    loader: UserBindingLoaderDep,
) -> R[list[UserResponse]]:
    """只看这个部门本身，不含下级部门。停用的也回。"""
    users = await service.list_by_dept(dept_id)
    bindings = await loader.load(users)
    return R.ok([UserResponse.from_item(item, bindings[item.id]) for item in users])


# 查询接口不标 @oper_log
@router.get(
    "/authRole/{user_id}",
    response_model=R[UserDetailResponse],
    dependencies=[require_perm(UserPerm.QUERY)],
    summary="获取用户授权角色",
)
async def get_auth_role(
    user_id: UserIdPath,
    users: UserServiceDep,
    roles: RoleServiceDep,
    loader: UserBindingLoaderDep,
) -> R[UserDetailResponse]:
    """授权界面要的两样：这个人，以及全部角色（他挂着的那几个 `flag` 为 true）。

    停用的角色也回：某个人身上挂着的停用角色在界面上凭空消失的话，保存一次就被摘掉了。
    """
    item = await users.get_managed_profile(user_id)
    return R.ok(
        UserDetailResponse.of_authorization(
            item,
            await loader.of(item),
            await roles.assignable_to(user_id, only_enabled=False),
        )
    )


@router.put(
    "/authRole",
    response_model=R[None],
    dependencies=[require_perm(UserPerm.EDIT)],
    summary="用户授权角色",
)
@oper_log("用户管理", business_type=BusinessType.GRANT)
async def update_auth_role(
    query: Annotated[UserAuthRoleQuery, Query()],
    service: UserAdminServiceDep,
) -> R[None]:
    """把这个人的角色整体换成勾中的这批。一个都不传就是全摘掉。"""
    await service.assign_roles(query.user_id, query.to_role_ids())
    return R.ok(msg="授权成功")


@router.put(
    "/resetPwd",
    response_model=R[None],
    dependencies=[require_perm(UserPerm.RESET_PWD)],
    summary="重置密码",
)
@oper_log("用户管理", business_type=BusinessType.UPDATE)
async def reset_password(body: UserPasswordRequest, service: UserAdminServiceDep) -> R[None]:
    await service.reset_password(body.user_id, body.password)
    return R.ok(msg="重置成功")


@router.put(
    "/changeStatus",
    response_model=R[None],
    dependencies=[require_perm(UserPerm.EDIT)],
    summary="用户状态修改",
)
@oper_log("用户管理", business_type=BusinessType.UPDATE)
async def change_status(body: UserStatusRequest, service: UserAdminServiceDep) -> R[None]:
    await service.change_status(body.user_id, body.status)
    return R.ok(msg="修改成功")


@router.post(
    "",
    response_model=R[UserResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(UserPerm.ADD)],
    summary="新增用户",
)
@oper_log("用户管理", business_type=BusinessType.INSERT, exclude_params=["password"])
async def create_user(
    body: UserSaveRequest,
    session: CurrentUserDep,
    service: UserAdminServiceDep,
    loader: UserBindingLoaderDep,
) -> R[UserResponse]:
    """在当前租户下建号。租户人数上限由用例去问 tenant 模块。"""
    item = await service.create(session.tenant_id, body.to_draft())
    return R.ok(UserResponse.from_item(item, await loader.of(item)), msg="新增成功")


@router.put(
    "",
    response_model=R[UserResponse],
    dependencies=[require_perm(UserPerm.EDIT)],
    summary="修改用户",
)
@oper_log("用户管理", business_type=BusinessType.UPDATE, exclude_params=["password"])
async def update_user(
    body: UserUpdateRequest,
    service: UserAdminServiceDep,
    loader: UserBindingLoaderDep,
) -> R[UserResponse]:
    """改号。角色和岗位整体覆盖，提交的是勾选后的完整状态。"""
    item = await service.update(body.user_id, body.to_draft())
    return R.ok(UserResponse.from_item(item, await loader.of(item)), msg="修改成功")


@router.delete(
    "/{user_ids}",
    response_model=R[None],
    dependencies=[require_perm(UserPerm.REMOVE)],
    summary="删除用户",
)
@oper_log("用户管理", business_type=BusinessType.DELETE)
async def delete_users(
    user_ids: UserIdsPath, session: CurrentUserDep, service: UserAdminServiceDep
) -> R[None]:
    """删一批用户。超管账号和自己都不让删，一条过不了整批都不删。"""
    await service.delete(parse_user_ids(user_ids), operator_id=session.user_id)
    return R.ok(msg="删除成功")


@router.post(
    "/export",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    dependencies=[require_perm(UserPerm.EXPORT)],
    summary="导出用户列表",
)
@oper_log("用户管理", business_type=BusinessType.EXPORT)
async def export_users(
    query: Annotated[UserFilterQuery, Query()],
    service: UserServiceDep,
    labels: UserLabelsDep,
) -> Response:
    """按列表页的筛选条件导出，筛选和排序和 `/list` 是同一套，但不收分页参数。

    导出的是条件命中的全部数据，收下 current/size 只会让 Swagger 上多出两个填了不生效的
    参数，让人以为能按页导。要"只导这几行"得靠一批显式的 id，不能靠列表页翻到第几页。

    这是本模块唯一不走 `R` 信封的接口：xlsx 是二进制文件，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    一页一页取、一页一页写，整张表不进内存。文件落在磁盘上，发完由响应的后台任务删掉。
    """
    async with open_workbook(UserExportRow, sheet_name="用户数据") as writer:
        async for page in service.iter_export_pages(query.to_filter()):
            await writer.add([UserExportRow.from_item(item, labels) for item in page])
    return xlsx_response(writer.path, "用户数据.xlsx")


@router.post(
    "/importData",
    response_model=R[UserImportResponse],
    dependencies=[require_perm(UserPerm.IMPORT)],
    summary="导入用户数据",
)
@oper_log("用户管理", business_type=BusinessType.IMPORT)
async def import_users(
    file: Annotated[UploadFile, File(description="按模板填好的 xlsx / xls 文件")],
    session: CurrentUserDep,
    service: UserAdminServiceDep,
    labels: UserLabelsDep,
    update_support: Annotated[
        bool, Form(alias="updateSupport", description="账号已存在时是否覆盖")
    ] = False,
) -> R[UserImportResponse]:
    """导入用户。边读边落库，一行一个事务，错的那几行不影响其余行。

    上传的文件本来就在磁盘上（Starlette 超过阈值会落盘），所以直接把文件对象交给解析层，
    不先读成 bytes。
    """
    _ensure_within_size_limit(file)
    await file.seek(0)

    tally = ImportTally()
    async for batch in read_batches(file.file, UserImportRow, context={LABELS_CONTEXT_KEY: labels}):
        rows = [UserImport(row.number, row.data.to_draft()) for row in batch.rows]
        tally = tally.merge(ImportTally.of_parse_errors(batch.errors))
        tally = tally.merge(
            await service.import_users(session.tenant_id, rows, update_support=update_support)
        )

    return R.ok(UserImportResponse.from_tally(tally), msg="导入完成")


# 下模板没有审计价值，不标 @oper_log
@router.post(
    "/importTemplate",
    response_model=None,
    responses={HTTPStatus.OK: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "xlsx 文件"}},
    # RuoYi 这条一个注解都没挂，等于所有登录用户都下得到模板。这里跟着导入码走：模板只有
    # 要导入的人才用得上，放开对前端没有任何好处。
    dependencies=[require_perm(UserPerm.IMPORT)],
    summary="下载用户导入模板",
)
async def import_template() -> Response:
    """只有表头的空表格。表头就是导入时匹配列的依据，所以模板和导入行模型是同一份声明。"""
    async with open_workbook(UserImportRow, sheet_name="用户数据") as writer:
        pass
    return xlsx_response(writer.path, "用户导入模板.xlsx")


def _ensure_within_size_limit(file: UploadFile) -> None:
    """超大的文件在解析之前就拒掉。

    大小是传输层的约束，不是业务规则，所以判在接口层。size 为 None 是没有 content-length
    的分块上传，那种只能靠行数上限兜。
    """
    limit = get_settings().excel_import_max_size
    if file.size is not None and file.size > limit:
        raise ExcelFileTooLarge(
            f"上传文件 {file.size} 字节超过上限 {limit}",
            public_message=f"文件大小超过 {limit.human_readable()}，请拆分后重传",
        )


# 查询接口不标 @oper_log
@router.get(
    "/",
    response_model=R[UserDetailResponse],
    dependencies=[require_perm(UserPerm.QUERY)],
    summary="获取新增用户表单的候选项",
)
async def get_blank_form(roles: RoleServiceDep) -> R[UserDetailResponse]:
    """新增用户的表单。没有具体的人，所以只有角色候选，其余字段一律 null。

    岗位候选不在这里：它是按部门取的，而部门要等操作者在表单里选完才知道。前端选中部门后
    再打岗位模块的下拉接口。
    """
    return R.ok(
        UserDetailResponse.of(
            detail=None,
            binding=None,
            roles=await roles.assignable_to(None, only_enabled=True),
            posts=(),
        )
    )


# 查询接口不标 @oper_log。声明在最后：前面那些固定路径都得先匹配上。
@router.get(
    "/{user_id}",
    response_model=R[UserDetailResponse],
    dependencies=[require_perm(UserPerm.QUERY)],
    summary="获取用户详细信息",
)
async def get_user(
    user_id: UserIdPath,
    users: UserServiceDep,
    roles: RoleServiceDep,
    posts: PostServiceDep,
    loader: UserBindingLoaderDep,
) -> R[UserDetailResponse]:
    """编辑用户的表单：这个人、他挂着的角色和岗位，以及两份候选。

    岗位候选按他所在的部门取，没挂部门就是空数组。
    """
    detail = await users.get_detail(user_id)
    return R.ok(
        UserDetailResponse.of(
            detail=detail,
            binding=await loader.of(detail.user),
            roles=await roles.assignable_to(user_id, only_enabled=True),
            posts=await posts.options(dept_id=detail.user.dept_id, post_ids=()),
        )
    )
