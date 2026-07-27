"""验证码的值对象。

这个上下文里没有实体：验证码没有标识、没有生命周期，一次一个、用完即弃，
**它只是一个带比对规则的值**（CLAUDE.md 2.3：只有搬运数据就别建模，有规则才建模）。
这里唯一的规则就是"什么样的输入算答对"，所以规则和数据放在一起，不另设领域服务。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CaptchaCode:
    """验证码的**正确答案**，只存在于服务端。

    对算术验证码来说，它和图上画的东西不是一回事：图上是 `3+5=?`，答案是 `8`。
    """

    value: str

    def __post_init__(self) -> None:
        # 空答案会让 matches("") 恒为真，等于验证码形同虚设。这条不变量守在构造处，
        # 后面所有比对才能不必再判空。
        if not self.value.strip():
            raise ValueError("验证码答案不能为空")

    def matches(self, submitted: str) -> bool:
        """用户输入的算不算对。

        **大小写不敏感**：图上画的是大写，用户不会去按 shift，区分大小写只会制造无效失败，
        并不提高安全性（字符集本来就排除了易混字符）。两端空白一律容忍——手机端输入法
        自动补的那个空格不该让人重来一次。
        """
        return self.value.casefold() == submitted.strip().casefold()


@dataclass(frozen=True, slots=True)
class Captcha:
    """生成出来的一次验证码：给人看的图 + 只有服务端知道的答案。

    图和答案在这里是**成对**出现的，接口层只能拿到图，答案由用例直接交给存储 ——
    这个类型的存在就是为了让"答案不许出现在响应里"在类型上看得见：
    `CaptchaView` 里根本没有放答案的地方。
    """

    code: CaptchaCode
    #: PNG 图片的 base64，**不带** `data:image/png;base64,` 前缀（前缀由前端拼）。
    image_base64: str
