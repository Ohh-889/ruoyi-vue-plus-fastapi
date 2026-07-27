from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "skroc-fast"
    app_env: str = "development"
    app_debug: bool = False
    api_prefix: str = "/api"

    redis_url: str = "redis://localhost:6379/0"
    # 所有 redis key 的统一前缀，留空则不加前缀
    redis_prefix: str = "skroc"
    redis_decode_responses: bool = True

    # 操作日志的 IP 是否信任 X-Forwarded-For。该头客户端可伪造，只有确认前面挂了会覆写它的
    # 可信代理时才打开，否则审计日志里的 IP 不可信。
    oper_log_trust_proxy: bool = False

    # 接口传输加解密。只有标了 @api_encrypt 的接口参与，标了就必须配好密钥，否则启动失败。
    # 这个头名是和前端约定的契约，两边要一起改。
    api_crypto_header: str = "X-Encrypt-Key"
    # 解请求用的 RSA 私钥（PEM，换行写成 \n），客户端持有配对的公钥
    api_crypto_private_key: str = ""
    # 加密响应用的 RSA 公钥（PEM），客户端持有配对的私钥。只有 @api_encrypt(response=True)
    # 才需要。注意这两个不是一对，是两对密钥各取一半。
    api_crypto_public_key: str = ""

    # 字段落库加密。格式 `id1:base64密钥,id2:base64密钥`，密钥 32 字节。
    # 用过的 id 永远不能删：密文里记着用的是哪个，删掉那批数据就再也解不开。
    field_crypto_keys: str = ""
    # 新数据用哪个密钥写。轮换就是加一个新密钥、把这里指过去，旧数据不用动。
    field_crypto_active_key: str = ""
    # blind index 的 HMAC 密钥，和上面那组分开。它一换，所有索引列都要重算。
    field_crypto_index_key: str = ""

    # 图形验证码。关掉后 GET /auth/code 只回一个 captcha_enabled=false，不出图也不写 redis，
    # 前端据此不显示验证码输入框。关掉等于登录接口失去了唯一的机器人防线，只在内网部署
    # 或本地开发时关。
    captcha_enabled: bool = True
    # char：图上画什么答案就是什么；math：图上是算式（3+5=?），答案是算出来的结果。
    captcha_type: Literal["char", "math"] = "char"
    # 字符验证码的位数。4 位是可用性和强度的常规折中，再长用户会开始抱怨。
    captcha_char_length: int = 4
    # 算术验证码每个操作数的位数：1 → 个位数相加，2 → 两位数。给人心算，不要调大。
    captcha_number_length: int = 1
    # 验证码有效期（分钟）。对齐 RuoYi 的 CAPTCHA_EXPIRATION=2：够填完表单，又短到让
    # 打码平台来不及批量转卖。
    captcha_expire_minutes: int = 2

    # 邮件发送。默认关闭，关着时调用发信会抛错而不是静默丢弃，免得上线后以为发出去了。
    mail_enabled: bool = False
    mail_host: str = ""
    mail_port: int = 465
    # SMTP 登录账号，留空表示服务器不需要认证（内网 relay）
    mail_user: str = ""
    # 多数邮箱服务商这里要填授权码而不是登录密码
    mail_password: str = ""
    # 默认发件地址，留空回落到 mail_user。可以写成 `客服 <no-reply@example.com>`
    mail_from: str = ""
    # 465 端口用 mail_ssl，587 端口用 mail_starttls，两个不能同时开。
    # 都关表示明文连接，此时只要服务器支持就仍会自动升级到 STARTTLS。
    mail_ssl: bool = True
    mail_starttls: bool = False
    # 单次发信的整体超时（秒）。发信在请求线程里同步等待，超时过长会把连接池占死。
    mail_timeout: float = 10.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
