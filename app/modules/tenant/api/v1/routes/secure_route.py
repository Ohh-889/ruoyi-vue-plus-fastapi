"""新增租户那条接口用的 Route 类。"""

from app.core.crypto import CryptoRoute
from app.core.operlog import OperLogRoute


class SecureRoute(CryptoRoute, OperLogRoute):
    """既解密请求体又记操作日志。route_class 只能给一个，所以把两件事合成一个类。

    CryptoRoute 在前：日志记的必须是解密之后的参数，反过来存进去的是一串密文。

    每个子路由都要自己声明 `route_class=`，它不从父路由继承。漏了的话那几条写接口照样是
    200，只是一条操作日志都不写。
    """
