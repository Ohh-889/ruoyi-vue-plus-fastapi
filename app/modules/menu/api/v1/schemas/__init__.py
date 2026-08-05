"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysMenuBo / SysMenuVo / RouterVo / MetaVo，迁过来的前端不用改。空值该
不该发也跟着它们走，两处规则不一样，别互相抄：`RouterVo` 是 `@JsonInclude(NON_EMPTY)`，
空的整条不发；`MetaVo` 和 `SysMenuVo` 没有注解，null 照发。

这些类型不出这个包。用例收发的是 `listing.py` / `service.py` / `tree.py` 里的内部类型，两边
靠请求体上的 `to_*()` 和响应体上的 `from_*()` 接起来。出 v2 时新建一个 `api/v2/schemas/`
就够了，`service.py` 一行不用动。

一个契约一个文件。`menu_update_request.py` 只是给新增的请求体加了个 id，所以继承着
`menu_save_request.py`——两个请求体的字段必须一起变，分开写会漏。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.menu.api.v1.schemas.menu_list_query import MenuListQuery
from app.modules.menu.api.v1.schemas.menu_response import MenuResponse
from app.modules.menu.api.v1.schemas.menu_save_request import MenuSaveRequest
from app.modules.menu.api.v1.schemas.menu_tree_response import MenuTreeResponse
from app.modules.menu.api.v1.schemas.menu_tree_select_response import MenuTreeSelectResponse
from app.modules.menu.api.v1.schemas.menu_update_request import MenuUpdateRequest
from app.modules.menu.api.v1.schemas.router_meta_response import RouterMetaResponse
from app.modules.menu.api.v1.schemas.router_response import RouterResponse

__all__ = [
    "MenuListQuery",
    "MenuResponse",
    "MenuSaveRequest",
    "MenuTreeResponse",
    "MenuTreeSelectResponse",
    "MenuUpdateRequest",
    "RouterMetaResponse",
    "RouterResponse",
]
