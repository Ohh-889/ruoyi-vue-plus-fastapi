from email.message import EmailMessage

import pytest

from app.infra.mail import MailConfig, Sender

HOST = "smtp.example.com"


class RecordingTransport:
    """记下发过的信，不连任何 SMTP 服务器。

    可以指定一个异常，用来验证 Mailer 的异常翻译和失败日志。
    """

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sent: list[tuple[EmailMessage, Sender]] = []

    async def send(self, message: EmailMessage, sender: Sender) -> None:
        self.sent.append((message, sender))
        if self.error is not None:
            raise self.error

    @property
    def last_message(self) -> EmailMessage:
        return self.sent[-1][0]

    @property
    def last_sender(self) -> Sender:
        return self.sent[-1][1]


@pytest.fixture
def config() -> MailConfig:
    return MailConfig(
        host=HOST,
        port=465,
        user="ops@example.com",
        password="secret",
        from_addr="客服 <no-reply@example.com>",
    )


@pytest.fixture
def transport() -> RecordingTransport:
    return RecordingTransport()
