"""一张直传凭证。前端拿它把文件直接 POST 进桶。

前端要做的事只有三步，别自己拼字段：

    const form = new FormData();
    Object.entries(fields).forEach(([name, value]) => form.append(name, value));
    form.append('file', file);            // ← 必须是最后一个
    await fetch(url, { method: 'POST', body: form });   // 不要带 Authorization

`file` 之后的字段会被 S3 忽略，签名于是对不上。请求也不要带本站的鉴权头 —— 那是发往桶的
跨域请求，多一个自定义头就多一轮 preflight，而桶多半没允许它。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.oss.service import PresignedUploadView


class OssPresignResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    token: str = Field(description="传完之后拿它调 confirm 登记；确认接口只认它，不收对象 key")
    url: str = Field(description="桶的地址，直接 POST 到这里")
    fields: dict[str, str] = Field(description="原样塞进表单，一个都不能改")
    max_bytes: int = Field(alias="maxBytes", description="桶强制的字节上限，超了桶直接拒收")
    expires_in: int = Field(alias="expiresIn", description="多少秒内要发起上传")

    @classmethod
    def from_view(cls, view: PresignedUploadView) -> OssPresignResponse:
        return cls(
            token=view.token,
            url=view.url,
            fields=view.fields,
            max_bytes=view.max_bytes,
            expires_in=view.expires_in,
        )
