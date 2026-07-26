import inspect

from app.core.operlog import BusinessType, get_log_meta, oper_log


def test_decorator_returns_the_same_function() -> None:
    async def endpoint(user_id: int, flag: bool = False) -> dict:
        return {}

    decorated = oper_log("用户管理")(endpoint)

    # 关键：不能包装，否则 FastAPI 解析不到原始签名
    assert decorated is endpoint
    assert list(inspect.signature(decorated).parameters) == ["user_id", "flag"]


def test_meta_records_the_declaration() -> None:
    @oper_log("用户管理", business_type=BusinessType.INSERT, save_response=False)
    async def endpoint() -> dict:
        return {}

    meta = get_log_meta(endpoint)

    assert meta is not None
    assert meta.title == "用户管理"
    assert meta.business_type is BusinessType.INSERT
    assert meta.save_response is False
    assert meta.save_request is True


def test_exclude_params_are_lowercased() -> None:
    @oper_log("用户管理", exclude_params=["OldPassword", "IdCard"])
    async def endpoint() -> dict:
        return {}

    meta = get_log_meta(endpoint)

    assert meta is not None
    assert meta.exclude_params == frozenset({"oldpassword", "idcard"})


def test_undecorated_endpoint_has_no_meta() -> None:
    async def endpoint() -> dict:
        return {}

    assert get_log_meta(endpoint) is None
