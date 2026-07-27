"""分页的入参和出参。

字段名**对齐配套前端 skyroc-admin 的 `Api.Common.PaginatingQueryRecord`**：
`{records, current, size, total}`。这不是可以商量的命名偏好——前端所有表格组件都按这四个
字段取数，改一个字母就是一次全站故障。所以它必须有一个统一的定义，不能让每个模块自己声明
`page` / `pageSize` / `pageNum` 各写一版。

放 `core/` 的理由同 `response.py`：纯数据契约，无 IO（CLAUDE.md 2.5 的 core 判据里
"分页"就在列）。分成两个文件是因为它们的变更理由不同——信封是全站响应形状，分页只在
列表接口出现，而且 `PageQuery` 是**入参**，塞进名叫 `response.py` 的文件里名不副实。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PageQuery(BaseModel):
    """列表接口的分页入参，作为查询参数模型或 body 基类使用。"""

    current: int = Field(1, ge=1, description="页码，从 1 开始")
    #: 上限是防御性的：没有它，一个 `size=1000000` 就能让数据库和内存一起躺下，而且这种请求
    #: 通常不是攻击而是前端传错。要一次拿全量数据请写专门的导出接口（流式返回），不要调大它。
    size: int = Field(10, ge=1, le=100, description="每页条数")

    @property
    def offset(self) -> int:
        """给 SQL `OFFSET` 用的偏移量。"""
        return (self.current - 1) * self.size


class Page[T](BaseModel):
    """列表接口的返回数据，配合信封使用：`response_model=R[Page[UserResponse]]`。"""

    records: list[T] = Field(default_factory=list, description="当前页数据")
    total: int = Field(0, ge=0, description="总条数")
    current: int = Field(1, description="页码")
    size: int = Field(10, description="每页条数")

    @classmethod
    def of(cls, records: list[T], *, total: int, query: PageQuery) -> Page[T]:
        """从查询条件回填 current/size，省得每个接口手抄一遍、抄错一个就是分页错乱。"""
        return cls(records=records, total=total, current=query.current, size=query.size)
