"""Excel 列声明。

列长在行模型的字段上，导出和导入读同一份。表头文案两边各写一遍迟早走散：改了导出忘了改
模板，用户下载的模板就传不回来了。
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel


@dataclass(frozen=True, slots=True)
class Column:
    """一列的对外形态。

    header 是用户看到的表头，也是导入时匹配列的依据。改它等于换掉导入模板的契约，
    用户手上那批填好的老文件会全部报缺列。
    """

    header: str
    width: int = 20
    # 单元格格式串，直接透给 xlsxwriter 的 num_format。日期列不给的话 Excel 里显示成
    # 45000 这样的序列号。
    fmt: str | None = None


@dataclass(frozen=True, slots=True)
class ColumnSpec:
    """模型字段和它的列声明。"""

    field: str
    column: Column


def columns_of(model: type[BaseModel]) -> tuple[ColumnSpec, ...]:
    """按字段声明顺序取出列，没标 Column 的字段不参与导入导出。

    重复的表头和一个字段标多个 Column 都当场报错。前者会让导入时两个字段抢同一列，
    后者哪个生效取决于书写顺序，静默取第一个会让人以为改了没生效。
    """
    specs: list[ColumnSpec] = []
    seen: dict[str, str] = {}
    for name, field in model.model_fields.items():
        found = [item for item in field.metadata if isinstance(item, Column)]
        if not found:
            continue
        if len(found) > 1:
            raise ValueError(f"{model.__name__}.{name} 标了 {len(found)} 个 Column，只能标一个")
        header = found[0].header
        if header in seen:
            raise ValueError(
                f"{model.__name__} 的 {seen[header]} 和 {name} 用了同一个表头 {header!r}"
            )
        seen[header] = name
        specs.append(ColumnSpec(name, found[0]))

    if not specs:
        raise ValueError(f"{model.__name__} 没有任何标了 Column 的字段")
    return tuple(specs)
