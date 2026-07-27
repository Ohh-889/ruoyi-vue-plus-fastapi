"""分页的入参和出参。

字段名对齐前端 skyroc-admin 的 Api.Common.PaginatingQueryRecord：
records / current / size / total。前端所有表格组件都按这四个字段取数，改一个字母
就是全站故障，所以只能有一份定义，不能让每个模块自己写 page / pageSize / pageNum。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PageQuery(BaseModel):
    """列表接口的分页入参，作为查询参数模型或 body 基类使用。"""

    current: int = Field(1, ge=1, description="页码，从 1 开始")
    # 上限是防御性的。没有它，一个 size=1000000 就能让数据库和内存一起躺下，
    # 而这种请求通常不是攻击，是前端传错。要全量数据请写专门的导出接口。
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
        """从查询条件回填 current/size，省得每个接口手抄一遍。"""
        return cls(records=records, total=total, current=query.current, size=query.size)
