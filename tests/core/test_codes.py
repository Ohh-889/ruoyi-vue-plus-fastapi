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


# 允许使用流程码的异常，逐个点名。认证流程之外的业务错误一律不该出现在这里：
# 症状是"下单失败后用户莫名被登出"，能查一整天。
FLOW_CODE_USERS = {
    "NotAuthenticated": Code.LOGOUT,
    "DeviceKicked": Code.LOGOUT,
    # 8888 不是 9999：闲置超时时刷新令牌也一起作废了，让前端跑去续签只会绕一圈再回登录页。
    "SessionIdle": Code.LOGOUT,
    "InvalidRefreshToken": Code.LOGOUT,
    "SessionUserGone": Code.LOGOUT,
    "AccessTokenExpired": Code.TOKEN_EXPIRED,
}


def test_only_the_named_exceptions_use_a_frontend_flow_code() -> None:
    """名单要精确相等，不是"包含"。新加一个就得改这份名单，改的人自然会去想清楚前端拿到
    它会走哪条路（跳登录页还是自动续签），而不是顺手复制一个码。

    刻意 import `app.main`：只有组装根跑完，各模块的映射才都登记进 ERROR_MAPPINGS，
    这条才是对完整注册表的检查而不是对半张表的检查。
    """
    import app.main  # noqa: F401  组装根，触发各模块 register_error_mappings
    from app.core.exceptions import ERROR_MAPPINGS

    flow_codes = {Code.TOKEN_EXPIRED, Code.LOGOUT, Code.MODAL_LOGOUT}
    actual = {
        exc.__name__: mapping.business_code
        for exc, mapping in ERROR_MAPPINGS.items()
        if mapping.business_code in flow_codes
    }

    assert actual == FLOW_CODE_USERS


def test_no_mapping_uses_a_code_reserved_by_the_frontend() -> None:
    """这几个码后端没有赋予含义，但前端见到它们照样会登出或续签。"""
    import app.main  # noqa: F401  组装根，触发各模块 register_error_mappings
    from app.core.exceptions import ERROR_MAPPINGS

    stolen = {
        exc.__name__: mapping.business_code
        for exc, mapping in ERROR_MAPPINGS.items()
        if mapping.business_code in RESERVED_BY_FRONTEND
    }

    assert not stolen, f"这些映射占用了前端的备用码：{stolen}"
