# order（订单上下文）

**这是骨架的示例模块**，用来演示一个限界上下文该怎么分层。真接业务时可以整个删掉，
或者照着它的结构改。

## 对外能力

| 入口 | 用途 |
| --- | --- |
| `POST /api/v1/orders` | 下单 |
| `POST /api/v1/orders/{serial}/pay` | 支付 |
| `POST /api/v1/orders/{serial}/cancel` | 取消（已支付的订单会被拒绝，要走退款） |
| `GET /api/v1/orders/{serial}` | 查询 |

**别的模块要访问订单，只能调 `application/` 里的用例函数**，不能 import `domain/`、
`infrastructure/` 或 `api/`。

## 发出的领域事件

`order.placed` / `order.paid` / `order.cancelled` —— 目前只在聚合里累积、由用例取走后丢弃，
接了事件总线再真正投递（见 `application/commands.py::_publish`）。

## 业务规则都在哪

全部在 `domain/entities.py`：

- 订单至少一行，同一 sku 不能拆成多行
- 只有待支付的订单能支付，重复支付**拒绝**而不是幂等放行（会造成重复扣款）
- 已支付的订单不能取消，必须走退款流程
- 取消必须填原因
- 金额只接受 `Decimal`（拒绝 float）、不能为负、自动量化到两位

`application/`、`api/` 里没有一个业务 `if`。加需求时先问"这条规则属于聚合吗"，
答案基本都是"是"。

## 已知的临时实现

- **订单存在 redis 里**（`infrastructure/repositories.py`），带 7 天过期。骨架还没接数据库，
  真实项目必须换成 `DbOrderRepository` —— 实现同一个 Protocol，领域层和应用层不用改，
  只换 `api/v1/deps.py` 里那一行装配。
- 仓储是 last-write-wins，没有乐观锁。换数据库实现时用行锁或版本号解决。
