"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysUserBo / SysUserVo / SysUserInfoVo / UserInfoVo，迁过来的前端不用改。

这些类型不出这个包。用例收发的是 `listing.py` / `service.py` 里的内部类型，两边靠请求体上的
`to_*()` 和响应体上的 `from_*()` / `of()` 接起来。出 v2 时新建一个 `api/v2/schemas/` 就够了，
`service.py` 一行不用动。

一个契约一个文件。`user_update_request.py` 只是给新增的请求体加了个 id，所以继承着
`user_save_request.py`——两个请求体的字段必须一起变，分开写会漏。

`role_response.py`、`post_response.py` 是角色、岗位那两个模块同名契约的副本。抄一遍而不是
import 对方的，理由写在各自的文件头上。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.user.api.v1.schemas.avatar_response import AvatarResponse
from app.modules.user.api.v1.schemas.post_response import PostResponse
from app.modules.user.api.v1.schemas.role_response import RoleResponse
from app.modules.user.api.v1.schemas.user_auth_role_query import UserAuthRoleQuery
from app.modules.user.api.v1.schemas.user_detail_response import UserDetailResponse
from app.modules.user.api.v1.schemas.user_export_row import UserExportRow
from app.modules.user.api.v1.schemas.user_filter_query import UserFilterQuery
from app.modules.user.api.v1.schemas.user_import_response import (
    ImportFailureResponse,
    UserImportResponse,
)
from app.modules.user.api.v1.schemas.user_import_row import (
    LABELS_CONTEXT_KEY,
    UserImportRow,
)
from app.modules.user.api.v1.schemas.user_info_response import UserInfoResponse
from app.modules.user.api.v1.schemas.user_list_query import UserListQuery
from app.modules.user.api.v1.schemas.user_option_query import UserOptionQuery
from app.modules.user.api.v1.schemas.user_password_change_request import (
    UserPasswordChangeRequest,
)
from app.modules.user.api.v1.schemas.user_password_request import UserPasswordRequest
from app.modules.user.api.v1.schemas.user_profile_request import UserProfileRequest
from app.modules.user.api.v1.schemas.user_profile_response import UserProfileResponse
from app.modules.user.api.v1.schemas.user_response import UserResponse
from app.modules.user.api.v1.schemas.user_save_request import UserSaveRequest
from app.modules.user.api.v1.schemas.user_status_request import UserStatusRequest
from app.modules.user.api.v1.schemas.user_update_request import UserUpdateRequest

__all__ = [
    "LABELS_CONTEXT_KEY",
    "AvatarResponse",
    "ImportFailureResponse",
    "PostResponse",
    "RoleResponse",
    "UserAuthRoleQuery",
    "UserDetailResponse",
    "UserExportRow",
    "UserImportResponse",
    "UserImportRow",
    "UserInfoResponse",
    "UserFilterQuery",
    "UserListQuery",
    "UserOptionQuery",
    "UserPasswordChangeRequest",
    "UserPasswordRequest",
    "UserProfileRequest",
    "UserProfileResponse",
    "UserResponse",
    "UserSaveRequest",
    "UserStatusRequest",
    "UserUpdateRequest",
]
