"""登录方式的分派：请求体变体、凭据、GrantType、策略注册表四者必须配套。

这四处是加一种登录方式要改的全部地方。RuoYi 靠"容器里有没有这个 bean"在运行时发现漏配，
这里靠下面这几条在提交前发现。
"""

from __future__ import annotations

from typing import Annotated, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.modules.auth.api.v1.schemas import LoginRequest
from app.modules.auth.constants import GrantType
from app.modules.auth.dependencies import get_login_strategies

from .conftest import (
    ALICE_EMAIL,
    ALICE_PHONE,
    PC_CLIENT_ID,
    FakeCaptchaService,
    FakeEmailCodeService,
    FakeSmsCodeService,
    FakeUserService,
    a_lockout,
    make_email_login,
    make_sms_login,
)


def login_variants() -> list[type[BaseModel]]:
    """`Annotated[A | B, Body(...)]` 里的 A、B。"""
    union, *_ = get_args(LoginRequest)
    return list(get_args(union))


def tag_of(variant: type[BaseModel]) -> GrantType:
    """变体上 `grant_type: Literal[GrantType.X]` 里的那个 X。"""
    (tag,) = get_args(variant.model_fields["grant_type"].annotation)
    return tag


def strategy_registry() -> dict[GrantType, object]:
    return dict(
        get_login_strategies(
            FakeUserService(),  # type: ignore[arg-type]
            FakeCaptchaService(enabled=False),  # type: ignore[arg-type]
            a_lockout(),
            make_email_login(FakeUserService(), FakeEmailCodeService()),
            make_sms_login(FakeUserService(), FakeSmsCodeService()),
        )
    )


def test_every_request_variant_has_a_strategy() -> None:
    """漏配的话，登录会在 `self._strategies[...]` 上抛 KeyError，对外是 500。"""
    assert {tag_of(variant) for variant in login_variants()} == set(strategy_registry())


def test_every_grant_type_is_implemented() -> None:
    """枚举是给 sys_client 那一列用的词汇表，写了却没实现等于承诺了做不到的事。"""
    assert set(GrantType) == set(strategy_registry())


def test_every_entry_is_really_a_strategy() -> None:
    """注册表是按位置装配的，实参顺序错了照样建得出一个键齐全的 dict —— 上面两条只看键，
    值是什么它们发现不了，直到某次登录在 `identify` 上炸掉。"""
    registry = strategy_registry()

    assert all(callable(getattr(strategy, "identify", None)) for strategy in registry.values())


def test_an_unknown_grant_type_is_refused_by_the_request_body() -> None:
    """支持哪几种由联合的成员决定，代码里没有第二处清单。

    social 是种子数据的 sys_client.grant_type 里有、但服务端还没实现的那一种——客户端那一列
    开通了什么和服务端做了什么是两回事，这条卡的就是后者。
    """
    with pytest.raises(ValidationError) as caught:
        TypeAdapter(LoginRequest).validate_python(
            {"grantType": "social", "clientId": PC_CLIENT_ID, "userName": "alice", "password": "x"}
        )

    # 报错里直接列出认得的 tag，调用方不用去翻文档
    assert "password" in str(caught.value)


# 每种方式一个能通过校验的最小请求体
LOGIN_BODIES = [
    (
        {"grantType": "password", "clientId": PC_CLIENT_ID, "userName": "a", "password": "b"},
        GrantType.PASSWORD,
    ),
    (
        {
            "grantType": "email",
            "clientId": PC_CLIENT_ID,
            "email": ALICE_EMAIL,
            "emailCode": "123456",
        },
        GrantType.EMAIL,
    ),
    (
        {
            "grantType": "sms",
            "clientId": PC_CLIENT_ID,
            "phone": ALICE_PHONE,
            "smsCode": "123456",
        },
        GrantType.SMS,
    ),
]


@pytest.mark.parametrize(("body", "expected"), LOGIN_BODIES)
def test_the_body_is_parsed_into_the_variant_its_tag_names(
    body: dict[str, str], expected: GrantType
) -> None:
    parsed = TypeAdapter(LoginRequest).validate_python(body)

    assert parsed.grant_type == expected


@pytest.mark.parametrize(("body", "expected"), LOGIN_BODIES)
def test_a_body_turns_into_credentials_for_its_own_grant_type(
    body: dict[str, str], expected: GrantType
) -> None:
    """请求体和凭据是两套类型，`to_credentials` 翻错的话登录会拿另一种方式的策略去认人，
    而上面那几条只看请求体，发现不了。"""
    credentials = TypeAdapter(LoginRequest).validate_python(body).to_credentials()

    assert credentials.grant_type == expected
    assert expected in strategy_registry()


def test_a_body_missing_its_own_required_fields_is_refused() -> None:
    """每种方式各要哪些字段是分开声明的，邮箱登录不传验证码不该被当成"可选"。"""
    with pytest.raises(ValidationError):
        TypeAdapter(LoginRequest).validate_python(
            {"grantType": "email", "clientId": PC_CLIENT_ID, "email": ALICE_EMAIL}
        )


def test_password_fields_do_not_leak_into_the_email_body() -> None:
    """两种方式各自的凭据字段不该互相污染：邮箱登录带 password 不代表它会去验密码。"""
    parsed = TypeAdapter(LoginRequest).validate_python(
        {
            "grantType": "email",
            "clientId": PC_CLIENT_ID,
            "email": ALICE_EMAIL,
            "emailCode": "123456",
        }
    )

    assert not hasattr(parsed, "password")


def test_the_union_is_annotated_with_a_discriminator() -> None:
    """没有 discriminator 时 pydantic 会挨个试变体，报错变成一堆并列的分支，而且
    "缺字段"会被说成"不匹配任何变体"，调用方看不出到底该补什么。"""
    _, *metadata = get_args(LoginRequest)

    assert any(getattr(item, "discriminator", None) == "grant_type" for item in metadata)


def test_login_request_is_still_an_annotated_union() -> None:
    """上面几条都建立在这个形状上，改形状时它们要一起改。"""
    assert LoginRequest.__class__ is Annotated[int, "x"].__class__


def login_examples() -> dict[str, dict[str, object]]:
    _, *metadata = get_args(LoginRequest)
    (examples,) = (item.openapi_examples for item in metadata if hasattr(item, "openapi_examples"))
    return examples


def test_every_variant_has_a_documented_example() -> None:
    """Swagger 只按联合的第一个成员生成示例，新方式漏了示例在文档上等于不存在。"""
    assert {tag_of(variant) for variant in login_variants()} == set(login_examples())


@pytest.mark.parametrize("tag", list(GrantType))
def test_a_documented_example_really_parses_into_its_own_variant(tag: GrantType) -> None:
    """示例是照着字段别名手写的，改了别名而没改示例的话，照着文档发的请求会 422。"""
    parsed = TypeAdapter(LoginRequest).validate_python(login_examples()[tag]["value"])

    assert parsed.grant_type == tag
