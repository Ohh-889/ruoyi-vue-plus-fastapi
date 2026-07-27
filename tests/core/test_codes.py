from app.core.codes import RESERVED_BY_FRONTEND, Code


def test_success_code_matches_the_frontend_env() -> None:
    """前端 `.env` 的 VITE_SERVICE_SUCCESS_CODE=0000 是字符串比较，
    改成 int 或 "200" 会让所有请求被判定为失败。"""
    assert Code.SUCCESS == "0000"


def test_codes_are_unique() -> None:
    """StrEnum 会把重复值悄悄变成别名（`Code.LOGOUT is Code.X`），不报错。"""
    values = [member.value for member in Code]

    assert len(values) == len(set(values))
    assert len(list(Code)) == len(values)


def test_named_codes_never_overlap_the_reserved_range() -> None:
    assert not {member.value for member in Code} & RESERVED_BY_FRONTEND


def test_no_registered_error_mapping_steals_a_frontend_flow_code() -> None:
    """业务错误误用 9999/8888，症状是"下单失败后用户莫名被登出"，能查一整天。

    刻意 import `app.main`：只有组装根跑完，各模块的映射才都登记进 ERROR_MAPPINGS，
    这条才是对**完整**注册表的检查而不是对半张表的检查。
    """
    import app.main  # noqa: F401  组装根，触发各模块 register_error_mappings
    from app.core.exceptions import ERROR_MAPPINGS

    flow_codes = {Code.TOKEN_EXPIRED, Code.LOGOUT, Code.MODAL_LOGOUT} | RESERVED_BY_FRONTEND
    stolen = {
        exc.__name__: mapping.business_code
        for exc, mapping in ERROR_MAPPINGS.items()
        if mapping.business_code in flow_codes
    }

    assert not stolen, f"这些映射占用了前端的流程码：{stolen}"
