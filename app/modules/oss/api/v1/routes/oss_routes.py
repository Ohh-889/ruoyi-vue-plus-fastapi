"""文件上传下载 v1 路由。

路径沿用 RuoYi 的写法（`/listByIds/{ossIds}`、`/upload`、`/download/{ossId}`），改成别的
写法要两个仓库一起发版。

固定路径都声明在 `/{oss_ids}` 前面。FastAPI 按声明顺序匹配，反过来的话 `upload` 会被当成
一串文件 id 传进去，然后一律 422。

`download` 回的是文件流，本模块只有这一条不走 `R` 信封，理由写在它上面。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, File, Path, Query, UploadFile
from starlette.responses import Response, StreamingResponse

from app.core.excel import content_disposition
from app.core.operlog import BusinessType, OperLogRoute, oper_log
from app.core.pagination import Page
from app.core.response import R
from app.modules.auth.dependencies import require_perm
from app.modules.oss.api.v1.schemas import (
    OssConfirmRequest,
    OssListQuery,
    OssPresignRequest,
    OssPresignResponse,
    OssResponse,
    OssUploadResponse,
)
from app.modules.oss.constants import OssPerm
from app.modules.oss.dependencies import OssServiceDep
from app.modules.oss.service import UploadCommand

router = APIRouter(prefix="/resource/oss", tags=["resource-oss"], route_class=OperLogRoute)

# 逗号分隔的一串文件 id。格式不对由 FastAPI 直接回 422，不用等到端点里 int() 抛出来变成 500。
OssIdsPath = Annotated[str, Path(pattern=r"^\d+(,\d+)*$", description="逗号分隔的文件主键")]

# 下载走的是"不知道具体是什么类型"的兜底，让浏览器一律当附件存下来。桶里存的
# Content-Type 不拿来直接回：一个用户传上来的 text/html 会在我们的域名下被渲染执行。
_DOWNLOAD_MEDIA_TYPE = "application/octet-stream"


def parse_oss_ids(raw: str) -> list[int]:
    """把路径上的 `1,2,3` 解析成 id 列表。格式由上面那个正则先卡过一道。"""
    return [int(part) for part in raw.split(",")]


# 查询接口不标 @oper_log
@router.get(
    "/list",
    response_model=R[Page[OssResponse]],
    dependencies=[require_perm(OssPerm.LIST)],
    summary="查询OSS对象存储列表",
)
async def list_files(
    query: Annotated[OssListQuery, Query()],
    service: OssServiceDep,
) -> R[Page[OssResponse]]:
    result = await service.list_files(query.to_criteria(), query.to_window())
    return R.ok(Page.from_result(result.map(OssResponse.from_view), query=query))


# 查询接口不标 @oper_log
@router.get(
    "/listByIds/{oss_ids}",
    response_model=R[list[OssResponse]],
    dependencies=[require_perm(OssPerm.QUERY)],
    summary="查询OSS对象基于id串",
)
async def list_files_by_ids(oss_ids: OssIdsPath, service: OssServiceDep) -> R[list[OssResponse]]:
    """按一串 id 取文件，业务页面拿"这条记录挂了哪几个附件"用。

    其中某个 id 已经被删了就少返回一条，不报错：一个附件没了不该让整个业务页面打不开。
    """
    views = await service.list_by_ids(parse_oss_ids(oss_ids))
    return R.ok([OssResponse.from_view(view) for view in views])


@router.post(
    "/upload",
    response_model=R[OssUploadResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(OssPerm.UPLOAD)],
    summary="上传OSS对象存储",
)
@oper_log("OSS对象存储", business_type=BusinessType.INSERT)
async def upload_file(
    service: OssServiceDep, file: Annotated[UploadFile, File(description="要上传的文件")]
) -> R[OssUploadResponse]:
    """把文件传进当前租户的默认存储。

    文件本身不会进操作日志：`@oper_log` 采的是请求参数，而 multipart 的那一段是二进制。
    """
    view = await service.upload(
        UploadCommand(
            original_name=file.filename or "",
            content_type=file.content_type,
            size=file.size,
            source=file,
        )
    )
    return R.ok(OssUploadResponse.from_view(view), msg="上传成功")


# 不标 @oper_log：每次直传都会调它，而它不产生任何业务数据。真正该被审计的是下面那条
# confirm —— "谁登记了什么文件"。
@router.post(
    "/presign",
    response_model=R[OssPresignResponse],
    dependencies=[require_perm(OssPerm.UPLOAD)],
    summary="申请直传凭证",
)
async def presign_upload(body: OssPresignRequest, service: OssServiceDep) -> R[OssPresignResponse]:
    """签一张限时凭证，前端拿它把大文件直接送进桶，字节不经过本服务。

    用法和那三个必须原样照抄的字段见 `OssPresignResponse`。桶那边要先配好 CORS，否则前端一个
    字节都传不上去而这边毫无日志。
    """
    view = await service.prepare_upload(body.to_command())
    return R.ok(OssPresignResponse.from_view(view))


@router.post(
    "/confirm",
    response_model=R[OssUploadResponse],
    status_code=HTTPStatus.CREATED,
    dependencies=[require_perm(OssPerm.UPLOAD)],
    summary="确认直传并登记文件",
)
@oper_log("OSS对象存储", business_type=BusinessType.INSERT)
async def confirm_upload(body: OssConfirmRequest, service: OssServiceDep) -> R[OssUploadResponse]:
    """前端传完之后调它登记记录。桶里没有这个对象就不登记，回 400。"""
    view = await service.confirm_upload(body.token)
    return R.ok(OssUploadResponse.from_view(view), msg="上传成功")


# 查询接口不标 @oper_log。RuoYi 那边下载也没标，理由一样：下载次数远多于写操作，
# 标了会撑爆日志表。
@router.get(
    "/download/{oss_id}",
    response_model=None,
    dependencies=[require_perm(OssPerm.DOWNLOAD)],
    responses={HTTPStatus.OK: {"content": {_DOWNLOAD_MEDIA_TYPE: {}}, "description": "文件流"}},
    summary="下载OSS对象",
)
async def download_file(
    oss_id: Annotated[int, Path(gt=0, description="文件主键")], service: OssServiceDep
) -> Response:
    """把文件从桶里读出来转发给客户端。

    这是本模块唯一不走 `R` 信封的接口：文件是二进制流，没有信封可包。所以显式写了
    `response_model=None` 并在 `responses` 里声明 content type，Swagger 上画的和真实返回
    仍然是同一件事。

    **走服务器中转，不重定向到预签名地址。** 重定向省带宽，但那条链接在有效期内脱离权限
    体系 —— 谁拿到谁都能下。要省带宽就改成公开桶配 CDN，别在这条接口上开口子。

    边读边发，整个文件不进内存。客户端中途断开时生成器会被关掉，底下那条连接跟着还回去。
    """
    view, stream = await service.open_download(oss_id)
    headers = {"content-disposition": content_disposition(view.original_name)}
    if stream.content_length is not None:
        # 给了长度浏览器才画得出进度条。缺了也能下，只是不知道还剩多少。
        headers["content-length"] = str(stream.content_length)
    return StreamingResponse(stream.chunks, media_type=_DOWNLOAD_MEDIA_TYPE, headers=headers)


@router.delete(
    "/{oss_ids}",
    response_model=R[None],
    dependencies=[require_perm(OssPerm.REMOVE)],
    summary="删除OSS对象存储",
)
@oper_log("OSS对象存储", business_type=BusinessType.DELETE)
async def delete_files(oss_ids: OssIdsPath, service: OssServiceDep) -> R[None]:
    """删一批文件，桶里和库里都删。有一条不在库里就整批都不删。"""
    await service.delete(parse_oss_ids(oss_ids))
    return R.ok(msg="删除成功")
