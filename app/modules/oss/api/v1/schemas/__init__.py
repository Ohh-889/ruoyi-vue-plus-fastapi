"""v1 的对外契约。改这个包里任何一个文件就是在改 API 兼容性。

字段名沿用 RuoYi 的 SysOssVo / SysOssUploadVo / SysOssConfigBo，迁过来的前端不用改。有两处
故意不一样，都写在各自的类上：响应里没有 `secretKey`，`changeStatus` 只收两个字段。

这些类型不出这个包。用例收发的是 `listing.py` / `service.py` 里的内部类型，两边靠请求体上的
`to_*()` 和响应体上的 `from_*()` 接起来。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。
"""

from app.modules.oss.api.v1.schemas.oss_config_filter_query import OssConfigFilterQuery
from app.modules.oss.api.v1.schemas.oss_config_list_query import OssConfigListQuery
from app.modules.oss.api.v1.schemas.oss_config_response import OssConfigResponse
from app.modules.oss.api.v1.schemas.oss_config_save_request import OssConfigSaveRequest
from app.modules.oss.api.v1.schemas.oss_config_status_request import OssConfigStatusRequest
from app.modules.oss.api.v1.schemas.oss_config_update_request import OssConfigUpdateRequest
from app.modules.oss.api.v1.schemas.oss_confirm_request import OssConfirmRequest
from app.modules.oss.api.v1.schemas.oss_filter_query import OssFilterQuery
from app.modules.oss.api.v1.schemas.oss_list_query import OssListQuery
from app.modules.oss.api.v1.schemas.oss_presign_request import OssPresignRequest
from app.modules.oss.api.v1.schemas.oss_presign_response import OssPresignResponse
from app.modules.oss.api.v1.schemas.oss_response import OssResponse
from app.modules.oss.api.v1.schemas.oss_upload_response import OssUploadResponse

__all__ = [
    "OssConfigFilterQuery",
    "OssConfigListQuery",
    "OssConfigResponse",
    "OssConfigSaveRequest",
    "OssConfigStatusRequest",
    "OssConfigUpdateRequest",
    "OssConfirmRequest",
    "OssFilterQuery",
    "OssListQuery",
    "OssPresignRequest",
    "OssPresignResponse",
    "OssResponse",
    "OssUploadResponse",
]
