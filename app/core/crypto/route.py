"""拦截层：自定义 APIRoute，给标了 @api_encrypt 的接口解密请求体、按需加密响应体。

只有标了注解的接口参与，没标的接口带上密钥头也不会被解密。RuoYi 的 CryptoFilter 是反过来
的——全局 filter，任何 PUT/POST 带上头就走解密路径，等于任何一个没人标注解的接口都能被外部
切换成另一套解析逻辑。

不用中间件：中间件看不到路由上的声明，也拿不到 response_model 序列化之后的那个 body。
理由和 OperLogRoute 那边一样。

密钥在路由构造时（也就是应用启动时）就载入，配置缺失当场启动失败。放到请求时再检查的话，
一个"必须加密"的接口会在没配密钥的环境里安静地收明文。
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any, TypeVar

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.routing import APIRoute
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings
from app.core.crypto import messages
from app.core.crypto.envelope import (
    EncryptedPayloadRequired,
    load_private_key,
    load_public_key,
    seal,
    unseal,
)

CRYPTO_META_ATTR = "__api_crypto__"

F = TypeVar("F", bound=Callable[..., Any])
Handler = Callable[[Request], Coroutine[Any, Any, Response]]


@dataclass(frozen=True, slots=True)
class CryptoMeta:
    """一个接口的传输加密声明。"""

    encrypt_response: bool


def api_encrypt(*, response: bool = False) -> Callable[[F], F]:
    """声明这个接口只接受加密的请求体，没带密钥头的请求一律拒掉。

    response=True 时连响应体一起加密。默认不加密响应：要保护的通常是提交上去的密码和
    证件号，返回值加密只会让线上抓包排查变得困难。

    和 @oper_log 一样只在函数上贴属性、不包装函数，包一层容易把 Annotated / Depends
    的类型信息弄丢，FastAPI 靠它做校验和生成 OpenAPI。

    >>> @router.post("/login")
    ... @api_encrypt()
    ... async def login(payload: LoginRequest) -> R[LoginResponse]: ...
    """
    meta = CryptoMeta(encrypt_response=response)

    def decorate(func: F) -> F:
        setattr(func, CRYPTO_META_ATTR, meta)
        return func

    return decorate


def get_crypto_meta(endpoint: Callable[..., Any]) -> CryptoMeta | None:
    """取出 endpoint 上的声明，没标注返回 None。"""
    return getattr(endpoint, CRYPTO_META_ATTR, None)


class CryptoRoute(APIRoute):
    """标了 @api_encrypt 的接口走加解密，没标的原样返回、零开销。"""

    def get_route_handler(self) -> Handler:
        original = super().get_route_handler()
        meta = get_crypto_meta(self.endpoint)
        if meta is None:
            return original

        header = get_settings().api_crypto_header
        private_key, public_key = _load_keys(meta, self.endpoint)

        async def crypto_handler(request: Request) -> Response:
            sealed_key = request.headers.get(header)
            if not sealed_key:
                raise EncryptedPayloadRequired(f"{request.url.path} 缺少 {header} 头")

            plaintext = unseal(sealed_key, await request.body(), private_key)
            decrypted = messages.replace_request_body(
                request, plaintext, content_type="application/json"
            )
            response = await original(decrypted)

            if public_key is None:
                return response
            return _seal_response(response, public_key, header)

        return crypto_handler


def _load_keys(
    meta: CryptoMeta, endpoint: Callable[..., Any]
) -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey | None]:
    """启动期把密钥载入，缺一个就让应用起不来。

    错在开发期很吵，但不会带到线上——一个标了"必须加密"却在收明文的接口，从响应上是看
    不出来的。
    """
    settings = get_settings()
    where = f"{endpoint.__module__}.{endpoint.__qualname__}"

    if not settings.api_crypto_private_key:
        raise RuntimeError(f"{where} 标了 @api_encrypt，但没有配置 API_CRYPTO_PRIVATE_KEY")

    private_key = load_private_key(settings.api_crypto_private_key)
    if not meta.encrypt_response:
        return private_key, None

    if not settings.api_crypto_public_key:
        raise RuntimeError(
            f"{where} 标了 @api_encrypt(response=True)，但没有配置 API_CRYPTO_PUBLIC_KEY"
        )
    return private_key, load_public_key(settings.api_crypto_public_key)


def _seal_response(response: Response, public_key: rsa.RSAPublicKey, header: str) -> Response:
    """把响应体换成密文，密钥放头里。

    只有走 response_model 序列化出来的响应才有 body。StreamingResponse / FileResponse
    没有，这里直接抛而不是放行——标了 response=True 却明文发出去是安全问题，不是小瑕疵。
    """
    body = getattr(response, "body", None)
    if body is None:
        raise TypeError(f"{type(response).__name__} 没有 body，无法加密响应，去掉 response=True")

    sealed_key, sealed_body = seal(body, public_key)
    return messages.replace_response_body(
        response, sealed_body, media_type="text/plain", extra_headers={header: sealed_key}
    )
