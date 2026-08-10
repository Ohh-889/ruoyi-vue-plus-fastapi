"""`GET /auth/online/all` 的查询条件。"""

from __future__ import annotations

from pydantic import ConfigDict, Field

from app.core.pagination import PageQuery
from app.modules.auth.constants import LOGIN_USERNAME_MAX_LENGTH
from app.modules.auth.online import DeviceFilter


class OnlineQuery(PageQuery):
    """`GET /auth/online/all` 的查询条件，分页字段继承自 `PageQuery`。

    别的列表接口继承的是 `RuoYiPageQuery`，这条不用：RuoYi 的在线列表根本不分页，没有
    `pageNum/pageSize` 要兼容；而它带的排序协议在这里是死的，这张表固定按最近登录倒序。

    筛选条件必须和分页字段长在同一个模型上：FastAPI 只要看到端点还有别的查询参数，就会把
    这个模型当成一个名叫 query 的普通参数，然后报"缺少 query"——分页和筛选分成两个入参
    在 0.140 上直接 422。
    """

    model_config = ConfigDict(populate_by_name=True)

    # 两个别名跟着 RuoYi 的在线用户列表走，前端那张表的筛选框传的就是这两个名字。
    ip: str | None = Field(None, alias="ipaddr", max_length=128, description="按登录 IP 精确筛选")
    username: str | None = Field(
        None,
        alias="userName",
        max_length=LOGIN_USERNAME_MAX_LENGTH,
        description="按账号精确筛选",
    )

    def to_filter(self) -> DeviceFilter:
        """只翻筛选条件，分页走继承来的 `to_window()`。"""
        return DeviceFilter(ip=self.ip, username=self.username)
