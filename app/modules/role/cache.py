"""角色自定义数据权限部门的缓存：读、写、失效都在这里。

对应 RuoYi 的 `CacheNames.SYS_ROLE_CUSTOM`（`sys_role_custom#30d`）。和部门子树那份一样合成
一个文件，理由见 `dept/cache.py`。调用方：

- 数据权限解析（`modules/permission/data_scope.py`）调 `cached_custom_dept_ids`
- 分配数据权限、删角色（`RoleAdminService`）调 `invalidate_custom_depts_cache`

按 id 清，不像部门那样整片清：要动哪几个角色本来就在手上，没必要连累别的。RuoYi 在批量删那条
上用的是 `allEntries = true`。
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from app.infra.redis import PrefixedRedis

if TYPE_CHECKING:
    # 只用来标注参数类型。真 import 会成环：service.py 要用下面那个失效函数。
    from app.modules.role.service import RoleService

# 30 天，和 RuoYi 的 `sys_role_custom#30d` 一致。
_TTL_SECONDS = 30 * 24 * 60 * 60

_KEY_PREFIX = "sys_role_custom:"


def custom_depts_cache_key(role_id: int) -> str:
    """这个角色授权到的部门 id 缓存在哪个 key 上。断言缓存落没落时用得上。"""
    return f"{_KEY_PREFIX}{role_id}"


async def cached_custom_dept_ids(
    redis: PrefixedRedis, roles: RoleService, role_id: int
) -> list[int]:
    """角色在 `sys_role_dept` 里授权到的部门，对应 RuoYi 的 `sdss.getRoleCustom`。

    一个部门都没授权时是空列表，空结果一样缓存：这种角色本来就该被过滤成什么都看不见，不缓存
    的话它每个请求都白查一次库。
    """
    key = custom_depts_cache_key(role_id)
    cached = await redis.get_json(key)
    if cached is not None:
        return list(cached)

    dept_ids = await roles.custom_dept_ids_of(role_id)
    await redis.set_json(key, dept_ids, ex=_TTL_SECONDS)
    return dept_ids


async def invalidate_custom_depts_cache(redis: PrefixedRedis, role_ids: Collection[int]) -> None:
    """改完数据权限、删完角色之后调用。

    漏调的后果是自定义数据权限改了不生效，最长能错 30 天。
    """
    if not role_ids:
        return
    await redis.delete(*(custom_depts_cache_key(role_id) for role_id in role_ids))
