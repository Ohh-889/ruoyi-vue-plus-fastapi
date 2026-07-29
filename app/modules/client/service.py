"""客户端模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

规则本身在 `Client` 上，这一层只负责把行取出来、按顺序调用。
"""

from __future__ import annotations

from app.modules.client.exceptions import ClientNotFound
from app.modules.client.repository import ClientRepository


class ClientService:
    def __init__(self, repository: ClientRepository) -> None:
        self._repository = repository

    async def ensure_grant_allowed(self, client_id: str, grant_type: str) -> None:
        """这个端能不能用这种方式登录：客户端存在、开通了这种授权类型、没被停用。

        放在校验账号密码之前：一个没登记的端或者停掉的端，密码对不对都不该让它登进来，
        更不该让它拿登录接口去试密码。
        """
        client = await self._repository.find_by_client_id(client_id)
        if client is None:
            raise ClientNotFound(client_id)
        client.ensure_grant_allowed(grant_type)
