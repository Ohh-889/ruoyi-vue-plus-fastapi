"""部门子树的缓存：读、写、失效都在这里。

对应 RuoYi 的 `CacheNames.SYS_DEPT_AND_CHILD`（`sys_dept_and_child#30d`）。RuoYi 那边读写在
`ISysDataScopeService.getDeptAndChild` 的 `@Cacheable` 上、失效在 `SysDeptServiceImpl` 的
`@CacheEvict` 上，隔着两个类；那是 Spring 注解摆出来的位置，照抄会让"这份缓存什么时候新、什么
时候旧"要翻两个模块才说得清。这里合成一个文件，调用方各取所需：

- 数据权限解析（`modules/permission/data_scope.py`）调 `cached_subtree_ids`
- 部门增删改（`DeptAdminService`）调 `invalidate_subtree_cache`

写操作一次清光所有部门的子树，不是只清动过的那一个：移动部门会改掉它全部子孙的 ancestors，
那些子孙各自的子树跟着变，算出受影响的 key 比重算一遍还贵。RuoYi 的 `allEntries = true` 是
同一个判断。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.infra.redis import PrefixedRedis

if TYPE_CHECKING:
    # 只用来标注参数类型。真 import 会成环：service.py 要用下面那个失效函数。
    from app.modules.dept.service import DeptService

# 30 天，和 RuoYi 的 `sys_dept_and_child#30d` 一致。新鲜度靠失效保证，TTL 只兜底那些因为进程
# 被杀而没跑到失效那一步的情况。
_TTL_SECONDS = 30 * 24 * 60 * 60

_KEY_PREFIX = "sys_dept_and_child:"


def subtree_cache_key(dept_id: int) -> str:
    """这个部门的子树 id 缓存在哪个 key 上。断言缓存落没落时用得上。"""
    return f"{_KEY_PREFIX}{dept_id}"


async def cached_subtree_ids(redis: PrefixedRedis, depts: DeptService, dept_id: int) -> list[int]:
    """本部门和它的全部子孙，对应 RuoYi 的 `sdss.getDeptAndChild`。

    部门不存在或已删除时是空列表，空结果一样缓存：不缓存的话这种情况每个请求都白查一次库。
    """
    key = subtree_cache_key(dept_id)
    cached = await redis.get_json(key)
    if cached is not None:
        return list(cached)

    dept_ids = await depts.subtree_ids(dept_id)
    await redis.set_json(key, dept_ids, ex=_TTL_SECONDS)
    return dept_ids


async def invalidate_subtree_cache(redis: PrefixedRedis) -> int:
    """部门增删改之后调用，清掉所有部门的子树缓存，返回清掉几个。

    漏调的后果是调整完组织架构之后，数据权限按旧的树算，最长能错 30 天。
    """
    return await redis.delete_by_pattern(f"{_KEY_PREFIX}*")
