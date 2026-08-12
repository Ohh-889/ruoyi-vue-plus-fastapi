"""访问令牌指向的那条记录。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.modules.role.service import RoleDataScope


class AuthSession(BaseModel):
    """一次登录的服务端记录，访问令牌指向它。

    身份信息在这里存了一份副本，`/system/user/getInfo` 就不用每次查库。代价是改了昵称要等换发令牌
    才生效，这是刻意的取舍。
    """

    user_id: int
    tenant_id: str
    username: str
    nickname: str
    # 这次登录是哪台设备。用户在别处点"下线这台"时，靠它找回这两张令牌删掉。
    # 有默认值是为了老会话：加这个字段之前签发的令牌反序列化时不能因此炸掉，它们只是
    # 在在线列表里看不见，用到过期为止。
    sid: str = ""
    # 部门名，操作日志的 dept_name 从这里取。登录时查一次存下来，之后每个请求都不用再查。
    # 代价是调岗之后要等换发令牌才更新，和昵称一样。
    dept_name: str = ""
    # 部门 id，审计列 create_dept 记的是它。可选的理由和 sid 一样：加这个字段之前签发的
    # 令牌反序列化时不能因此炸掉，那些会话写出来的数据只是没有创建部门。
    dept_id: int | None = None
    # 这次登录是从哪个端来的。存下来登出才记得出 client_key / device_type，在线会话列表
    # 也要它们；只存 client_id 的话每次都得回头查一遍 sys_client。
    # 三个都可选：老会话是在加这几个字段之前签发的，反序列化时不能因此炸掉。
    client_id: str | None = None
    client_key: str | None = None
    device_type: str | None = None
    # 签发它的那个端配的两个时长，单位秒；`0` 表示不限，`None` 表示老会话、按全局配置算。
    # 编解码见 `session/durations.py`。
    #
    # 这条路（校验访问令牌）本身用不着它们，存下来是为了让"从记录还原出签发它的那个端"这件
    # 事是完整的（`service.py` 的 `_client_of`）：还原不出来就得靠调用方补一个默认值，而那个
    # 位置上 None 的意思是"不限"，补错了就是一批永不过期的 key。
    access_ttl_seconds: int | None = None
    session_ttl_seconds: int | None = None
    issued_at: datetime
    # 逻辑过期时间。key 自己的 TTL 比它长得多，理由见 repository.save。
    #
    # `None` 表示这张访问令牌不设期限：那个端把 `sys_client.active_timeout` 和 `timeout`
    # 都配成了 -1。只有两个都不限才会是 None——只要会话本身有寿命，访问令牌就跟着它封顶
    # （见 `AuthService._issue`），不会出现一张比会话还长命的访问令牌。
    expires_at: datetime | None
    # 配套刷新令牌的摘要。登出时要连它一起删，否则人已经登出了，手里的刷新令牌还能换回来。
    refresh_digest: str
    # 签发这一刻算出来的授权。放这里，请求路径上判权限就不用查库。
    #
    # 代价是改完授权要等下一次续签才生效，窗口就是访问令牌的有效期。这和昵称、部门那几个
    # 副本是同一个取舍，只是过期窗口短得多——续签每隔一个访问令牌有效期就会重算一遍。
    #
    # 两个都可选：加这两个字段之前签发的令牌反序列化时不能因此炸掉，那些会话在续签之前
    # 判什么权限都不通过，等于被降级成只能访问不设防的接口。
    permissions: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    # 每个角色配的数据范围，请求路径上按它算这个人看得见哪些数据
    # （`modules/permission/data_scope.py`）。和上面两个是同一个取舍和同一个过期窗口。
    #
    # 可选的理由也一样，但后果要注意：加这个字段之前签发的令牌反序列化时不能炸，而空的角色
    # 集合在 RuoYi 里就是"不过滤"。那些老会话在续签之前不受数据权限限制，窗口是一个访问令牌
    # 的有效期。
    data_scopes: list[RoleDataScope] = Field(default_factory=list)

    def is_expired(self, now: datetime) -> bool:
        """不设期限（`expires_at` 为 None）的令牌永远不算过期。

        它仍然会因为登出、踢人、改密而失效——那些是删 key，和过期是两回事。
        """
        return self.expires_at is not None and self.expires_at <= now
