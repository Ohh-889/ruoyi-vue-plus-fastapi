"""修改存储配置的请求体。

继承新增那个只加一个 id：两个请求体的字段必须一起变，分开写会漏。
"""

from __future__ import annotations

from pydantic import Field

from app.modules.oss.api.v1.schemas.oss_config_save_request import OssConfigSaveRequest


class OssConfigUpdateRequest(OssConfigSaveRequest):
    """对应 RuoYi SysOssConfigBo 的 EditGroup。

    整条覆盖，包括 `secretKey`：它读不回来，所以前端改配置时必须重填一遍密钥。这是不返回
    密钥换来的代价，比"留空表示不改"清楚 —— 后者分不出"不想改"和"想清空"。
    """

    oss_config_id: int = Field(alias="ossConfigId", gt=0, description="配置主键")
