"""统一响应信封 {code, msg, data}。

用 Pydantic 模型而不是 JSONResponse 子类。返回 Response 实例会让 FastAPI 跳过
response_model 的校验和序列化，Swagger 上画的结构就没有任何机制保证和真实返回一致，
字段改了名文档照样显示旧的。

code 是字符串：前端 skyroc-admin 用 String(res.data.code) === VITE_SERVICE_SUCCESS_CODE
判断成败，成功码 "0000"；登出 8888、令牌过期 9999 也都不在 HTTP 状态码空间里。
错误码默认取 HTTP 状态码的字符串形式，需要前端走特殊流程的那几个登记在 app/core/codes.py。

HTTP 状态码照常给真实值，不搞"一律 200、靠 code 区分"。那样网关和 APM 看到的错误率永远
是 0，503 的重试语义、Retry-After、限流熔断全部失效。code 给前端做业务分支，状态码给机器。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.codes import Code


class R[T](BaseModel):
    """所有接口的响应体。

    用法::

        @router.get("/orders/{serial}", response_model=R[OrderResponse])
        async def get_order(serial: str) -> R[OrderResponse]:
            return R.ok(OrderResponse.from_view(view))
    """

    code: str = Field(Code.SUCCESS, description="业务码，0000 表示成功")
    msg: str = Field("ok", description="给人看的提示，失败时前端会直接把它弹出来")
    data: T | None = Field(None, description="业务数据，失败时为 null")

    @classmethod
    def ok(cls, data: T | None = None, msg: str = "ok") -> R[T]:
        """成功。

        只想改提示语时要点名 R.ok(msg="保存成功")，否则字符串会掉进第一个位置变成 data。
        """
        return cls(code=Code.SUCCESS, msg=msg, data=data)

    @classmethod
    def fail(cls, code: str, msg: str, data: T | None = None) -> R[T]:
        """失败。这是给异常处理器用的，接口里不要调。

        在 endpoint 里写 return R.fail(...) 会把业务判断写回接口层，而且这条错误绕开了
        exception_handlers 的分级日志，线上排查时它不存在。正确做法是抛领域异常，
        在模块的异常映射表里登记。
        """
        return cls(code=code, msg=msg, data=data)

    def is_ok(self) -> bool:
        """解析别人返回的信封时用：调下游服务、消费回调时判断成没成。

        本服务自己的接口不需要它，成败由抛不抛异常决定。

        比的是 Code.SUCCESS 而不是 HTTP 200。code 是字符串业务码，拿它和 int 比永远不相等。
        """
        return self.code == Code.SUCCESS

    def is_error(self) -> bool:
        return not self.is_ok()
