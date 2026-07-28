from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.infra.db import Base
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.user.models import User


@pytest.fixture
def engine() -> Iterator[Engine]:
    """内存 sqlite。唯一约束和默认值都要真的走一遍 SQL 才算验证过。"""
    created = create_engine("sqlite://")
    Base.metadata.create_all(created)

    yield created

    created.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as opened:
        yield opened


def make_user(
    tenant_id: str = DEFAULT_TENANT_ID, username: str = "alice", **overrides: object
) -> User:
    """只填必填列，其余留默认值。用例关心哪一列就自己传哪一列。"""
    return User(tenant_id=tenant_id, username=username, **overrides)
