"""菜单管理接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。"""

from collections.abc import Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.dependencies import get_current_session
from app.modules.menu.api.deps import MenuCaller, get_menu_caller
from app.modules.menu.api.v1.schemas import RouterResponse
from app.modules.menu.constants import CacheMode, FrameMode, MenuType, MenuVisibility
from app.modules.menu.dependencies import get_menu_service
from app.modules.menu.exceptions import MenuNotFound
from app.modules.menu.listing import MenuCriteria
from app.modules.menu.service import MenuDraft, MenuTreeSelection, MenuView
from app.modules.menu.tree import MenuTreeNode, RouterMeta, RouterView
from app.shared.enums import Status
from tests.conftest import grant


def a_view(menu_id: int = 100, **overrides: object) -> MenuView:
    fields: dict[str, object] = {
        "id": menu_id,
        "menu_name": "用户管理",
        "parent_id": 1,
        "order_num": 1,
        "path": "user",
        "component": "system/user/index",
        "query_param": None,
        "is_frame": FrameMode.INTERNAL,
        "is_cache": CacheMode.CACHED,
        "menu_type": MenuType.MENU,
        "visible": MenuVisibility.VISIBLE,
        "status": Status.NORMAL,
        "perms": "system:user:list",
        "icon": "user",
        "remark": "",
        "create_dept": 103,
        "created_at": datetime(2026, 8, 5, 10, 30, 0),
    }
    fields.update(overrides)
    return MenuView(**fields)  # type: ignore[arg-type]


class FakeMenuService:
    def __init__(self) -> None:
        self.criteria: list[MenuCriteria] = []
        self.created: list[MenuDraft] = []
        self.updated: list[tuple[int, MenuDraft]] = []
        self.deleted: list[int] = []
        self.cascaded: list[Sequence[int]] = []
        self.callers: list[tuple[int, bool]] = []

    async def routers_of(self, user_id: int, *, unrestricted: bool) -> list[RouterView]:
        self.callers.append((user_id, unrestricted))
        return [
            RouterView(
                name="System1",
                path="/system",
                hidden=False,
                component="Layout",
                redirect="noRedirect",
                always_show=True,
                children=[
                    RouterView(
                        name="User100",
                        path="user",
                        hidden=False,
                        component="system/user/index",
                        meta=RouterMeta(title="用户管理", icon="user", no_cache=False),
                    )
                ],
            )
        ]

    async def list_menus(
        self, criteria: MenuCriteria, *, user_id: int, unrestricted: bool
    ) -> list[MenuView]:
        self.criteria.append(criteria)
        self.callers.append((user_id, unrestricted))
        return [a_view()]

    async def tree_select(
        self, criteria: MenuCriteria, *, user_id: int, unrestricted: bool
    ) -> list[MenuTreeNode]:
        self.criteria.append(criteria)
        self.callers.append((user_id, unrestricted))
        return [
            MenuTreeNode(
                id=1,
                parent_id=0,
                label="系统管理",
                weight=1,
                menu_type=MenuType.DIRECTORY,
                icon="system",
                visible=MenuVisibility.VISIBLE,
                status=Status.NORMAL,
                children=[
                    MenuTreeNode(
                        id=100,
                        parent_id=1,
                        label="用户管理",
                        weight=1,
                        menu_type=MenuType.MENU,
                        icon="user",
                        visible=MenuVisibility.VISIBLE,
                        status=Status.NORMAL,
                    )
                ],
            )
        ]

    async def get(self, menu_id: int) -> MenuView:
        if menu_id != 100:
            raise MenuNotFound(menu_id)
        return a_view(menu_id)

    async def role_menu_tree(
        self, role_id: int, *, user_id: int, unrestricted: bool
    ) -> MenuTreeSelection:
        menus = await self.tree_select(MenuCriteria(), user_id=user_id, unrestricted=unrestricted)
        return MenuTreeSelection(checked_keys=[100], menus=menus)

    async def package_menu_tree(self, package_id: int) -> MenuTreeSelection:
        menus = await self.tree_select(MenuCriteria(), user_id=0, unrestricted=True)
        return MenuTreeSelection(checked_keys=[], menus=menus)

    async def create(self, draft: MenuDraft) -> MenuView:
        self.created.append(draft)
        return a_view()

    async def update(self, menu_id: int, draft: MenuDraft) -> MenuView:
        self.updated.append((menu_id, draft))
        return a_view(menu_id)

    async def delete(self, menu_id: int) -> None:
        self.deleted.append(menu_id)

    async def delete_cascade(self, menu_ids: Sequence[int]) -> None:
        self.cascaded.append(menu_ids)


@pytest.fixture
def menus() -> Iterator[FakeMenuService]:
    service = FakeMenuService()
    app.dependency_overrides[get_menu_service] = lambda: service
    grant()
    app.dependency_overrides[get_menu_caller] = lambda: MenuCaller(user_id=7, is_super_admin=False)

    yield service

    app.dependency_overrides.pop(get_menu_service, None)
    app.dependency_overrides.pop(get_current_session, None)
    app.dependency_overrides.pop(get_menu_caller, None)


def test_the_router_table_leaves_out_the_fields_it_has_nothing_for(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    """前端按"有没有这个键"判断要不要嵌套，空字段必须整条不出现。"""
    response = client.get(f"{v1_prefix}/system/menu/getRouters")

    assert response.status_code == 200
    assert menus.callers == [(7, False)]
    assert response.json()["data"] == [
        {
            "name": "System1",
            "path": "/system",
            "hidden": False,
            "redirect": "noRedirect",
            "component": "Layout",
            "alwaysShow": True,
            "children": [
                {
                    "name": "User100",
                    "path": "user",
                    "hidden": False,
                    "component": "system/user/index",
                    # meta 的五个键一个不少，用不上的发 null：RuoYi 的 MetaVo 没有 @JsonInclude
                    "meta": {
                        "title": "用户管理",
                        "icon": "user",
                        "noCache": False,
                        "link": None,
                        "activeMenu": None,
                    },
                }
            ],
        }
    ]


def test_an_empty_route_query_is_not_sent_at_all() -> None:
    """`query_param` 在库里是空串而不是 null，发出去会让前端拼出一个 `?` 结尾的地址。"""
    view = RouterView(name="User100", path="user", hidden=False, component="x", query="")

    assert "query" not in RouterResponse.from_view(view).model_dump(by_alias=True)


def test_the_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/menu/list",
        params={"menuName": "用户", "menuType": "C", "visible": "0", "parentId": 1},
    )

    assert response.status_code == 200
    assert menus.criteria == [
        MenuCriteria(
            menu_name="用户",
            visible=MenuVisibility.VISIBLE,
            status=None,
            menu_type=MenuType.MENU,
            parent_id=1,
        )
    ]
    # 漏了这个的症状是租户管理员在列表里看到全平台的菜单，而模块自己的测试全绿
    assert menus.callers == [(7, False)]
    assert response.json()["data"] == [
        {
            "menuId": 100,
            "menuName": "用户管理",
            "parentId": 1,
            "orderNum": 1,
            "path": "user",
            "component": "system/user/index",
            "queryParam": None,
            # 字符串而不是数字：RuoYi 那两个字段声明成 String，前端拿 "0" / "1" 比较
            "isFrame": "1",
            "isCache": "0",
            "menuType": "C",
            "visible": "0",
            "status": "0",
            "perms": "system:user:list",
            "icon": "user",
            "remark": "",
            "createDept": 103,
            "createTime": "2026-08-05 10:30:00",
            # 恒为空，逐字段对齐 SysMenuVo；树由前端按 parentId 自己组
            "children": [],
        }
    ]


def test_the_dropdown_tree_carries_the_extra_keys_the_menu_form_needs(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.get(f"{v1_prefix}/system/menu/treeselect")

    assert response.status_code == 200
    assert menus.callers == [(7, False)]
    assert response.json()["data"] == [
        {
            "id": 1,
            "parentId": 0,
            "label": "系统管理",
            "weight": 1,
            "menuType": "M",
            "icon": "system",
            "visible": "0",
            "status": "0",
            "children": [
                {
                    "id": 100,
                    "parentId": 1,
                    "label": "用户管理",
                    "weight": 1,
                    "menuType": "C",
                    "icon": "user",
                    "visible": "0",
                    "status": "0",
                }
            ],
        }
    ]


def test_the_role_tree_comes_with_the_checked_nodes(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.get(f"{v1_prefix}/system/menu/roleMenuTreeselect/2")

    assert response.status_code == 200
    assert menus.callers == [(7, False)]
    assert response.json()["data"]["checkedKeys"] == [100]
    assert [node["id"] for node in response.json()["data"]["menus"]] == [1]


def test_a_new_package_may_be_asked_for_the_tree_alone(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    """还没保存过的套餐传 0，接口只回树。"""
    response = client.get(f"{v1_prefix}/system/menu/tenantPackageMenuTreeselect/0")

    assert response.status_code == 200
    assert response.json()["data"]["checkedKeys"] == []


def test_a_menu_id_that_is_not_a_number_does_not_reach_the_detail_route(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    """固定路径都声明在 /{menu_id} 前面，list 不能被当成菜单 id。"""
    assert client.get(f"{v1_prefix}/system/menu/list").status_code == 200
    assert client.get(f"{v1_prefix}/system/menu/treeselect").status_code == 200


def test_an_unknown_menu_answers_404(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.get(f"{v1_prefix}/system/menu/404")

    assert response.status_code == 404
    assert response.json() == {"code": "404", "msg": "菜单不存在", "data": None}


def test_a_created_menu_answers_201_with_the_stored_row(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/menu",
        json={
            "parentId": 1,
            "menuName": "用户管理",
            "orderNum": 1,
            "menuType": "C",
            "path": "user",
            "component": "system/user/index",
            "queryParam": '{"id": 1}',
            "perms": "system:user:list",
            "icon": "user",
        },
    )

    assert response.status_code == 201
    assert menus.created[0].menu_name == "用户管理"
    assert menus.created[0].query_param == '{"id": 1}'
    assert response.json()["data"]["menuId"] == 100


def test_route_params_that_are_not_a_json_object_are_rejected(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/menu",
        json={"menuName": "用户管理", "orderNum": 1, "menuType": "C", "queryParam": "id=1"},
    )

    assert response.status_code == 422
    assert menus.created == []


def test_a_permission_string_must_have_three_segments(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/menu",
        json={"menuName": "用户管理", "orderNum": 1, "menuType": "C", "perms": "system:user"},
    )

    assert response.status_code == 422


def test_an_edited_menu_takes_its_id_from_the_body(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/menu",
        json={
            "menuId": 100,
            "parentId": 1,
            "menuName": "账号管理",
            "orderNum": 2,
            "menuType": "C",
            "path": "user",
        },
    )

    assert response.status_code == 200
    assert menus.updated[0][0] == 100
    assert menus.updated[0][1].menu_name == "账号管理"


def test_a_deleted_menu_is_passed_on_by_id(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.delete(f"{v1_prefix}/system/menu/100")

    assert response.status_code == 200
    assert menus.deleted == [100]


def test_a_cascade_delete_takes_a_comma_separated_path(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.delete(f"{v1_prefix}/system/menu/cascade/1,100,101")

    assert response.status_code == 200
    assert menus.cascaded == [[1, 100, 101]]


def test_a_malformed_id_list_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, menus: FakeMenuService
) -> None:
    response = client.delete(f"{v1_prefix}/system/menu/cascade/1,abc")

    assert response.status_code == 422
    assert menus.cascaded == []
