"""通知模块对外的两个入口。别的模块只 import 这里，不碰 models / repository。

    emit()            业务事实发生了 → 登记一条事件，剩下的交给平台
    resolve_action()  业务对象被处理了 → 把相关待办标成已处理

两个都**不 commit**：事务边界属于调用方的用例（`app/infra/db/session.py` 的约定）。
忘了 commit 的后果是通知静默不发 —— 所以业务用例的测试要断言事件真的落库了。

# 为什么处理态由业务域回写，而不是等用户去点通知

审批待办推给我，我在审批系统里直接批了，通知从没被点开过。这时它应该是"已处理 + 未读"
—— 那是合法状态。只靠"用户点通知里的按钮"来改处理态的话，这条待办会永远挂着。

依赖方向必须单向：**通知模块认识业务对象的坐标（ref_type + ref_id），业务域只知道自己的
坐标。** 所以入口按坐标反查，不按 msg_id —— 业务域不该知道通知 id 的存在。
"""

from app.modules.notification.ingest import emit, schedule
from app.modules.notification.resolve import resolve_action

__all__ = ["emit", "resolve_action", "schedule"]
