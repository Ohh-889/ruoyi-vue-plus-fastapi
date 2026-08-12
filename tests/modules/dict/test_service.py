"""字典用例：查重、改名要带上数据行、删除的整批口径，以及缓存什么时候失效。"""

from __future__ import annotations

import pytest
from fakeredis import FakeAsyncRedis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow
from app.modules.dict.cache import DictCache
from app.modules.dict.constants import YesNo
from app.modules.dict.exceptions import (
    DictDataNotFound,
    DictTypeDuplicated,
    DictTypeInUse,
    DictTypeNotFound,
    DictValueDuplicated,
)
from app.modules.dict.listing import DictDataCriteria, DictTypeCriteria
from app.modules.dict.models import DictData, DictType
from app.modules.dict.service import (
    DictDataDraft,
    DictDataService,
    DictTypeDraft,
    DictTypeService,
)
from tests.modules.dict.conftest import a_data, a_type, store

A_PAGE = PageWindow(current=1, size=10)


async def test_a_new_type_gets_its_created_at_read_back(types: DictTypeService) -> None:
    view = await types.create_type(DictTypeDraft(dict_name="用户性别", dict_type="sys_user_sex"))

    assert view.id > 0
    assert view.created_at is not None


async def test_a_type_name_cannot_be_taken_twice(
    types: DictTypeService, session: AsyncSession
) -> None:
    await store(session, a_type(1, dict_type="sys_user_sex"))

    with pytest.raises(DictTypeDuplicated):
        await types.create_type(DictTypeDraft(dict_name="别的名字", dict_type="sys_user_sex"))


async def test_renaming_a_type_carries_its_data_rows_along(
    types: DictTypeService, data: DictDataService, session: AsyncSession
) -> None:
    await store(
        session,
        a_type(1, dict_type="sys_user_sex"),
        a_data(10, dict_type="sys_user_sex", dict_label="男", dict_value="0"),
    )

    await types.update_type(1, DictTypeDraft(dict_name="用户性别", dict_type="sys_gender"))

    assert [view.dict_label for view in await data.data_of_type("sys_gender")] == ["男"]
    assert await data.data_of_type("sys_user_sex") == []


async def test_a_type_with_data_under_it_cannot_be_deleted(
    types: DictTypeService, session: AsyncSession
) -> None:
    await store(session, a_type(1, dict_type="sys_user_sex"), a_data(10, dict_type="sys_user_sex"))

    with pytest.raises(DictTypeInUse):
        await types.delete_types([1])

    assert await session.get(DictType, 1) is not None


async def test_one_missing_id_leaves_the_whole_batch_of_types_alone(
    types: DictTypeService, session: AsyncSession
) -> None:
    await store(session, a_type(1, dict_type="sys_user_sex"))

    with pytest.raises(DictTypeNotFound):
        await types.delete_types([1, 404])

    assert await session.get(DictType, 1) is not None


async def test_the_type_list_matches_names_loosely(
    types: DictTypeService, session: AsyncSession
) -> None:
    await store(
        session,
        a_type(1, dict_name="用户性别", dict_type="sys_user_sex"),
        a_type(2, dict_name="菜单状态", dict_type="sys_show_hide"),
    )

    result = await types.list_types(DictTypeCriteria(dict_name="性别"), A_PAGE)

    assert [view.dict_type for view in result.records] == ["sys_user_sex"]
    assert result.total == 1


async def test_data_under_an_unknown_type_is_rejected(data: DictDataService) -> None:
    """RuoYi 存得进去，然后那条数据谁也查不到。"""
    with pytest.raises(DictTypeNotFound):
        await data.create_data(DictDataDraft(dict_type="sys_typo", dict_label="男", dict_value="0"))


async def test_a_value_cannot_repeat_inside_one_type(
    data: DictDataService, session: AsyncSession
) -> None:
    await store(
        session,
        a_type(1, dict_type="sys_user_sex"),
        a_data(10, dict_type="sys_user_sex", dict_value="0"),
    )

    with pytest.raises(DictValueDuplicated):
        await data.create_data(
            DictDataDraft(dict_type="sys_user_sex", dict_label="另一个男", dict_value="0")
        )


async def test_the_same_value_is_fine_under_another_type(
    data: DictDataService, session: AsyncSession
) -> None:
    await store(
        session,
        a_type(1, dict_type="sys_user_sex"),
        a_type(2, dict_type="sys_show_hide"),
        a_data(10, dict_type="sys_user_sex", dict_value="0"),
    )

    view = await data.create_data(
        DictDataDraft(dict_type="sys_show_hide", dict_label="显示", dict_value="0")
    )

    assert view.dict_value == "0"


async def test_one_missing_code_leaves_the_whole_batch_of_data_alone(
    data: DictDataService, session: AsyncSession
) -> None:
    await store(session, a_type(1), a_data(10))

    with pytest.raises(DictDataNotFound):
        await data.delete_data([10, 404])

    assert await session.get(DictData, 10) is not None


async def test_the_data_list_is_ordered_by_the_configured_sort(
    data: DictDataService, session: AsyncSession
) -> None:
    await store(
        session,
        a_type(1),
        a_data(10, dict_label="停用", dict_value="1", dict_sort=2),
        a_data(11, dict_label="正常", dict_value="0", dict_sort=1),
    )

    result = await data.list_data(DictDataCriteria(dict_type="sys_normal_disable"), A_PAGE)

    assert [view.dict_label for view in result.records] == ["正常", "停用"]


async def test_the_data_list_filters_types_exactly(
    data: DictDataService, session: AsyncSession
) -> None:
    """`sys_notice_type` 不该把 `sys_notice_status` 的数据也筛进来。"""
    await store(
        session,
        a_type(1, dict_type="sys_notice_type"),
        a_type(2, dict_type="sys_notice_status"),
        a_data(10, dict_type="sys_notice_type", dict_label="通知", dict_value="1"),
        a_data(11, dict_type="sys_notice_status", dict_label="正常", dict_value="0"),
    )

    result = await data.list_data(DictDataCriteria(dict_type="sys_notice_type"), A_PAGE)

    assert [view.dict_label for view in result.records] == ["通知"]


async def test_reading_a_type_twice_only_hits_the_database_once(
    data: DictDataService, session: AsyncSession, raw: FakeAsyncRedis
) -> None:
    await store(session, a_type(1), a_data(10, dict_label="正常"))

    first = await data.data_of_type("sys_normal_disable")
    # 直接把库里那行删掉，绕开用例——再读一次还拿到旧值，就说明第二次没查库。
    await session.execute(DictData.__table__.delete())
    await session.commit()
    second = await data.data_of_type("sys_normal_disable")

    assert [view.dict_label for view in first] == ["正常"]
    assert [view.dict_label for view in second] == ["正常"]
    assert await raw.keys("*dict:sys_normal_disable") != []


async def test_a_label_can_be_looked_up_by_its_value(
    data: DictDataService, session: AsyncSession
) -> None:
    """后端要把类型码显示成中文时走这条，比如公告推送里的 `[通知] 标题`。"""
    await store(
        session,
        a_type(1),
        a_data(10, dict_label="正常", dict_value="0"),
        a_data(11, dict_label="停用", dict_value="1"),
    )

    assert await data.label_of("sys_normal_disable", "1") == "停用"


async def test_a_value_that_is_not_in_the_dict_has_no_label(
    data: DictDataService, session: AsyncSession
) -> None:
    """查不到回 None，让调用方自己决定降级成什么，而不是拿一个空串去拼文案。"""
    await store(session, a_type(1), a_data(10, dict_label="正常", dict_value="0"))

    assert await data.label_of("sys_normal_disable", "9") is None
    assert await data.label_of("sys_never_configured", "0") is None


async def test_an_unknown_type_is_cached_as_an_empty_list(
    data: DictDataService, raw: FakeAsyncRedis
) -> None:
    """不缓存的话，前端一个写错的类型名会让每次渲染都打一次注定不命中的查询。"""
    assert await data.data_of_type("sys_never_configured") == []

    assert await raw.keys("*dict:sys_never_configured") != []


async def test_writing_data_makes_the_cached_type_stale(
    data: DictDataService, session: AsyncSession
) -> None:
    await store(session, a_type(1), a_data(10, dict_label="正常", dict_value="0"))
    await data.data_of_type("sys_normal_disable")

    await data.create_data(
        DictDataDraft(
            dict_type="sys_normal_disable", dict_label="停用", dict_value="1", dict_sort=2
        )
    )

    assert [view.dict_label for view in await data.data_of_type("sys_normal_disable")] == [
        "正常",
        "停用",
    ]


async def test_moving_data_to_another_type_refreshes_both_sides(
    data: DictDataService, session: AsyncSession
) -> None:
    await store(
        session,
        a_type(1, dict_type="sys_user_sex"),
        a_type(2, dict_type="sys_show_hide"),
        a_data(10, dict_type="sys_user_sex", dict_label="男", dict_value="0"),
    )
    await data.data_of_type("sys_user_sex")
    await data.data_of_type("sys_show_hide")

    await data.update_data(
        10, DictDataDraft(dict_type="sys_show_hide", dict_label="显示", dict_value="0")
    )

    assert await data.data_of_type("sys_user_sex") == []
    assert [view.dict_label for view in await data.data_of_type("sys_show_hide")] == ["显示"]


async def test_deleting_data_refreshes_its_type(
    data: DictDataService, session: AsyncSession
) -> None:
    await store(session, a_type(1), a_data(10, dict_label="正常"))
    await data.data_of_type("sys_normal_disable")

    await data.delete_data([10])

    assert await data.data_of_type("sys_normal_disable") == []


async def test_refresh_cache_drops_everything_it_had(
    types: DictTypeService, data: DictDataService, session: AsyncSession, raw: FakeAsyncRedis
) -> None:
    await store(session, a_type(1), a_data(10))
    await data.data_of_type("sys_normal_disable")
    await data.data_of_type("sys_yes_no")

    await types.refresh_cache()

    assert await raw.keys("*dict:*") == []


async def test_a_corrupted_cache_entry_falls_back_to_the_database(
    data: DictDataService, session: AsyncSession, redis: object
) -> None:
    """旧版本代码写进去的结构对不上时，库里的数据是好的，不该为它回 500。"""
    await store(session, a_type(1), a_data(10, dict_label="正常"))
    await DictCache(redis).put("sys_normal_disable", [{"unexpected": "shape"}])  # type: ignore[arg-type]

    views = await data.data_of_type("sys_normal_disable")

    assert [view.dict_label for view in views] == ["正常"]


async def test_the_default_flag_round_trips_through_the_cache(
    data: DictDataService, session: AsyncSession
) -> None:
    await store(session, a_type(1), a_data(10, is_default=YesNo.YES, css_class="el-check-tag"))

    cached = (await data.data_of_type("sys_normal_disable"))[0]
    again = (await data.data_of_type("sys_normal_disable"))[0]

    assert cached == again
    assert again.is_default == YesNo.YES
    assert again.css_class == "el-check-tag"
