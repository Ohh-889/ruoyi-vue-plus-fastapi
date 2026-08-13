"""oss 接口：入参怎么解析、响应长什么样、下载回的是不是文件流。用例本身在 test_service.py。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.operlog import OperLogRoute
from app.core.pagination import PageResult, PageWindow
from app.infra.oss import ObjectStream
from app.main import app
from app.modules.oss.api.deps import get_oss_config_service
from app.modules.oss.api.v1.routes import router as oss_router
from app.modules.oss.constants import ConfigStatus
from app.modules.oss.dependencies import get_oss_service
from app.modules.oss.exceptions import OssNotFound
from app.modules.oss.listing import OssConfigCriteria, OssCriteria
from app.modules.oss.service import (
    OssConfigDraft,
    OssConfigView,
    OssView,
    PrepareUploadCommand,
    PresignedUploadView,
    UploadCommand,
)
from tests.conftest import grant


def an_oss_view(oss_id: int = 1, **overrides: object) -> OssView:
    fields: dict[str, object] = {
        "id": oss_id,
        "file_name": "2026/08/10/abc123.png",
        "original_name": "头像.png",
        "file_suffix": ".png",
        "url": "http://127.0.0.1:9000/skroc/2026/08/10/abc123.png",
        "ext1": '{"fileSize": 9, "contentType": "image/png"}',
        "service": "minio",
        "create_by": 1,
        "create_by_name": "admin",
        "created_at": datetime(2026, 8, 10, 10, 30, 0),
    }
    fields.update(overrides)
    return OssView(**fields)  # type: ignore[arg-type]


def a_config_view(config_id: int = 1, **overrides: object) -> OssConfigView:
    fields: dict[str, object] = {
        "id": config_id,
        "config_key": "minio",
        "access_key": "skroc",
        "bucket_name": "skroc",
        "prefix": "",
        "endpoint": "127.0.0.1:9000",
        "domain": "",
        "is_https": "N",
        "region": "",
        "access_policy": "1",
        "status": "0",
        "ext1": "",
        "remark": None,
        "created_at": datetime(2026, 8, 10, 10, 30, 0),
    }
    fields.update(overrides)
    return OssConfigView(**fields)  # type: ignore[arg-type]


class FakeOssService:
    def __init__(self) -> None:
        self.criteria: list[OssCriteria] = []
        self.pages: list[PageWindow] = []
        self.uploaded: list[UploadCommand] = []
        self.prepared: list[PrepareUploadCommand] = []
        self.confirmed: list[str] = []
        self.deleted: list[Sequence[int]] = []

    async def list_files(self, criteria: OssCriteria, page: PageWindow) -> PageResult[OssView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[an_oss_view()], total=1)

    async def list_by_ids(self, oss_ids: Sequence[int]) -> list[OssView]:
        return [an_oss_view(oss_id) for oss_id in oss_ids if oss_id == 1]

    async def upload(self, command: UploadCommand) -> OssView:
        self.uploaded.append(command)
        return an_oss_view()

    async def prepare_upload(self, command: PrepareUploadCommand) -> PresignedUploadView:
        self.prepared.append(command)
        return PresignedUploadView(
            token="tok-1",
            url="http://127.0.0.1:9000/skroc",
            fields={"key": "2026/08/10/abc123.png", "policy": "p", "x-amz-signature": "s"},
            max_bytes=2048,
            expires_in=1800,
        )

    async def confirm_upload(self, token: str) -> OssView:
        self.confirmed.append(token)
        return an_oss_view()

    async def open_download(self, oss_id: int) -> tuple[OssView, ObjectStream]:
        if oss_id != 1:
            raise OssNotFound(oss_id)

        async def chunks() -> AsyncIterator[bytes]:
            yield b"png-bytes"

        return an_oss_view(), ObjectStream(
            content_length=9, content_type="image/png", chunks=chunks()
        )

    async def delete(self, oss_ids: Sequence[int]) -> None:
        self.deleted.append(oss_ids)


class FakeOssConfigService:
    def __init__(self) -> None:
        self.criteria: list[OssConfigCriteria] = []
        self.created: list[OssConfigDraft] = []
        self.updated: list[tuple[int, OssConfigDraft]] = []
        self.statuses: list[tuple[int, ConfigStatus]] = []
        self.deleted: list[Sequence[int]] = []

    async def list_configs(
        self, criteria: OssConfigCriteria, page: PageWindow
    ) -> PageResult[OssConfigView]:
        self.criteria.append(criteria)
        return PageResult(records=[a_config_view()], total=1)

    async def get(self, config_id: int) -> OssConfigView:
        return a_config_view(config_id)

    async def create(self, draft: OssConfigDraft) -> OssConfigView:
        self.created.append(draft)
        return a_config_view()

    async def update(self, config_id: int, draft: OssConfigDraft) -> OssConfigView:
        self.updated.append((config_id, draft))
        return a_config_view(config_id)

    async def change_status(self, config_id: int, status: ConfigStatus) -> OssConfigView:
        self.statuses.append((config_id, status))
        return a_config_view(config_id)

    async def delete(self, config_ids: Sequence[int]) -> None:
        self.deleted.append(config_ids)


@pytest.fixture
def files() -> Iterator[FakeOssService]:
    service = FakeOssService()
    app.dependency_overrides[get_oss_service] = lambda: service
    grant()

    yield service

    app.dependency_overrides.clear()


@pytest.fixture
def configs() -> Iterator[FakeOssConfigService]:
    service = FakeOssConfigService()
    app.dependency_overrides[get_oss_config_service] = lambda: service
    grant()

    yield service

    app.dependency_overrides.clear()


def test_every_oss_route_still_collects_operation_logs() -> None:
    """两个子路由合并成一个之后，route_class 不能丢——丢了写接口照样 200，只是不进日志。"""

    def walk(router: object) -> Iterator[object]:
        for route in router.routes:  # type: ignore[attr-defined]
            inner = getattr(route, "original_router", None)
            if inner is None:
                yield route
            else:
                yield from walk(inner)

    routes = list(walk(oss_router))

    assert len(routes) == 13
    assert all(isinstance(route, OperLogRoute) for route in routes)


def test_the_file_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, files: FakeOssService
) -> None:
    response = client.get(f"{v1_prefix}/resource/oss/list")

    assert response.status_code == 200
    record = response.json()["data"]["records"][0]
    assert record == {
        "ossId": 1,
        "fileName": "2026/08/10/abc123.png",
        "originalName": "头像.png",
        "fileSuffix": ".png",
        "url": "http://127.0.0.1:9000/skroc/2026/08/10/abc123.png",
        "ext1": '{"fileSize": 9, "contentType": "image/png"}',
        "service": "minio",
        "createBy": 1,
        "createByName": "admin",
        "createTime": "2026-08-10 10:30:00",
    }


def test_the_file_list_passes_filters_through(
    client: TestClient, v1_prefix: str, files: FakeOssService
) -> None:
    response = client.get(
        f"{v1_prefix}/resource/oss/list",
        params={"originalName": "头像", "service": "minio", "pageNum": 2, "pageSize": 5},
    )

    assert response.status_code == 200
    assert files.criteria[0].original_name == "头像"
    assert files.criteria[0].service == "minio"
    assert files.pages[0] == PageWindow(2, 5)


def test_uploading_returns_the_original_name_not_the_object_key(
    client: TestClient, v1_prefix: str, files: FakeOssService
) -> None:
    """RuoYi 的 SysOssUploadVo 里 fileName 装的是原名，前端拿它当显示名。"""
    response = client.post(
        f"{v1_prefix}/resource/oss/upload",
        files={"file": ("头像.png", b"png-bytes", "image/png")},
    )

    assert response.status_code == 201
    assert response.json()["data"] == {
        "url": "http://127.0.0.1:9000/skroc/2026/08/10/abc123.png",
        "fileName": "头像.png",
        "ossId": "1",
    }
    assert files.uploaded[0].original_name == "头像.png"
    assert files.uploaded[0].content_type == "image/png"


def test_downloading_sends_the_bytes_as_an_attachment(
    client: TestClient, v1_prefix: str, files: FakeOssService
) -> None:
    response = client.get(f"{v1_prefix}/resource/oss/download/1")

    assert response.status_code == 200
    assert response.content == b"png-bytes"
    assert response.headers["content-type"] == "application/octet-stream"
    # 中文名只能靠 RFC 5987 那份传，ASCII 那份退化成下划线
    assert "filename*=UTF-8''%E5%A4%B4%E5%83%8F.png" in response.headers["content-disposition"]


def test_downloading_an_unknown_file_is_a_not_found(
    client: TestClient, v1_prefix: str, files: FakeOssService
) -> None:
    response = client.get(f"{v1_prefix}/resource/oss/download/404")

    assert response.status_code == 404
    assert response.json()["msg"] == "文件不存在"


def test_deleting_takes_a_comma_separated_id_list(
    client: TestClient, v1_prefix: str, files: FakeOssService
) -> None:
    response = client.delete(f"{v1_prefix}/resource/oss/1,2,3")

    assert response.status_code == 200
    assert files.deleted == [[1, 2, 3]]


def test_a_config_path_is_not_swallowed_by_the_file_delete_route(
    client: TestClient, v1_prefix: str, configs: FakeOssConfigService
) -> None:
    """`/resource/oss/config/1` 必须先撞上配置路由，不能被 `/resource/oss/{ossIds}` 吃掉。"""
    response = client.delete(f"{v1_prefix}/resource/oss/config/1")

    assert response.status_code == 200
    assert configs.deleted == [[1]]


def test_the_config_response_never_carries_the_secret_key(
    client: TestClient, v1_prefix: str, configs: FakeOssConfigService
) -> None:
    response = client.get(f"{v1_prefix}/resource/oss/config/1")

    assert response.status_code == 200
    assert "secretKey" not in response.json()["data"]


def test_creating_a_config_rejects_an_endpoint_with_a_scheme(
    client: TestClient, v1_prefix: str, configs: FakeOssConfigService
) -> None:
    """带上协议头会把访问地址拼成 http://https://…，而那要等第一次上传才炸。"""
    response = client.post(
        f"{v1_prefix}/resource/oss/config",
        json={
            "configKey": "minio",
            "accessKey": "skroc",
            "secretKey": "skroc123",
            "bucketName": "skroc",
            "endpoint": "https://127.0.0.1:9000",
            "accessPolicy": "1",
        },
    )

    assert response.status_code == 422
    assert configs.created == []


def test_changing_the_status_only_takes_the_id_and_the_flag(
    client: TestClient, v1_prefix: str, configs: FakeOssConfigService
) -> None:
    """RuoYi 那条收整个 Bo 且不校验，一次"设为默认"能顺带把密钥改掉。"""
    response = client.put(
        f"{v1_prefix}/resource/oss/config/changeStatus",
        json={"ossConfigId": 2, "status": "0", "secretKey": "hijacked"},
    )

    assert response.status_code == 200
    assert configs.statuses == [(2, ConfigStatus.DEFAULT)]


def test_a_presign_hands_back_the_form_fields_verbatim(
    client: TestClient, v1_prefix: str, files: FakeOssService
) -> None:
    """前端要把 fields 原样塞进表单，多一个少一个签名都对不上。"""
    response = client.post(
        f"{v1_prefix}/resource/oss/presign",
        json={"originalName": "年报.pdf", "contentType": "application/pdf", "size": 4096},
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "token": "tok-1",
        "url": "http://127.0.0.1:9000/skroc",
        "fields": {"key": "2026/08/10/abc123.png", "policy": "p", "x-amz-signature": "s"},
        "maxBytes": 2048,
        "expiresIn": 1800,
    }
    assert files.prepared[0].original_name == "年报.pdf"


def test_confirming_takes_only_the_token(
    client: TestClient, v1_prefix: str, files: FakeOssService
) -> None:
    """收对象 key 就等于让调用方指定登记哪个对象，包括别人已经传好的那些。"""
    response = client.post(
        f"{v1_prefix}/resource/oss/confirm",
        json={"token": "tok-1", "key": "别人的/对象.png"},
    )

    assert response.status_code == 201
    assert files.confirmed == ["tok-1"]
    assert response.json()["data"]["fileName"] == "头像.png"
