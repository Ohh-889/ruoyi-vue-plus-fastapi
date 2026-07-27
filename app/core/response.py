"""统一响应信封 `{code, msg, data}`。

**为什么放 `core/` 而不是 `api/`**：各业务模块的 `api/v1/routes.py` 都要用它，放全局
`app/api/` 下会让每个模块去 import 全局接口层——那里按约定只放跨模块的装配件
（CLAUDE.md 2.2）。信封本身是一张纯数据契约，无 IO、import 就能用，按 2.5 的判据归 core。

**为什么用 Pydantic 模型而不是 `JSONResponse` 子类**：返回 `Response` 实例会让 FastAPI
**完全跳过** `response_model` 的校验和序列化，Swagger 上画的结构和真实返回的东西再没有任何
机制保证一致——字段改了名、少了一个，文档照样显示旧结构，前端照着文档写然后线上炸。
走 `response_model=R[X]` 则是同一个真相，改 schema 立刻反映到文档和校验。

**为什么 code 是字符串**：配套前端 skyroc-admin 用
``String(response.data.code) === VITE_SERVICE_SUCCESS_CODE`` 判断成败，成功码是 `"0000"`；
登出（8888）、令牌过期（9999）这些也是四位业务码，本来就不在 HTTP 状态码空间里。
错误码**默认就是 HTTP 状态码的字符串形式**，只有前端要按码走特殊流程的那几个才有名字，
集中登记在 `app/core/codes.py`——那里说明了为什么不做全局错误码表。

**HTTP 状态码照常给真实值**，不搞"一律 200、靠 code 区分"：那样网关和 APM 看到的错误率
永远是 0，503 的重试语义、`Retry-After`、限流熔断全部失效，本项目 `core/exceptions.py`
那套按"重试有没有用"分 503/500 的设计也就白做了。body 里的 code 给前端做业务分支，
HTTP 状态码给机器——两者各司其职，不是二选一。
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

    code: str = Field(Code.SUCCESS, description="业务码，`0000` 表示成功")
    msg: str = Field("ok", description="给人看的提示，失败时前端会直接把它弹出来")
    data: T | None = Field(None, description="业务数据，失败时为 null")

    @classmethod
    def ok(cls, data: T | None = None, msg: str = "ok") -> R[T]:
        """成功。

        Python 按**位置**区分参数，不像 Java 按类型。只想改提示语时必须点名
        `R.ok(msg="保存成功")`，否则字符串会掉进第一个位置变成 data。
        """
        return cls(code=Code.SUCCESS, msg=msg, data=data)

    @classmethod
    def fail(cls, code: str, msg: str, data: T | None = None) -> R[T]:
        """失败。**这是给异常处理器用的，接口里不要调。**

        在 endpoint 里写 `return R.fail(...)` 有两个后果：业务判断被写回了接口层
        （CLAUDE.md 3.3 和第 7 条明确禁止），以及这条错误绕开了
        `app/api/exception_handlers.py` 的分级日志，线上排查时它不存在。
        正确做法是抛领域异常，在模块的 `api/errors.py` 里登记映射。
        """
        return cls(code=code, msg=msg, data=data)

    def is_ok(self) -> bool:
        """给**解析别人返回的信封**用的：调下游服务、消费回调时判断成没成。

        本服务自己的接口不需要它——成败由抛不抛异常决定，接口里 `if r.is_ok()` 说明
        错误处理走错了路（见 `fail` 的说明）。

        比的是 `Code.SUCCESS` 而不是 HTTP 200：`code` 是字符串业务码，拿它和 int 比
        永远不相等，`is_ok()` 会恒为 False。
        """
        return self.code == Code.SUCCESS

    def is_error(self) -> bool:
        return not self.is_ok()
