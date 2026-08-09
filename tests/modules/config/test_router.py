"""参数配置接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。"""

from collections.abc import Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult, PageWindow
from app.main import app
from app.modules.auth.dependencies import get_current_session, get_super_admin
from app.modules.config.api.deps import get_config_service
from app.modules.config.constants import ConfigType
from app.modules.config.exceptions import ConfigNotFound
from app.modules.config.listing import ConfigCriteria
from app.modules.config.service import ConfigDraft, ConfigView


def a_view(config_id: int = 1, **overrides: object) -> ConfigView:
    fields: dict[str, object] = {
        "id": config_id,
        "config_name": "账号初始密码",
        "config_key": "sys.user.initPassword",
        "config_value": "123456",
        "config_type": ConfigType.CUSTOM,
        "remark": "初始化密码",
        "created_at": datetime(2026, 8, 5, 10, 30, 0),
    }
    fields.update(overrides)
    return ConfigView(**fields)  # type: ignore[arg-type]


class FakeConfigService:
    def __init__(self) -> None:
        self.criteria: list[ConfigCriteria] = []
        self.pages: list[PageWindow] = []
        self.created: list[ConfigDraft] = []
        self.updated: list[tuple[int, ConfigDraft]] = []
        self.updated_by_key: list[tuple[str, str]] = []
        self.deleted: list[Sequence[int]] = []
        self.read_keys: list[str] = []
        self.refreshed = 0

    async def list_configs(
        self, criteria: ConfigCriteria, page: PageWindow
    ) -> PageResult[ConfigView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[a_view()], total=1)

    async def get(self, config_id: int) -> ConfigView:
        if config_id != 1:
            raise ConfigNotFound(config_id)
        return a_view(config_id)

    async def value_of(self, config_key: str) -> str:
        self.read_keys.append(config_key)
        return "123456" if config_key == "sys.user.initPassword" else ""

    async def create(self, draft: ConfigDraft) -> ConfigView:
        self.created.append(draft)
        return a_view()

    async def update(self, config_id: int, draft: ConfigDraft) -> ConfigView:
        self.updated.append((config_id, draft))
        return a_view(config_id)

    async def update_value(self, config_key: str, config_value: str) -> ConfigView:
        self.updated_by_key.append((config_key, config_value))
        return a_view(config_value=config_value)

    async def delete(self, config_ids: Sequence[int]) -> None:
        self.deleted.append(config_ids)

    async def refresh_cache(self) -> None:
        self.refreshed += 1


class Session:
    user_id = 1
    tenant_id = "000000"


@pytest.fixture
def configs() -> Iterator[FakeConfigService]:
    service = FakeConfigService()
    app.dependency_overrides[get_config_service] = lambda: service
    app.dependency_overrides[get_super_admin] = Session
    app.dependency_overrides[get_current_session] = Session

    yield service

    app.dependency_overrides.clear()


def test_the_list_returns_the_table_envelope(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.get(f"{v1_prefix}/system/config/list")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "0000"
    assert body["data"]["total"] == 1
    assert body["data"]["records"][0]["configKey"] == "sys.user.initPassword"


def test_the_list_passes_the_filters_through(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    client.get(
        f"{v1_prefix}/system/config/list",
        params={"configName": "密码", "configKey": "initPassword", "configType": "N"},
    )

    assert configs.criteria[0].config_name == "密码"
    assert configs.criteria[0].config_key == "initPassword"
    assert configs.criteria[0].config_type == ConfigType.CUSTOM


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/config/list",
        params={"orderByColumn": "remark", "isAsc": "asc"},
    )

    assert response.status_code == 422
    assert configs.criteria == []


def test_reading_a_value_by_key_returns_a_bare_string(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.get(f"{v1_prefix}/system/config/configKey/sys.user.initPassword")

    assert response.status_code == 200
    assert response.json()["data"] == "123456"
    assert configs.read_keys == ["sys.user.initPassword"]


def test_a_key_nobody_configured_is_an_empty_string_not_a_404(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    """调用方多半是 `if 值 == "true"` 这类判断，404 会让整条业务路径挂在配置上。"""
    response = client.get(f"{v1_prefix}/system/config/configKey/sys.typo")

    assert response.status_code == 200
    assert response.json()["data"] == ""


def test_a_key_the_pattern_would_reject_can_still_be_read(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    """接管一个已经装了怪键名的库时，那些参数仍然读得出来。写入那两条才卡格式。"""
    response = client.get(f"{v1_prefix}/system/config/configKey/8 odd key")

    assert response.status_code == 200
    assert configs.read_keys == ["8 odd key"]


def test_creating_a_config_reports_201(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/config",
        json={
            "configName": "账号初始密码",
            "configKey": "sys.user.initPassword",
            "configValue": "123456",
        },
    )

    assert response.status_code == 201
    assert configs.created[0].config_key == "sys.user.initPassword"
    assert configs.created[0].config_type == ConfigType.CUSTOM


def test_a_key_with_a_wildcard_in_it_is_refused(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    """键名会拼进 redis 的缓存 key，通配符会让按模式清缓存那条路径误伤别的 key。"""
    response = client.post(
        f"{v1_prefix}/system/config",
        json={"configName": "开关", "configKey": "sys.*", "configValue": "1"},
    )

    assert response.status_code == 422
    assert configs.created == []


def test_updating_a_config_passes_the_id_and_the_draft(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/config",
        json={
            "configId": 7,
            "configName": "账号初始密码",
            "configKey": "sys.user.initPassword",
            "configValue": "654321",
            "configType": "Y",
        },
    )

    assert response.status_code == 200
    assert configs.updated[0][0] == 7
    assert configs.updated[0][1].config_value == "654321"
    assert configs.updated[0][1].config_type == ConfigType.BUILTIN


def test_update_by_key_only_takes_a_key_and_a_value(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/config/updateByKey",
        json={"configKey": "sys.user.initPassword", "configValue": "654321"},
    )

    assert response.status_code == 200
    assert configs.updated_by_key == [("sys.user.initPassword", "654321")]
    assert response.json()["data"]["configValue"] == "654321"


def test_update_by_key_is_not_read_as_a_config_id(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    """PUT `/updateByKey` 和 PUT `` 是两条路径，声明顺序反了这条会 422。"""
    response = client.put(
        f"{v1_prefix}/system/config/updateByKey",
        json={"configKey": "sys.x", "configValue": "1"},
    )

    assert response.status_code == 200


def test_deleting_takes_a_comma_separated_list(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.delete(f"{v1_prefix}/system/config/1,2,3")

    assert response.status_code == 200
    assert configs.deleted == [[1, 2, 3]]


def test_a_malformed_id_list_is_refused_before_the_service(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.delete(f"{v1_prefix}/system/config/1,abc")

    assert response.status_code == 422
    assert configs.deleted == []


def test_refresh_cache_is_not_read_as_an_id_list(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    """`/refreshCache` 声明在 `/{configIds}` 前面，反过来的话它会被当成一串 id 然后 422。"""
    response = client.delete(f"{v1_prefix}/system/config/refreshCache")

    assert response.status_code == 200
    assert configs.refreshed == 1
    assert configs.deleted == []


def test_the_detail_returns_the_ruoyi_field_names(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.get(f"{v1_prefix}/system/config/1")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "configId": 1,
        "configName": "账号初始密码",
        "configKey": "sys.user.initPassword",
        "configValue": "123456",
        "configType": "N",
        "remark": "初始化密码",
        "createTime": "2026-08-05 10:30:00",
    }


def test_an_unknown_id_is_a_404_with_a_fixed_message(
    client: TestClient, v1_prefix: str, configs: FakeConfigService
) -> None:
    response = client.get(f"{v1_prefix}/system/config/404")

    assert response.status_code == 404
    assert response.json()["msg"] == "参数不存在"
