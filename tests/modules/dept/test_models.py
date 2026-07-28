import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infra.db.mixins import DelFlag
from app.modules.dept.constants import ROOT_DEPT_ID
from app.modules.dept.exceptions import DeptCycle
from app.modules.dept.models import Dept
from app.shared.enums import Status

from .conftest import make_dept


def test_defaults_land_on_a_freshly_inserted_row(session: Session) -> None:
    session.add(Dept(tenant_id="000000", dept_name="总公司"))
    session.commit()

    dept = session.scalars(select(Dept)).one()
    assert dept.parent_id == ROOT_DEPT_ID
    assert dept.status == Status.NORMAL
    assert dept.order_num == 0
    assert dept.del_flag == DelFlag.EXISTS


def test_a_department_under_the_root_reports_itself_as_root() -> None:
    assert make_dept(100, "0").is_root


def test_a_nested_department_is_not_root() -> None:
    assert not make_dept(101, "0,100", parent_id=100).is_root


def test_ancestor_ids_are_parsed_in_order() -> None:
    assert make_dept(103, "0,100,101", parent_id=101).ancestor_ids == [0, 100, 101]


def test_attaching_to_a_parent_updates_both_columns() -> None:
    """只改 parent_id 不改 ancestors 的话，两种查法会给出互相矛盾的树。"""
    parent = make_dept(100, "0")
    child = make_dept(999, "", parent_id=0)

    child.attach_to(parent)

    assert child.parent_id == 100
    assert child.ancestors == "0,100"


def test_attaching_to_a_grandparent_keeps_the_whole_path() -> None:
    grandchild = make_dept(999, "")
    grandchild.attach_to(make_dept(101, "0,100", parent_id=100))

    assert grandchild.ancestors == "0,100,101"


def test_attaching_to_none_moves_the_department_to_the_root() -> None:
    dept = make_dept(103, "0,100,101", parent_id=101)

    dept.attach_to(None)

    assert dept.parent_id == ROOT_DEPT_ID
    assert dept.ancestors == "0"


def test_a_department_cannot_be_attached_to_itself() -> None:
    dept = make_dept(100, "0")

    with pytest.raises(DeptCycle):
        dept.attach_to(dept)


def test_a_department_cannot_be_attached_below_its_own_descendant() -> None:
    """成环之后按 ancestors 查子树会漏掉一整支，拼树的接口会无限递归，两边都不报错。"""
    parent = make_dept(100, "0")
    descendant = make_dept(103, "0,100,101", parent_id=101)

    with pytest.raises(DeptCycle):
        parent.attach_to(descendant)


def test_descendants_include_children_and_grandchildren(session: Session) -> None:
    session.add_all(
        [
            make_dept(100, "0", name="总公司"),
            make_dept(101, "0,100", parent_id=100, name="深圳"),
            make_dept(103, "0,100,101", parent_id=101, name="研发"),
        ]
    )
    session.commit()
    root = session.get(Dept, 100)

    found = session.scalars(select(Dept).where(root.descendants_filter())).all()

    assert sorted(d.id for d in found) == [101, 103]


def test_descendants_exclude_a_department_with_a_longer_id_prefix(session: Session) -> None:
    """写成 LIKE '0,100%' 的话，1000 号部门的下级会被算进 100 号里。"""
    session.add_all(
        [
            make_dept(100, "0"),
            make_dept(101, "0,100", parent_id=100),
            make_dept(1000, "0"),
            make_dept(1001, "0,1000", parent_id=1000),
        ]
    )
    session.commit()
    root = session.get(Dept, 100)

    found = session.scalars(select(Dept).where(root.descendants_filter())).all()

    assert [d.id for d in found] == [101]


def test_descendants_do_not_include_the_department_itself(session: Session) -> None:
    session.add_all([make_dept(100, "0"), make_dept(101, "0,100", parent_id=100)])
    session.commit()
    root = session.get(Dept, 100)

    found = session.scalars(select(Dept).where(root.descendants_filter())).all()

    assert 100 not in [d.id for d in found]
