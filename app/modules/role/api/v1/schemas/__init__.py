"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysRoleBo / SysRoleVo / SysUserVo，迁过来的前端不用改。

这些类型不出这个包。用例收发的是 `listing.py` / `service.py` 里的内部类型，两边靠请求体上的
`to_*()` 和响应体上的 `from_*()` 接起来。出 v2 时新建一个 `api/v2/schemas/` 就够了，
`service.py` 一行不用动。

一个契约一个文件。`role_update_request.py` 只是给新增的请求体加了个 id，所以继承着
`role_save_request.py`——两个请求体的字段必须一起变，分开写会漏。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.role.api.v1.schemas.auth_user_batch_query import AuthUserBatchQuery
from app.modules.role.api.v1.schemas.auth_user_cancel_request import AuthUserCancelRequest
from app.modules.role.api.v1.schemas.auth_user_query import AuthUserQuery
from app.modules.role.api.v1.schemas.auth_user_response import AuthUserResponse
from app.modules.role.api.v1.schemas.role_data_scope_request import RoleDataScopeRequest
from app.modules.role.api.v1.schemas.role_dept_tree_response import RoleDeptTreeResponse
from app.modules.role.api.v1.schemas.role_export_row import RoleExportRow
from app.modules.role.api.v1.schemas.role_filter_query import RoleFilterQuery
from app.modules.role.api.v1.schemas.role_list_query import RoleListQuery
from app.modules.role.api.v1.schemas.role_option_query import RoleOptionQuery
from app.modules.role.api.v1.schemas.role_response import RoleResponse
from app.modules.role.api.v1.schemas.role_save_request import RoleSaveRequest
from app.modules.role.api.v1.schemas.role_status_request import RoleStatusRequest
from app.modules.role.api.v1.schemas.role_update_request import RoleUpdateRequest

__all__ = [
    "AuthUserBatchQuery",
    "AuthUserCancelRequest",
    "AuthUserQuery",
    "AuthUserResponse",
    "RoleDataScopeRequest",
    "RoleDeptTreeResponse",
    "RoleExportRow",
    "RoleFilterQuery",
    "RoleListQuery",
    "RoleOptionQuery",
    "RoleResponse",
    "RoleSaveRequest",
    "RoleStatusRequest",
    "RoleUpdateRequest",
]
