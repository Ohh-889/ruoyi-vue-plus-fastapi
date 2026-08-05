"""用户管理接口。"""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult
from app.main import app
from app.modules.auth.api.deps import get_super_admin
from app.modules.user.api.v1.schemas import UserListQuery, UserListResponse
from app.modules.user.dependencies import get_user_service
from app.modules.user.listing import UserListFilter, UserListItem
from app.shared.enums import Status


class FakeUserService:
    def __init__(self, result: PageResult[UserListItem]) -> None:
        self.result = result
        self.queries: list[UserListFilter] = []

    async def list_users(self, criteria: UserListFilter) -> PageResult[UserListItem]:
        self.queries.append(criteria)
        return self.result


def _item() -> UserListItem:
    return UserListItem(
        id=3,
        tenant_id="000000",
        dept_id=108,
        username="alice",
        nickname="爱丽丝",
        user_type="sys_user",
        email="",
        phone="",
        sex="1",
        avatar=None,
        status=Status.NORMAL,
        login_ip="10.0.0.1",
        login_date=datetime(2026, 8, 5, 8, 0, tzinfo=UTC),
        remark=None,
        created_at=datetime(2026, 8, 1, 8, 0, tzinfo=UTC),
        dept_name="研发部",
    )


def test_user_list_uses_ruoyi_filters_and_returns_the_shared_page_shape(
    client: TestClient, v1_prefix: str
) -> None:
    users = FakeUserService(PageResult(records=[_item()], total=11))
    app.dependency_overrides[get_super_admin] = lambda: object()
    app.dependency_overrides[get_user_service] = lambda: users

    try:
        response = client.get(
            f"{v1_prefix}/system/user/list",
            params={
                "pageNum": 2,
                "pageSize": 5,
                "userName": "ali",
                "nickName": "爱",
                "status": "0",
                "phonenumber": "138",
                "deptId": 100,
                "userIds": "1,2,3",
                "excludeUserIds": "2",
                "params[beginTime]": "2026-08-01T00:00:00Z",
                "params[endTime]": "2026-08-31T23:59:59Z",
                "orderByColumn": "userName,createTime",
                "isAsc": "asc,descending",
            },
        )
    finally:
        app.dependency_overrides.pop(get_super_admin, None)
        app.dependency_overrides.pop(get_user_service, None)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "0000"
    assert body["data"]["total"] == 11
    assert (body["data"]["current"], body["data"]["size"]) == (2, 5)
    assert body["data"]["records"][0] == {
        "userId": 3,
        "tenantId": "000000",
        "deptId": 108,
        "userName": "alice",
        "nickName": "爱丽丝",
        "userType": "sys_user",
        "email": "",
        "phonenumber": "",
        "sex": "1",
        "avatar": None,
        "status": "0",
        "loginIp": "10.0.0.1",
        "loginDate": "2026-08-05 08:00:00",
        "remark": None,
        "createTime": "2026-08-01 08:00:00",
        "deptName": "研发部",
        "postIds": None,
        "roleId": None,
        "roleIds": None,
        "roles": None,
    }
    criteria = users.queries[0]
    assert (criteria.page.current, criteria.page.size) == (2, 5)
    assert criteria.user_ids == (1, 2, 3)
    assert criteria.exclude_user_ids == (2,)
    assert criteria.dept_id == 100
    assert criteria.created_from == datetime(2026, 8, 1)
    assert [(item.field, item.direction) for item in criteria.sort] == [
        ("userName", "asc"),
        ("createTime", "desc"),
    ]


def test_user_list_serializes_unsafe_java_longs_as_strings() -> None:
    response = UserListResponse.from_item(
        replace(_item(), id=9_007_199_254_740_991, avatar=9_007_199_254_740_993)
    )

    assert response.user_id == "9007199254740991"
    assert response.avatar == "9007199254740993"


def test_user_list_rejects_an_invalid_id_list(client: TestClient, v1_prefix: str) -> None:
    users = FakeUserService(PageResult(records=[], total=0))
    app.dependency_overrides[get_super_admin] = lambda: object()
    app.dependency_overrides[get_user_service] = lambda: users

    try:
        response = client.get(
            f"{v1_prefix}/system/user/list",
            params={"userIds": "1,nope"},
        )
    finally:
        app.dependency_overrides.pop(get_super_admin, None)
        app.dependency_overrides.pop(get_user_service, None)

    assert response.status_code == 422
    assert users.queries == []


def test_user_list_query_rejects_a_reversed_time_range() -> None:
    with pytest.raises(ValueError, match="开始时间不能晚于结束时间"):
        UserListQuery(
            beginTime=datetime(2026, 8, 2, tzinfo=UTC),
            endTime=datetime(2026, 8, 1, tzinfo=UTC),
        )


def test_user_list_rejects_a_sort_field_outside_its_whitelist() -> None:
    with pytest.raises(ValueError, match="不支持按 password 排序"):
        UserListQuery(orderByColumn="password", isAsc="asc")
