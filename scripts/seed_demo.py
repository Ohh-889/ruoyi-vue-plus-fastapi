"""造演示数据：租户套餐、租户、部门树、岗位、六种数据范围的角色，以及绑好这一切的用户。

**不是迁移。** 迁移每个环境都会跑、而且只跑一遍，演示数据写进去等于往生产插假账号，还没法
换个量级重来。这个脚本可以反复跑，`--reset` 把上一轮造的清掉再造。

## 怎么用

```bash
uv run python scripts/seed_demo.py                  # 造一轮（已经造过会先提示用 --reset）
uv run python scripts/seed_demo.py --reset          # 清掉上一轮造的，重新造
uv run python scripts/seed_demo.py --reset-only     # 只清，不造
uv run python scripts/seed_demo.py --tenants 10 --users-per-tenant 100
```

## 怎么认出"上一轮造的"

删数据不能靠猜，所以生成的行全部带标记，`--reset` 只删带标记的：

| 表 | 标记 |
| --- | --- |
| `sys_tenant` / `sys_tenant_package` | `remark = 'seed-demo'` |
| 新租户名下的部门/岗位/角色/用户 | 整个租户编号一起删，不用逐行标 |
| 默认租户里的角色 | `role_key` 以 `demo_` 开头 |
| 默认租户里的岗位 | `post_code` 以 `DEMO_` 开头 |
| 默认租户里的用户 | `username` 以 `demo_` 开头 |

默认租户 000000 里的既有数据（admin、原有部门树、原有角色）一行都不动：它是初始化脚本灌的
基线，删了服务就登不进去了。

## 几个绕不开的坑

**租户上下文一定要开。** `sys_user` / `sys_dept` 这些继承 `TenantBase` 的表，ORM 的
`delete()` 会自动补租户条件，但**没有上下文时一个条件都不补**（见 `infra/db/scoping.py`）。
在上下文外面跑一条删除等于删全表，所以这里每一段读写都裹在 `tenant_scope()` 里。

**密码只哈希一次。** bcrypt cost 12 一次 176ms，一个账号算一次的话几百个账号要跑几分钟，
而且是同步 CPU，整个事件循环卡住。所有生成账号共用同一个哈希串，和用户导入那条路一样。

**开通租户走真实用例，不自己拼表。** `TenantAdminService.create` 会连带建根部门、管理员角色、
管理员账号，再把默认租户的字典和参数复制过去。自己插几行 `sys_tenant` 造出来的租户是登不
进去的空壳，而"登进去看看权限对不对"正是造这批数据的目的。
"""

from __future__ import annotations

import argparse
import asyncio
import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bootstrap import configure_process
from app.config import get_settings
from app.core.security import hash_password
from app.core.tenant import DEFAULT_TENANT_ID, tenant_scope
from app.infra.db import close_engine, get_session_factory
from app.infra.db.identity import Operator, operator_scope
from app.infra.db.scoping import install_audit_filling, install_tenant_scoping
from app.infra.redis import close_redis_client, get_redis_client
from app.modules.config.models import Config
from app.modules.config.provisioning import get_config_provisioning
from app.modules.dept.models import Dept
from app.modules.dept.provisioning import get_dept_provisioning
from app.modules.dict.models import DictData, DictType
from app.modules.dict.provisioning import get_dict_provisioning
from app.modules.menu.models import Menu
from app.modules.post.models import Post
from app.modules.role.constants import DataScope
from app.modules.role.models import Role, RoleDept, RoleMenu
from app.modules.role.provisioning import get_role_provisioning
from app.modules.tenant.dto import TenantCreation, TenantDraft
from app.modules.tenant.models import Tenant, TenantPackage
from app.modules.tenant.provisioning import TenantProvisioner
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantAdminService
from app.modules.user.models import User, UserPost, UserRole
from app.modules.user.provisioning import get_user_provisioning
from app.shared.enums import Status

logger = structlog.get_logger(__name__)

# 生成行的标记。`--reset` 只删带它的行，不碰初始化脚本灌的基线数据。
SEED_MARK = "seed-demo"
# 默认租户里生成的行的前缀。那家租户不能整个删，只能按前缀认。
DEMO_PREFIX = "demo_"
DEMO_POST_PREFIX = "DEMO_"

# 所有生成账号的登录密码。哈希只算一次，见模块 docstring。
DEMO_PASSWORD = "123456"
# 每家租户的管理员账号名。账号名的唯一性是租户内的，各家都叫 admin 不冲突。
TENANT_ADMIN_USERNAME = "admin"

# 随机数据的种子。定死是为了让两次运行生成同一批人名，出问题时对得上。
RANDOM_SEED = 20260814

_SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡林郭何高罗郑梁谢宋唐许韩冯邓曹"
_GIVEN_NAMES = "伟芳娜敏静秀丽强磊洋勇军杰娟涛明超霞平刚桂英华健世昌智辉群婷玉萍红娥玲芬"

# 企业名同时是租户的公司名和根部门名，用例里会校验公司名不重复，所以够用就行不循环取。
_COMPANY_NAMES = (
    "星海科技",
    "云图信息",
    "恒通物流",
    "蓝鲸网络",
    "智联数据",
    "远航实业",
    "九州软件",
    "天工智能",
    "长风传媒",
    "海纳生物",
)
_BRANCH_NAMES = ("华东分公司", "华南分公司", "华北分公司", "西南分公司")
_DEPT_NAMES = ("研发部", "产品部", "测试部", "运维部", "市场部", "销售部", "财务部", "人事部")
_POSTS = (
    ("CTO", "首席技术官"),
    ("PM", "项目经理"),
    ("DEV", "研发工程师"),
    ("QA", "测试工程师"),
    ("OPS", "运维工程师"),
    ("SALE", "销售专员"),
    ("FIN", "财务专员"),
    ("HR", "人事专员"),
)


@dataclass(frozen=True, slots=True)
class RoleSpec:
    """一个要造的角色。六种数据范围各一个，登进去就能逐个验证过滤条件。

    `menu_scope` 决定给它绑哪一档菜单："full" 是套餐里的全部，"readonly" 只给几个查询页，
    用来验证权限码和数据范围是两件独立的事。
    """

    key: str
    name: str
    data_scope: DataScope
    menu_scope: str


_ROLE_SPECS = (
    RoleSpec("all", "全部数据", DataScope.ALL, "full"),
    RoleSpec("custom", "自定义部门", DataScope.CUSTOM, "full"),
    RoleSpec("dept", "本部门", DataScope.DEPARTMENT, "readonly"),
    RoleSpec("dept_below", "本部门及以下", DataScope.DEPARTMENT_AND_BELOW, "full"),
    RoleSpec("self", "仅本人", DataScope.SELF, "readonly"),
    RoleSpec(
        "dept_below_self",
        "本部门及以下或本人",
        DataScope.DEPARTMENT_AND_BELOW_OR_SELF,
        "readonly",
    ),
)

# 套餐档次 -> 顶层菜单 id。子菜单和按钮由 `_collect_subtree` 顺着 parent_id 收。
# 租户管理那一支（6）任何套餐都不能给：套餐是用来限定租户能用什么的，给了等于让租户自己
# 能改自己的套餐。菜单模块的 `package_menu_tree` 也是这么排除的。
_PACKAGE_SPECS = (
    ("基础版", (100, 101, 103, 104)),
    ("专业版", (100, 101, 102, 103, 104, 105, 106, 107)),
    ("旗舰版", (1, 2)),
)
# 只读角色拿这几支：用户、角色、部门、岗位的查询页。
_READONLY_MENU_ROOTS = (100, 101, 103, 104)
_TENANT_MANAGEMENT_ROOT = 6


def _menu_children(menus: Sequence[Menu]) -> dict[int, list[Menu]]:
    children: dict[int, list[Menu]] = defaultdict(list)
    for menu in menus:
        children[menu.parent_id].append(menu)
    return children


def _collect_subtree(children: dict[int, list[Menu]], roots: Sequence[int]) -> list[int]:
    """收 roots 这几支的全部菜单 id，含它们自己和所有后代（目录、页面、按钮）。"""
    collected: list[int] = []
    stack = list(roots)
    while stack:
        menu_id = stack.pop()
        collected.append(menu_id)
        stack.extend(child.id for child in children[menu_id])
    return sorted(collected)


def _parents_of(menus: Sequence[Menu], menu_ids: Sequence[int]) -> list[int]:
    """把这批菜单的祖先补进来。缺了父目录的话，前端那棵路由树整支匹配不上，菜单不出现。"""
    by_id = {menu.id: menu for menu in menus}
    result = set(menu_ids)
    for menu_id in menu_ids:
        current = by_id.get(menu_id)
        while current is not None and current.parent_id:
            result.add(current.parent_id)
            current = by_id.get(current.parent_id)
    return sorted(result)


class DemoDataFactory:
    """一家租户内部的部门、岗位、角色、用户。

    每个方法都假定调用方已经开好了 `tenant_scope`，自己不再传 tenant_id：这些表继承
    `TenantBase`，归属由 `infra/db/scoping.py` 的监听器按上下文填。
    """

    def __init__(self, session: AsyncSession, rng: random.Random, password_hash: str) -> None:
        self._session = session
        self._rng = rng
        self._password_hash = password_hash

    async def create_dept_tree(self, root: Dept) -> list[Dept]:
        """在根部门下面铺两层：3 个分公司，每个分公司 3 个部门。返回新建的那些。

        父子关系一律走 `attach_to`，不自己拼 `ancestors`：那一列和 `parent_id` 只能一起改，
        而数据权限的"本部门及以下"是拿它做前缀匹配的，拼错了两边都不报错，表现是那个角色
        只看得见自己一层。
        """
        branches: list[Dept] = []
        for order, name in enumerate(self._rng.sample(_BRANCH_NAMES, 3), start=1):
            branch = Dept(dept_name=name, order_num=order, status=Status.NORMAL)
            branch.attach_to(root)
            branches.append(branch)
        self._session.add_all(branches)
        await self._session.flush()

        leaves: list[Dept] = []
        for branch in branches:
            for order, name in enumerate(self._rng.sample(_DEPT_NAMES, 3), start=1):
                leaf = Dept(dept_name=name, order_num=order, status=Status.NORMAL)
                leaf.attach_to(branch)
                leaves.append(leaf)
        self._session.add_all(leaves)
        await self._session.flush()
        return [*branches, *leaves]

    async def create_posts(self, depts: Sequence[Dept], *, prefixed: bool) -> list[Post]:
        """每个部门一个岗位，轮着从岗位表里取。

        `prefixed` 只对默认租户开：那家租户不能整个删，`--reset` 靠 `DEMO_` 前缀认出生成的行。
        """
        prefix = DEMO_POST_PREFIX if prefixed else ""
        posts: list[Post] = []
        for index, dept in enumerate(depts):
            code, name = _POSTS[index % len(_POSTS)]
            posts.append(
                Post(
                    dept_id=dept.id,
                    post_code=f"{prefix}{code}_{dept.id}",
                    post_name=name,
                    post_sort=index + 1,
                    status=Status.NORMAL,
                    remark=SEED_MARK,
                )
            )
        self._session.add_all(posts)
        await self._session.flush()
        return posts

    async def create_roles(
        self,
        *,
        depts: Sequence[Dept],
        full_menu_ids: Sequence[int],
        readonly_menu_ids: Sequence[int],
        prefixed: bool,
    ) -> list[Role]:
        """六种数据范围各建一个角色，绑好菜单；自定义那个再绑几个部门。"""
        prefix = DEMO_PREFIX if prefixed else ""
        roles = [
            Role(
                role_name=spec.name,
                role_key=f"{prefix}{spec.key}",
                role_sort=index + 2,  # 1 留给管理员角色
                data_scope=spec.data_scope,
                status=Status.NORMAL,
                remark=SEED_MARK,
            )
            for index, spec in enumerate(_ROLE_SPECS)
        ]
        self._session.add_all(roles)
        await self._session.flush()

        bindings: list[RoleMenu] = []
        for role, spec in zip(roles, _ROLE_SPECS, strict=True):
            menu_ids = full_menu_ids if spec.menu_scope == "full" else readonly_menu_ids
            bindings.extend(RoleMenu(role_id=role.id, menu_id=menu_id) for menu_id in menu_ids)
        self._session.add_all(bindings)

        # 自定义范围的角色不绑部门就什么都看不见，那样测出来的"看不见"分不清是配置漏了还是
        # 过滤条件写错了。挑三个叶子部门，正好能验证它和"本部门及以下"的差别。
        custom_role = roles[_ROLE_SPECS.index(next(s for s in _ROLE_SPECS if s.key == "custom"))]
        for dept in self._rng.sample(list(depts), min(3, len(depts))):
            self._session.add(RoleDept(role_id=custom_role.id, dept_id=dept.id))

        await self._session.flush()
        return roles

    async def create_users(
        self,
        *,
        count: int,
        depts: Sequence[Dept],
        posts: Sequence[Post],
        roles: Sequence[Role],
        prefixed: bool,
    ) -> list[User]:
        """按部门轮流铺用户，每人一个角色一个岗位。

        角色也是轮着给，保证六种数据范围每种都有人用得上；只有一种范围有人的话，另外五种
        的过滤条件永远跑不到。
        """
        prefix = DEMO_PREFIX if prefixed else ""
        posts_by_dept: dict[int, list[Post]] = defaultdict(list)
        for post in posts:
            posts_by_dept[post.dept_id].append(post)

        users: list[User] = []
        for index in range(count):
            dept = depts[index % len(depts)]
            surname = self._rng.choice(_SURNAMES)
            given = "".join(self._rng.sample(_GIVEN_NAMES, self._rng.choice((1, 2))))
            serial = f"{index + 1:03d}"
            user = User(
                dept_id=dept.id,
                username=f"{prefix}u{serial}",
                nickname=f"{surname}{given}",
                # 邮箱和手机号在租户内唯一（uq_sys_user_tenant_id_email / _phonenumber），
                # 拿序号当唯一段，别用随机数：撞了要整批回滚。
                email=f"{prefix}u{serial}@demo.local",
                phonenumber=f"13{index + 1:09d}",
                sex=str(index % 2),
                # 每 12 个停一个，用来验证列表的状态筛选和登录时的停用拦截。
                status=Status.DISABLED if index % 12 == 11 else Status.NORMAL,
                remark=SEED_MARK,
            )
            user.password = self._password_hash
            users.append(user)
        self._session.add_all(users)
        await self._session.flush()

        for index, user in enumerate(users):
            self._session.add(UserRole(user_id=user.id, role_id=roles[index % len(roles)].id))
            dept_posts = posts_by_dept.get(user.dept_id or 0)
            if dept_posts:
                self._session.add(UserPost(user_id=user.id, post_id=dept_posts[0].id))
        await self._session.flush()
        return users


def _build_tenant_admin_service(session: AsyncSession) -> TenantAdminService:
    """照 `app/modules/tenant/api/deps.py` 那张对象图装一遍，五个上下文共用同一个会话。

    这些工厂函数的参数只是 `Annotated[..., Depends(...)]` 的别名，脱离 FastAPI 直接传实参
    调用是合法的，不用把整个依赖解析搬过来。
    """
    redis = get_redis_client()
    roles = get_role_provisioning(session)
    provisioner = TenantProvisioner(
        get_dept_provisioning(session),
        roles,
        get_user_provisioning(session),
        get_dict_provisioning(session, redis),
        get_config_provisioning(session, redis),
        source_tenant_id=DEFAULT_TENANT_ID,
    )
    return TenantAdminService(
        session,
        TenantRepository(session),
        TenantPackageRepository(session),
        provisioner,
        roles,
    )


async def _load_menu_sets(session: AsyncSession) -> tuple[dict[str, list[int]], list[int]]:
    """算出三档套餐各含哪些菜单，外加只读角色那一档。"""
    menus = list((await session.scalars(select(Menu))).all())
    children = _menu_children(menus)
    tenant_branch = set(_collect_subtree(children, [_TENANT_MANAGEMENT_ROOT]))

    packages: dict[str, list[int]] = {}
    for name, roots in _PACKAGE_SPECS:
        ids = _parents_of(menus, _collect_subtree(children, roots))
        packages[name] = [menu_id for menu_id in ids if menu_id not in tenant_branch]

    readonly = _parents_of(menus, _collect_subtree(children, _READONLY_MENU_ROOTS))
    return packages, readonly


async def _create_packages(
    session: AsyncSession, menu_sets: dict[str, list[int]]
) -> list[TenantPackage]:
    packages = [
        TenantPackage(
            package_name=name,
            menu_ids=",".join(str(menu_id) for menu_id in menu_ids),
            menu_check_strictly=True,
            status=Status.NORMAL,
            remark=SEED_MARK,
        )
        for name, menu_ids in menu_sets.items()
    ]
    session.add_all(packages)
    await session.flush()
    return packages


async def _seed_tenant_internals(
    session: AsyncSession,
    factory: DemoDataFactory,
    *,
    tenant_id: str,
    depts: Sequence[Dept],
    package_menu_ids: Sequence[int],
    readonly_menu_ids: Sequence[int],
    user_count: int,
    prefixed: bool,
) -> dict[str, int]:
    """一家租户内部的岗位、角色、用户。调用方负责开租户上下文和操作者上下文，并备好部门。"""
    posts = await factory.create_posts(depts, prefixed=prefixed)
    roles = await factory.create_roles(
        depts=depts,
        full_menu_ids=package_menu_ids,
        readonly_menu_ids=readonly_menu_ids,
        prefixed=prefixed,
    )
    users = await factory.create_users(
        count=user_count, depts=depts, posts=posts, roles=roles, prefixed=prefixed
    )
    logger.info(
        "租户数据已生成",
        tenant_id=tenant_id,
        depts=len(depts),
        posts=len(posts),
        roles=len(roles),
        users=len(users),
    )
    return {"depts": len(depts), "posts": len(posts), "roles": len(roles), "users": len(users)}


async def _seed_default_tenant(
    session: AsyncSession, factory: DemoDataFactory, readonly_menu_ids: Sequence[int]
) -> dict[str, int]:
    """默认租户只加岗位、角色、用户，**一个部门都不建**，挂在它现成的部门树上。

    两个理由。一是那棵树是初始化脚本灌好的组织架构，再铺一层只会让它变成两套并存的结构。
    二是 `--reset` 删不掉：这家租户不能整个删，只能按行认，而 `sys_dept` 没有 remark 列，
    唯一能认的只剩部门名 —— 而库里已经有叫"研发部""财务部""人事部"的部门，按名字删会把
    别人的部门连人一起带走。不建就不用删。

    菜单给全套（含租户管理那一支）：默认租户是平台方，本来就该管得了租户。
    """
    with tenant_scope(DEFAULT_TENANT_ID):
        depts = list(
            (await session.scalars(select(Dept).where(Dept.parent_id != 0).order_by(Dept.id))).all()
        )
        if not depts:
            raise RuntimeError("默认租户没有部门树，先跑 alembic upgrade head")

        all_menu_ids = list((await session.scalars(select(Menu.id))).all())
        with operator_scope(Operator(user_id=1, dept_id=depts[0].id)):
            return await _seed_tenant_internals(
                session,
                factory,
                tenant_id=DEFAULT_TENANT_ID,
                depts=depts,
                package_menu_ids=all_menu_ids,
                readonly_menu_ids=readonly_menu_ids,
                user_count=20,
                prefixed=True,
            )


async def _seed_tenants(
    session: AsyncSession,
    factory: DemoDataFactory,
    *,
    packages: Sequence[TenantPackage],
    menu_sets: dict[str, list[int]],
    readonly_menu_ids: Sequence[int],
    count: int,
    users_per_tenant: int,
) -> list[str]:
    """开通 count 家租户，每家配一个套餐，再往里填数据。"""
    service = _build_tenant_admin_service(session)
    tenant_ids: list[str] = []

    for index in range(count):
        package = packages[index % len(packages)]
        company = _COMPANY_NAMES[index % len(_COMPANY_NAMES)]
        draft = TenantDraft(
            contact_user_name=f"{company}管理员",
            contact_phone=f"1590000{index + 1:04d}",
            company_name=company,
            intro=f"{company}（演示数据）",
            remark=SEED_MARK,
            status=Status.NORMAL,
        )
        # 走真实用例：建租户行 + 根部门 + 管理员角色 + 管理员账号 + 复制字典和参数。
        # 它自己 commit，所以每家租户是一个独立事务，中途失败不影响已经建好的那几家。
        view = await service.create(
            TenantCreation(
                draft=draft,
                package_id=package.id,
                username=TENANT_ADMIN_USERNAME,
                password=DEMO_PASSWORD,
            )
        )
        tenant_ids.append(view.tenant_id)

        with tenant_scope(view.tenant_id):
            root = (
                await session.scalars(select(Dept).where(Dept.parent_id == 0).order_by(Dept.id))
            ).one()
            admin = (
                await session.scalars(
                    select(User).where(User.username == TENANT_ADMIN_USERNAME).order_by(User.id)
                )
            ).one()
            # 租户内部的数据算这家租户的管理员建的，审计列因此指向他自己的部门，
            # 而不是发起脚本的那个平台超管。
            with operator_scope(Operator(user_id=admin.id, dept_id=root.id)):
                depts = await factory.create_dept_tree(root)
                await _seed_tenant_internals(
                    session,
                    factory,
                    tenant_id=view.tenant_id,
                    depts=depts,
                    package_menu_ids=menu_sets[package.package_name or ""],
                    readonly_menu_ids=readonly_menu_ids,
                    user_count=users_per_tenant,
                    prefixed=False,
                )
            await session.commit()

    return tenant_ids


async def _reset(session: AsyncSession) -> None:
    """把上一轮造的清掉。只删带标记的行，认标记的规则见模块 docstring。"""
    tenants = list((await session.scalars(select(Tenant).where(Tenant.remark == SEED_MARK))).all())
    for tenant in tenants:
        # 每一段都必须在租户上下文里：这些表的 ORM delete 在没有上下文时一个条件都不补，
        # 那就是删全表。
        with tenant_scope(tenant.tenant_id):
            user_ids = list((await session.scalars(select(User.id))).all())
            role_ids = list((await session.scalars(select(Role.id))).all())
            if user_ids:
                await session.execute(delete(UserRole).where(UserRole.user_id.in_(user_ids)))
                await session.execute(delete(UserPost).where(UserPost.user_id.in_(user_ids)))
            if role_ids:
                await session.execute(delete(RoleMenu).where(RoleMenu.role_id.in_(role_ids)))
                await session.execute(delete(RoleDept).where(RoleDept.role_id.in_(role_ids)))
            for model in (User, Role, Post, Dept, DictData, DictType, Config):
                await session.execute(delete(model))
        await session.delete(tenant)

    # 默认租户里的只能按前缀认，那家租户的基线数据不能碰。
    with tenant_scope(DEFAULT_TENANT_ID):
        demo_users = select(User.id).where(User.username.startswith(DEMO_PREFIX))
        demo_roles = select(Role.id).where(Role.role_key.startswith(DEMO_PREFIX))
        demo_user_ids = list((await session.scalars(demo_users)).all())
        demo_role_ids = list((await session.scalars(demo_roles)).all())
        if demo_user_ids:
            await session.execute(delete(UserRole).where(UserRole.user_id.in_(demo_user_ids)))
            await session.execute(delete(UserPost).where(UserPost.user_id.in_(demo_user_ids)))
            await session.execute(delete(User).where(User.id.in_(demo_user_ids)))
        if demo_role_ids:
            await session.execute(delete(RoleMenu).where(RoleMenu.role_id.in_(demo_role_ids)))
            await session.execute(delete(RoleDept).where(RoleDept.role_id.in_(demo_role_ids)))
            await session.execute(delete(Role).where(Role.id.in_(demo_role_ids)))
        await session.execute(delete(Post).where(Post.post_code.startswith(DEMO_POST_PREFIX)))
        # 这里没有删部门那一段：默认租户本来就一个部门都不建，见 `_seed_default_tenant`。

    await session.execute(delete(TenantPackage).where(TenantPackage.remark == SEED_MARK))
    await session.commit()
    logger.info("上一轮生成的数据已清除", tenants=len(tenants))


async def _has_previous_run(session: AsyncSession) -> bool:
    return (
        await session.scalar(select(Tenant.id).where(Tenant.remark == SEED_MARK).limit(1))
    ) is not None


async def _run(args: argparse.Namespace) -> None:
    settings = get_settings()
    if not settings.tenant_enabled:
        raise RuntimeError("TENANT_ENABLED=false，造出来的租户数据不会被隔离，先打开再跑")

    install_audit_filling()
    install_tenant_scoping()

    session_factory = get_session_factory()
    rng = random.Random(RANDOM_SEED)

    async with session_factory() as session:
        if args.reset or args.reset_only:
            await _reset(session)
        if args.reset_only:
            return
        if await _has_previous_run(session):
            raise RuntimeError("已经造过一轮了，想重来加 --reset")

        # 整个脚本只算这一次 bcrypt，见模块 docstring。
        password_hash = hash_password(DEMO_PASSWORD)
        factory = DemoDataFactory(session, rng, password_hash)

        menu_sets, readonly_menu_ids = await _load_menu_sets(session)
        packages = await _create_packages(session, menu_sets)
        await session.commit()

        default_stats = await _seed_default_tenant(session, factory, readonly_menu_ids)
        await session.commit()

        tenant_ids = await _seed_tenants(
            session,
            factory,
            packages=packages,
            menu_sets=menu_sets,
            readonly_menu_ids=readonly_menu_ids,
            count=args.tenants,
            users_per_tenant=args.users_per_tenant,
        )

    logger.info(
        "演示数据生成完毕",
        packages=len(packages),
        tenants=len(tenant_ids),
        tenant_ids=tenant_ids,
        default_tenant_users=default_stats["users"],
        password=DEMO_PASSWORD,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="造演示数据：多租户 + 部门 + 岗位 + 角色 + 用户")
    parser.add_argument("--tenants", type=int, default=5, help="新建几家租户，默认 5")
    parser.add_argument(
        "--users-per-tenant", type=int, default=40, help="每家租户几个用户，默认 40"
    )
    parser.add_argument("--reset", action="store_true", help="先清掉上一轮生成的再造")
    parser.add_argument("--reset-only", action="store_true", help="只清，不造")
    return parser.parse_args()


async def _main() -> None:
    configure_process()
    try:
        await _run(_parse_args())
    finally:
        # 顺序和 lifespan 一致：先关 redis 再关引擎。
        await close_redis_client()
        await close_engine()


if __name__ == "__main__":
    asyncio.run(_main())
