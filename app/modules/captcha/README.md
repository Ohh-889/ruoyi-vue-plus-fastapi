# captcha（图形验证码上下文）

登录前的人机校验：出题（发图）+ 验答案。对标 RuoYi 的 `CaptchaController.getCode()`。

## 对外能力

| 入口 | 用途 |
| --- | --- |
| `GET /api/v1/auth/code` | 取一张验证码：返回 `{captcha_enabled, uuid, img}` |
| `application/commands.py::verify_captcha` | 校验答案，**给 auth 模块内部调**，不是 HTTP 接口 |

`img` 是 PNG 的 base64，**不带** `data:image/png;base64,` 前缀，前端自己拼：

```tsx
<img src={`data:image/png;base64,${data.img}`} />
```

`captcha_enabled=false` 时 `uuid` / `img` 都是 `null`，前端据此不显示验证码输入框。

**别的模块要用验证码，只能调 `application/` 里的用例函数**，不能 import `domain/`、
`infrastructure/` 或 `api/`。

## 为什么校验没有独立接口

`verify_captcha` 只在**登录用例内部**被调用。单开一个 `POST /auth/code/verify` 等于送给
攻击者一个不需要账号密码、可以无限试答案的靶子；而验证码的全部意义就是拦住这种自动化重试。

## 业务规则都在哪

- `domain/value_objects.py`：什么样的输入算答对（大小写不敏感、忽略两端空白、答案不能为空）。
- `domain/ports.py::CaptchaCodeStore.take`：**取出即作废**。同一张验证码不能提交两次，
  否则 4 位字符验证码几万次就能撞开。
- `application/commands.py`：开关关闭时不出图、不写 redis；答错也照样作废，必须换新的。

`api/` 里没有一个业务 `if`——`deps.py` 里那个 `if captcha_type == "math"` 是装配，
决定"用哪个实现"，不决定"要不要出验证码"。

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
- **没有短信 / 邮件验证码。** RuoYi 的 `/resource/sms/code`、`/resource/email/code` 需要
  短信网关和邮件设施，等那两个适配器进来再说；它们和图形验证码不是一个上下文（那两个是
  "证明你拥有这个号码/邮箱"，属于账号验证，不是人机校验）。
- **答案存在 redis 里**（`infrastructure/store.py`），换存储只需要另写一个实现同一个
  Protocol 的类，改 `api/v1/deps.py` 里那一行装配。
