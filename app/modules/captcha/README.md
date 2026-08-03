# captcha（图形验证码）

登录前的人机校验：出题（发图）+ 验答案。对标 RuoYi 的 `CaptchaController.getCode()`。

**这是普通档模块的现成范例**：用例、持久化、能力实现各占一个文件，不建 `domain/`
`application/` `infrastructure/` 三层目录。要看复杂档长什么样，去 `app/modules/order/`。

## 对外能力

| 入口 | 用途 |
| --- | --- |
| `GET /api/v1/auth/code` | 取一张验证码：返回 `{captcha_enabled, uuid, img}` |
| `CaptchaService.verify()` | 校验答案，**给 auth 模块内部调**，不是 HTTP 接口 |

`img` 是 PNG 的 base64，**不带** `data:image/png;base64,` 前缀，前端自己拼：

```tsx
<img src={`data:image/png;base64,${data.img}`} />
```

`captcha_enabled=false` 时 `uuid` / `img` 都是 `null`，前端据此不显示验证码输入框。

**别的模块要用验证码，只能调 `service.py`**，不能 import 本模块的其他文件。

## 目录：哪些文件会因为发 v2 而多出一份

```
api/
├── deps.py            装配：按配置选生成器、注入 redis，全模块唯一一处。不随版本变
└── v1/
    ├── routes.py      路由，没有一个业务 if
    └── schemas.py     对外契约，改动 = 破坏兼容
service.py             用例编排 + 本模块全部业务规则
repository.py          答案在 redis 里怎么存，key 拼法和 TTL 只出现在这里
generators/            出题 + 画图，一种验证码一个模块
constants.py           不需要配置化的常量（命名空间、字符集、图片尺寸）
exceptions.py          业务异常 + 它们的 HTTP 映射
```

判据是"这个文件会不会因为发 v2 而出现第二份"。会的进 `v1/`，不会的留在外面。装配的是
service 和 repository，和契约版本无关，所以 `deps.py` 在 `api/` 根上而不是 `api/v1/` 里。

**`api/v1/schemas.py` 里的类型不出 `api/`。** `service.issue()` 交回的是 `Challenge`
（标识 + 图），验证码关着时是 `None`，接口层用 `CaptchaResponse.from_challenge()` 转成对外
那三个字段。让用例直接返回响应体会短几行，代价是 v2 一来就得动 `service.py`。

加一种验证码就是往 `generators/` 加一个文件，再去 `api/deps.py` 那个 `if` 上加一行，
别处不用动。

## 为什么校验没有独立接口

`verify` 只在**登录用例内部**被调用。单开一个 `POST /auth/code/verify` 等于送给攻击者一个
不需要账号密码、可以无限试答案的靶子；而验证码的全部意义就是拦住这种自动化重试。

## 业务规则（全在 `service.py`）

- 开关关闭时不出图、不写 redis，只告诉前端别显示输入框
- 什么样的输入算答对：大小写不敏感、忽略两端空白、**空答案永不通过**
- 取出即作废（`GETDEL` 原子操作），**答错也一样**——同一张图不能反复试

规则长到第 4 条、或者开始出现状态流转时，就该拆成 `domain/` + `application/`。现在还差得远。

## 配置

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `CAPTCHA_ENABLED` | `true` | 关掉后登录就失去了唯一的机器人防线，只在内网/本地开发时关 |
| `CAPTCHA_TYPE` | `char` | `char` 字符验证码 / `math` 算术验证码 |
| `CAPTCHA_CHAR_LENGTH` | `4` | 字符验证码位数 |
| `CAPTCHA_NUMBER_LENGTH` | `1` | 算术验证码每个操作数的位数，给人心算别调大 |
| `CAPTCHA_EXPIRE_MINUTES` | `2` | 有效期，对齐 RuoYi 的 `CAPTCHA_EXPIRATION` |

## 已知的缺口

- **没有限流。** RuoYi 在这个接口上挂了 `@RateLimiter(time=60, count=10, limitType=IP)`：
  画图是 CPU 活（约 1ms/张），不限流的话单个 IP 循环调用就是一条廉价的资源耗尽路径。
  骨架还没有限流设施，接上之后（`app/infra/redis/ratelimit.py`）要给这个接口加上。
  **限流不写进本模块**——登录、注册、发短信都要用，属于横切设施。
- **没有场景绑定（scene）。** 现在同一张验证码理论上可以用在任何流程。做法是把场景拼进
  key（`captcha:login:{uuid}`），错场景天然查不到。等 auth 模块落地、真的出现第二个使用
  场景时再加。
- **没有错误次数限制**，这是**有意的**：图形验证码答错即作废更安全，重出一张成本≈0。
  "允许错 N 次"那条规则属于短信/邮件验证码——重发要花钱、有到达延迟，卡死用户的代价高。
- **答案存在 redis 里**（`repository.py`），换存储只需要改那一个文件 + `api/deps.py`
  里那一行装配。
