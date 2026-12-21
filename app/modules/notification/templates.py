"""渲染：消息 → 各渠道的具体载荷。

# 为什么按渠道分型，不是"渲染出一段文字然后各渠道发出去"

读了 infra/mail 和 infra/sms 才发现两者的载荷形状根本不同：

    邮件   mailer.send(to=[...], subject=..., text=..., html=...) → Message-ID
    短信   sms.send(to=..., template_id=..., params={...})        → 服务商流水号

短信**不能自由发文案** —— 运营商要求模板预先报备。所以"渲染成一段话"这个模型对短信是错的，
渲染阶段必须能产出 `(template_id, params)` 这种形状。载荷做成联合类型，各适配器只认自己那种。

# 文案存哪

**文件做基线，库做覆盖层**（本文只实现基线）：

    文件（git，按 locale 分目录的 JSON）  基线，走翻译流程，必须完整
    数据库（P1）                        覆盖层，运营临时改，可以为空
    渲染时：库里有覆盖 → 用覆盖；否则 → 用文件基线

顺序不能反。库做基线的话，"新增一种语言"就变成了数据库迁移。而文件做基线还有个好处：
整条翻译产业链（提取 → 送翻 → 回填 → PR）是围绕文件构建的，Crowdin/Weblate 都吃文件，
翻译公司不会登录后台去点击。

格式用 JSON 不用 YAML，是为了对齐前端已有的
`packages/web/admin-i18n/src/langs/{zh-cn,en-us}/*.json` —— 前后端一致比格式偏好重要。

# 变量缺失是错误，不是"尽力而为"

`Template.substitute` 抛 KeyError（信息太少），`safe_substitute` 把 `$actorName` 原样发给
用户（更糟）。两个都不能直接用 —— 这里先按声明校验，缺变量抛 TemplateVariableMissing。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from html import escape
from pathlib import Path
from string import Template
from typing import Any

import structlog

from app.modules.notification.constants import Channel

logger = structlog.get_logger(__name__)

# 文案基线目录。按 locale 分子目录，和前端 admin-i18n 一致。
TEMPLATE_ROOT = Path(__file__).parent / "templates"
DEFAULT_LOCALE = "zh-CN"
# 找不到目标语言时的回退链。回退发生时记指标 —— 否则会长期悄悄发错语言。
FALLBACK_CHAIN = ("zh-CN", "en-US")


class TemplateNotFound(Exception):
    """模板键在基线文件里没有。装配问题：规则引用了一个不存在的模板。"""


class TemplateVariableMissing(Exception):
    """渲染时缺变量。

    宁可让这条消息进死信也不发一封带着 `$actorName` 的邮件出去 —— 后者会被用户截图。
    """

    def __init__(self, template_key: str, missing: list[str]) -> None:
        super().__init__(f"模板 {template_key} 缺少变量：{', '.join(missing)}")
        self.missing = missing


@dataclass(frozen=True, slots=True)
class MailPayload:
    """邮件是自由文本。html 传了就同时带一份 HTML 版本，客户端自己挑。"""

    subject: str
    text: str
    html: str | None = None


@dataclass(frozen=True, slots=True)
class SmsPayload:
    """短信是模板制：运营商要求模板预先报备，发的是 template_id + 参数，不是一段话。

    P0 不实现短信适配器，但这个类型现在就定下来 —— 留到以后改类型的话，
    渲染层和投递层的签名都要跟着变。
    """

    template_id: str
    params: Mapping[str, str]


ChannelPayload = MailPayload | SmsPayload


class TemplateRegistry:
    """按 (key, locale, channel) 取文案并渲染。

    基线文件在进程启动时一次读完（模板数量是几十条量级，全放内存没有问题），
    所以渲染路径上没有 IO。改文案要重启 —— P1 的库覆盖层解决这个。
    """

    def __init__(self, root: Path | None = None) -> None:
        self._root = root or TEMPLATE_ROOT
        self._cache: dict[str, dict[str, Any]] = {}

    def _load(self, locale: str) -> dict[str, Any]:
        if locale not in self._cache:
            path = self._root / f"{locale}.json"
            self._cache[locale] = (
                json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            )
        return self._cache[locale]

    def _resolve(self, key: str, locale: str) -> tuple[dict[str, Any], str]:
        """取模板定义，带回退链。返回 (定义, 实际用的 locale)。"""
        for candidate in (locale, *FALLBACK_CHAIN):
            found = self._load(candidate).get(key)
            if found is not None:
                if candidate != locale:
                    # 回退要留痕，否则"这个用户一直收到中文邮件"没人发现
                    logger.info("模板回退", key=key, requested_locale=locale, used_locale=candidate)
                return found, candidate
        raise TemplateNotFound(f"模板 {key} 在任何语言下都不存在")

    def render(
        self,
        key: str,
        channel: Channel,
        variables: Mapping[str, Any],
        *,
        locale: str = DEFAULT_LOCALE,
    ) -> ChannelPayload:
        """渲染成目标渠道的载荷。

        每个渠道单独写文案，**不做自动截断**：push 限 100 字符不是"把站内文案截到 100"，
        是"为 push 写一句 100 字符内说得清的话"—— 自动截断会在句子中间断开。
        """
        definition, _ = self._resolve(key, locale)
        variants = definition.get("variants", {})
        variant = variants.get(channel.value)
        if variant is None:
            raise TemplateNotFound(f"模板 {key} 没有 {channel.value} 渠道的文案")

        declared = definition.get("variables", {})
        self._check(key, declared, variables)

        if channel is Channel.EMAIL:
            # 只转义 HTML 正文里的外部文案，邮件主题和纯文本仍用原值。
            html = variant.get("html")
            return MailPayload(
                subject=_fill(variant["subject"], variables),
                text=_fill(variant["text"], variables),
                html=_fill(html, {k: escape(str(v)) for k, v in variables.items()})
                if html
                else None,
            )
        if channel is Channel.SMS:
            return SmsPayload(
                template_id=variant["templateId"],
                params={k: str(_fill(v, variables)) for k, v in variant.get("params", {}).items()},
            )
        raise TemplateNotFound(f"渠道 {channel.value} 不需要渲染（站内直接读消息表）")

    @staticmethod
    def _check(key: str, declared: Mapping[str, Any], variables: Mapping[str, Any]) -> None:
        missing = [
            name
            for name, spec in declared.items()
            if spec.get("required", True) and variables.get(name) in (None, "")
        ]
        if missing:
            raise TemplateVariableMissing(key, missing)


def _fill(template: str, variables: Mapping[str, Any]) -> str:
    """`${name}` 占位替换。

    用 substitute 而不是 safe_substitute：走到这里变量已经过校验，还缺就是声明和文案对不上，
    那时抛 KeyError 比把 `${name}` 发给用户好。
    """
    return Template(template).substitute(variables)


_registry: TemplateRegistry | None = None


def get_registry() -> TemplateRegistry:
    global _registry
    if _registry is None:
        _registry = TemplateRegistry()
    return _registry


def set_registry(registry: TemplateRegistry | None) -> None:
    """测试用。"""
    global _registry
    _registry = registry
