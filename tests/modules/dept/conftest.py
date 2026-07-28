from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.infra.db import Base
from app.infra.db.tenant import DEFAULT_TENANT_ID
from app.modules.dept.models import Dept


@pytest.fixture
def engine() -> Iterator[Engine]:
    created = create_engine("sqlite://")
    Base.metadata.create_all(created)

    yield created

    created.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as opened:
        yield opened


def make_dept(
    dept_id: int, ancestors: str, *, parent_id: int = 0, name: str = "部门", **overrides: object
) -> Dept:
    """直接给定 ancestors，用来摆出各种树形。改结构的用例走 attach_to。"""
    return Dept(
        id=dept_id,
        tenant_id=DEFAULT_TENANT_ID,
        parent_id=parent_id,
        ancestors=ancestors,
        dept_name=name,
        **overrides,
    )
