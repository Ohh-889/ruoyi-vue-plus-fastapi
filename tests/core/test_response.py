from pydantic import BaseModel

from app.core.codes import Code
from app.core.response import R


class Item(BaseModel):
    name: str


def test_ok_uses_the_success_code() -> None:
    envelope = R.ok(Item(name="书"))

    assert envelope.code == Code.SUCCESS
    assert envelope.data == Item(name="书")


def test_ok_without_data_still_has_a_body() -> None:
    """删除类接口没有返回值，也不能返回空 body——前端拿不到 code 就没法判断成败。"""
    envelope = R.ok()

    assert envelope.code == Code.SUCCESS
    assert envelope.data is None


def test_a_message_only_success_must_be_passed_by_keyword() -> None:
    """记录这个坑：位置参数第一个是 data，不是 msg。"""
    wrong = R.ok("保存成功")
    right = R.ok(msg="保存成功")

    assert wrong.data == "保存成功"
    assert right.msg == "保存成功"
    assert right.data is None


def test_fail_keeps_the_given_code() -> None:
    envelope = R.fail("404", "订单不存在")

    assert envelope.code == "404"
    assert envelope.msg == "订单不存在"
    assert envelope.data is None


def test_is_ok_recognises_a_successful_envelope() -> None:
    """给解析下游服务返回的信封用。**拿 code 和 HTTP 200 比会恒为 False**——
    code 是字符串业务码，"0000" 永远不等于 int 200。"""
    assert R.ok(Item(name="书")).is_ok()
    assert not R.ok(Item(name="书")).is_error()


def test_is_error_recognises_a_failed_envelope() -> None:
    assert R.fail("404", "订单不存在").is_error()
    assert not R.fail("404", "订单不存在").is_ok()


def test_the_envelope_serialises_to_exactly_three_keys() -> None:
    """多一个键少一个键都是破坏兼容——前端按 code/msg/data 取值。"""
    assert set(R.ok(Item(name="书")).model_dump().keys()) == {"code", "msg", "data"}


def test_the_generic_parameter_reaches_the_serialised_data() -> None:
    envelope: R[Item] = R.ok(Item(name="书"))

    assert envelope.model_dump() == {"code": "0000", "msg": "ok", "data": {"name": "书"}}
