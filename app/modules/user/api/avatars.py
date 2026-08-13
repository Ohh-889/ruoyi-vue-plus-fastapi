"""把 oss 模块接成 `ports.AvatarStore`。

用例认的是端口不是 `OssService`：oss 装配自己的 service 时要用 `UserService`（文件列表要把
上传人 id 显示成账号名），本模块的用例再去 import 它就成环了。转换这一层因此落在接口层，
模块内的 `api/` 只有自己的路由 import，这条边到此为止。理由和 `binding.py` 是同一条。

走的是 oss 的中转上传，和 `/resource/oss/upload` 同一条路：头像几百 KB，没有直传那两次
往返的必要。**不要在这里补权限判断** —— 换的是自己的头像，要求 `system:oss:upload` 会让
除管理员外的人都换不了。

不放 `api/v1/` 下：它不是对外契约，出 v2 时不会有第二份。
"""

from __future__ import annotations

from app.modules.oss.service import OssService, UploadCommand
from app.modules.user.ports import AvatarUpload, StoredAvatar


class OssAvatarStore:
    """把头像存进当前租户的默认存储。"""

    def __init__(self, oss: OssService) -> None:
        self._oss = oss

    async def save(self, upload: AvatarUpload) -> StoredAvatar:
        view = await self._oss.upload(
            UploadCommand(
                original_name=upload.original_name,
                content_type=upload.content_type,
                size=upload.size,
                source=upload.source,
            )
        )
        return StoredAvatar(id=view.id, url=view.url)
