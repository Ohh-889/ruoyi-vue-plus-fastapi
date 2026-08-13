"""用户模块要向外打听、要别人替它做的事。

建号和授权时得先确认勾中的角色、岗位是真实存在、而且能挂到这个人身上的；换头像时字节要落进
对象存储。三张表都不是本模块的，所以只声明要什么，实现由 role、post、oss 三个模块给
（`api/deps.py` 里接上）。

这里破例建了端口，不是为了对称：那三个模块装配自己的 service 时都要用到 `UserService`
（角色和岗位要判人，文件列表要把上传人 id 显示成账号名），本模块再去 import 它们的 service
就成环了，测试里连对象都构造不出来。端口把这条边掐断成单向。

角色和岗位那两个端口没有合并成一个：角色能不能给某个人，判据在角色那边（超管角色只有超管
本人能挂），所以问法是"能不能给他"；岗位不认人，只问这批 id 在不在、够不够得着。合成一个
方法会让岗位那边多出一个永远用不上的参数。
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Protocol

from app.infra.oss import Readable


class RoleCatalog(Protocol):
    """角色目录。"""

    async def ensure_assignable_to(self, role_ids: Collection[int], *, user_id: int | None) -> None:
        """这批角色能不能挂到这个人身上，不能就抛。`user_id` 为 None 表示还没有具体的人。"""
        ...


class PostCatalog(Protocol):
    """岗位目录。"""

    async def existing_ids(self, post_ids: Collection[int]) -> set[int]:
        """这批 id 里哪些是还在的岗位。"""
        ...

    async def ensure_assignable(self, post_ids: Collection[int]) -> None:
        """这批岗位在不在当前账号的数据权限范围内，够不着就抛。"""
        ...


@dataclass(frozen=True, slots=True)
class AvatarUpload:
    """要存进去的那张头像。

    `source` 只要能按块读就行，接口层直接把 `UploadFile` 传进来，字节不在内存里整个摊开。
    `size` 来自 multipart 的 Content-Length，客户端可以撒谎，只够拿来提前挡明显超限的请求。
    """

    original_name: str
    content_type: str | None
    size: int | None
    source: Readable


@dataclass(frozen=True, slots=True)
class StoredAvatar:
    """头像存好之后拿回来的东西。

    `id` 落进 `sys_user.avatar`。`url` 只回给这一次请求，不要存下来：私有桶的外链是现签的，
    两分钟就过期。
    """

    id: int
    url: str


class AvatarStore(Protocol):
    """头像文件存哪。"""

    async def save(self, upload: AvatarUpload) -> StoredAvatar:
        """把一张头像存进去。"""
        ...
