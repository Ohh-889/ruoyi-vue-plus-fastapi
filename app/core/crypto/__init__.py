"""接口传输加解密：声明 / 拦截 / 算法 三层解耦。

用法：接口上标 @api_encrypt，路由用 CryptoRoute 作为 route_class，其余自动完成。

    router = APIRouter(route_class=CryptoRoute)

    @router.post("/login")
    @api_encrypt()
    async def login(...): ...

保护的是明文不落进 devtools、网关日志和抓包，不是认证也不是授权 —— 公钥在前端 JS 里，
攻击者照样构造得出合法密文。

字段落库加密是另一回事，见 app/core/fieldcrypt.py：那边的密钥只有服务端有，要能轮换。
"""

from app.core.crypto.envelope import (
    CryptoError,
    EncryptedPayloadRequired,
    MalformedEncryptedPayload,
    load_private_key,
    load_public_key,
    seal,
    unseal,
)
from app.core.crypto.route import CryptoMeta, CryptoRoute, api_encrypt, get_crypto_meta

__all__ = [
    "CryptoError",
    "CryptoMeta",
    "CryptoRoute",
    "EncryptedPayloadRequired",
    "MalformedEncryptedPayload",
    "api_encrypt",
    "get_crypto_meta",
    "load_private_key",
    "load_public_key",
    "seal",
    "unseal",
]
