"""每种登录方式怎么认人。

对应 RuoYi 的 `IAuthStrategy` 那一组实现，但只保留了**各方式真正不同的那一步**：验它自己的
挑战、把凭据换成一个用户。客户端校验、租户校验、记最后登录、签发令牌在所有方式里一模一样，
留在 `AuthService.login` 里。RuoYi 的五个策略各自抄了一遍建 token 的六行代码，改令牌时长
要改五处。

一种方式一个模块，共同的形状在 `base.py`。加一种登录方式：`constants.py` 的 `GrantType` 加
成员、`credentials/` 加一个凭据模块、`api/v1/schemas/` 加请求体变体、这个包里加一个模块、
`api/deps.py` 的注册表加一行。`AuthService` 不动。

包外一律从这里 import，不要点到子模块：换个文件名不该让调用方跟着改。这里把实现全导出来
（而不是只导 `LoginStrategy`），是因为它们是一个封闭集合，唯一的调用方 `api/deps.py`
要的就是全部。
"""

from app.modules.auth.strategies.base import LoginStrategy
from app.modules.auth.strategies.email import EmailLogin
from app.modules.auth.strategies.password import PasswordLogin
from app.modules.auth.strategies.sms import SmsLogin

__all__ = ["EmailLogin", "LoginStrategy", "PasswordLogin", "SmsLogin"]
