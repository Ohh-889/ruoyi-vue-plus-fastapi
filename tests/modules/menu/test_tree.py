"""组树和路由翻译。纯计算，不起 app 也不连库。"""

from app.modules.menu.constants import (
    CacheMode,
    FrameMode,
    MenuType,
    MenuVisibility,
)
from app.modules.menu.tree import build_forest, build_routers, build_tree_select
from tests.modules.menu.conftest import a_menu


def test_a_child_hangs_under_its_parent() -> None:
    directory = a_menu(1, menu_type=MenuType.DIRECTORY, path="system")
    child = a_menu(100, parent_id=1, path="user")

    roots = build_forest([directory, child])

    assert roots == [directory]
    assert directory.children == [child]


def test_a_menu_whose_parent_is_missing_does_not_show_up_in_the_routes() -> None:
    """按角色过滤后父菜单没跟出来时整支不出现：挂到顶级上渲染出来的地址是错的。"""
    orphan = a_menu(100, parent_id=1, path="user")

    assert build_forest([orphan]) == []


def test_a_directory_with_children_is_always_shown_and_does_not_redirect() -> None:
    directory = a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system", icon="cog")
    child = a_menu(100, parent_id=1, name="用户管理", path="user", component="system/user/index")

    routers = build_routers(build_forest([directory, child]))

    assert len(routers) == 1
    assert routers[0].name == "System1"
    assert routers[0].path == "/system"
    assert routers[0].component == "Layout"
    assert routers[0].always_show is True
    assert routers[0].redirect == "noRedirect"
    assert [child.name for child in routers[0].children] == ["User100"]
    assert routers[0].children[0].component == "system/user/index"


def test_a_top_level_menu_is_wrapped_in_a_layout_route() -> None:
    """一级菜单要包一层：外层只占布局所以不带 meta，页面在子路由上。"""
    menu = a_menu(2, name="首页", path="index", component="system/index")

    routers = build_routers(build_forest([menu]))

    assert routers[0].path == "/"
    assert routers[0].name == "2"
    assert routers[0].meta is None
    assert len(routers[0].children) == 1
    assert routers[0].children[0].name == "Index2"
    assert routers[0].children[0].path == "index"
    assert routers[0].children[0].component == "system/index"
    assert routers[0].children[0].meta is not None
    assert routers[0].children[0].meta.title == "首页"


def test_a_top_level_directory_pointing_at_a_url_opens_in_the_inner_link_component() -> None:
    menu = a_menu(
        3,
        name="文档",
        menu_type=MenuType.DIRECTORY,
        path="https://example.com/doc",
        icon="guide",
    )

    routers = build_routers(build_forest([menu]))

    assert routers[0].path == "/"
    assert routers[0].meta is not None
    assert routers[0].meta.title == "文档"
    assert routers[0].meta.no_cache is None
    assert routers[0].children[0].path == "example/com/doc"
    assert routers[0].children[0].name == "Example/com/doc3"
    assert routers[0].children[0].component == "InnerLink"
    assert routers[0].children[0].meta is not None
    assert routers[0].children[0].meta.link == "https://example.com/doc"


def test_an_external_link_keeps_its_address_as_the_route_path() -> None:
    """标成外链的走浏览器直接打开，不套内链组件。"""
    menu = a_menu(
        4,
        menu_type=MenuType.DIRECTORY,
        path="https://example.com",
        is_frame=FrameMode.EXTERNAL,
    )

    routers = build_routers(build_forest([menu]))

    assert routers[0].path == "https://example.com"
    assert routers[0].children == []
    assert routers[0].meta is not None
    assert routers[0].meta.link == "https://example.com"


def test_a_hidden_menu_is_marked_hidden_and_carries_its_active_menu() -> None:
    directory = a_menu(1, menu_type=MenuType.DIRECTORY, path="system")
    hidden = a_menu(
        101,
        parent_id=1,
        name="分配用户",
        path="role-auth/user",
        component="system/role/authUser",
        visible=MenuVisibility.HIDDEN,
        is_cache=CacheMode.NOT_CACHED,
        remark="/system/role",
    )

    routers = build_routers(build_forest([directory, hidden]))
    child = routers[0].children[0]

    assert child.hidden is True
    assert child.meta is not None
    assert child.meta.no_cache is True
    assert child.meta.active_menu == "/system/role"
    assert child.meta.link is None


def test_a_remark_that_is_not_a_path_is_not_an_active_menu() -> None:
    menu = a_menu(1, menu_type=MenuType.DIRECTORY, path="system", remark="系统管理目录")

    routers = build_routers(build_forest([menu]))

    assert routers[0].meta is not None
    assert routers[0].meta.active_menu is None


def test_a_nested_directory_without_a_component_uses_the_parent_view() -> None:
    root = a_menu(1, menu_type=MenuType.DIRECTORY, path="system")
    nested = a_menu(2, parent_id=1, menu_type=MenuType.DIRECTORY, path="log")
    leaf = a_menu(3, parent_id=2, path="operlog", component="monitor/operlog/index")

    routers = build_routers(build_forest([root, nested, leaf]))

    assert routers[0].children[0].component == "ParentView"


def test_the_dropdown_tree_keeps_nodes_whose_parent_was_filtered_out() -> None:
    """筛选结果够不着父节点时自己当根，否则界面上是一棵少了几支的树。"""
    orphan = a_menu(100, parent_id=1, name="用户管理", order_num=3)

    nodes = build_tree_select([orphan])

    assert [(node.id, node.label, node.weight) for node in nodes] == [(100, "用户管理", 3)]


def test_the_dropdown_tree_nests_children_under_their_parent() -> None:
    directory = a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY)
    child = a_menu(100, parent_id=1, name="用户管理")

    nodes = build_tree_select([directory, child])

    assert len(nodes) == 1
    assert nodes[0].menu_type == MenuType.DIRECTORY
    assert [node.id for node in nodes[0].children] == [100]
