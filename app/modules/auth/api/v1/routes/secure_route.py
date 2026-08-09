"""本模块两个子路由共用的 Route 类。"""

from app.core.crypto import CryptoRoute
from app.core.operlog import OperLogRoute


class SecureRoute(CryptoRoute, OperLogRoute):
    """先解密再采集操作日志。两个 Route 都是包一层再调 super()，反过来继承的话日志里记的是密文。

    每个子路由都要自己声明 `route_class=SecureRoute`，它不从父路由继承。漏了的话那几条写
    接口照样是 200，只是一条操作日志都不写。
    """
