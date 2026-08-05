"""前端路由的展示信息。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.menu.tree import RouterMeta


class RouterMetaResponse(BaseModel):
    """对应 RuoYi MetaVo。

    五个键一个不少，用不上的发 null。RuoYi 的 MetaVo 没有 `@JsonInclude`，全局 Jackson 也
    没配 inclusion，出来就是这个样子；外面的 RouterVo 才是 NON_EMPTY。
    """

    model_config = ConfigDict(populate_by_name=True)

    title: str
    icon: str
    no_cache: bool | None = Field(None, alias="noCache")
    link: str | None = None
    active_menu: str | None = Field(None, alias="activeMenu")

    @classmethod
    def from_meta(cls, meta: RouterMeta) -> RouterMetaResponse:
        return cls(
            title=meta.title,
            icon=meta.icon,
            no_cache=meta.no_cache,
            link=meta.link,
            active_menu=meta.active_menu,
        )
