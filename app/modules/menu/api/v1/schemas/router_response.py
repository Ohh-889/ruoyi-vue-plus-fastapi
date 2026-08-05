"""前端路由表的一条路由。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_serializer
from pydantic_core.core_schema import SerializerFunctionWrapHandler

from app.modules.menu.api.v1.schemas.router_meta_response import RouterMetaResponse
from app.modules.menu.tree import RouterView


class RouterResponse(BaseModel):
    """对应 RuoYi RouterVo。空字段整条不发，前端按"有没有这个键"判断要不要嵌套。"""

    model_config = ConfigDict(populate_by_name=True)

    name: str
    path: str
    hidden: bool | None = None
    redirect: str | None = None
    component: str | None = None
    query: str | None = None
    always_show: bool | None = Field(None, alias="alwaysShow")
    meta: RouterMetaResponse | None = None
    children: list[RouterResponse] | None = None

    @model_serializer(mode="wrap")
    def _drop_empty(self, handler: SerializerFunctionWrapHandler):  # noqa: ANN202
        """null、空串、空数组都不输出，对齐 RuoYi RouterVo 上的 `@JsonInclude(NON_EMPTY)`。

        不能用接口上的 `response_model_exclude_none`：那个会连 meta 里的 null 一起去掉，
        而 MetaVo 那五个键是要发全的。`hidden: false` 照发，Jackson 的 NON_EMPTY 也不丢
        布尔的 false。

        返回值故意不写类型标注，别给它补上：写了 `-> dict[str, Any]` 之后，FastAPI 按序列化
        模式生成响应 schema 会拿这个类型当结果，Swagger 上整个模型塌成一个没有字段的空对象。
        `ConfigDict(json_schema_mode_override=...)` 和 `return_type=` 都救不回来，后者在
        自引用模型上还会直接抛 LookupError。
        """
        return {key: value for key, value in handler(self).items() if value not in (None, "", [])}

    @classmethod
    def from_view(cls, view: RouterView) -> RouterResponse:
        return cls(
            name=view.name,
            path=view.path,
            hidden=view.hidden,
            redirect=view.redirect,
            component=view.component,
            query=view.query,
            always_show=view.always_show,
            meta=RouterMetaResponse.from_meta(view.meta) if view.meta is not None else None,
            children=[cls.from_view(child) for child in view.children] or None,
        )
