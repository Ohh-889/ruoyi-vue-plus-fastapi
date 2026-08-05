"""用户管理的部门树接口。"""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.api.deps import get_super_admin
from app.modules.dept.api.v1.schemas import DeptTreeQuery
from app.modules.dept.dependencies import get_dept_service
from app.modules.dept.service import DeptTreeCriteria, DeptTreeNode
from app.shared.enums import Status


class FakeDeptService:
    def __init__(self, nodes: list[DeptTreeNode]) -> None:
        self.nodes = nodes
        self.queries: list[DeptTreeCriteria] = []

    async def tree(self, criteria: DeptTreeCriteria) -> list[DeptTreeNode]:
        self.queries.append(criteria)
        return self.nodes


def test_dept_tree_uses_ruoyi_filters_and_returns_hutool_tree_shape(
    client: TestClient, v1_prefix: str
) -> None:
    depts = FakeDeptService(
        [
            DeptTreeNode(
                id=100,
                parent_id=0,
                label="若依科技",
                weight=0,
                disabled=False,
                children=[
                    DeptTreeNode(
                        id=101,
                        parent_id=100,
                        label="停用部门",
                        weight=1,
                        disabled=True,
                    )
                ],
            )
        ]
    )
    app.dependency_overrides[get_super_admin] = lambda: object()
    app.dependency_overrides[get_dept_service] = lambda: depts

    try:
        response = client.get(
            f"{v1_prefix}/system/dept/deptTree",
            params={
                "deptName": "若依",
                "deptCategory": "company",
                "status": "0",
                "belongDeptId": 100,
                "params[beginTime]": "2026-08-01T00:00:00Z",
                "params[endTime]": "2026-08-31T23:59:59Z",
            },
        )
    finally:
        app.dependency_overrides.pop(get_super_admin, None)
        app.dependency_overrides.pop(get_dept_service, None)

    assert response.status_code == 200
    assert response.json() == {
        "code": "0000",
        "msg": "ok",
        "data": [
            {
                "id": 100,
                "parentId": 0,
                "label": "若依科技",
                "weight": 0,
                "disabled": False,
                "children": [
                    {
                        "id": 101,
                        "parentId": 100,
                        "label": "停用部门",
                        "weight": 1,
                        "disabled": True,
                    }
                ],
            }
        ],
    }
    criteria = depts.queries[0]
    assert criteria.dept_name == "若依"
    assert criteria.dept_category == "company"
    assert criteria.status is Status.NORMAL
    assert criteria.belong_dept_id == 100
    assert criteria.created_from == datetime(2026, 8, 1)
    assert criteria.created_to == datetime(2026, 8, 31, 23, 59, 59)


def test_dept_tree_query_rejects_a_reversed_time_range() -> None:
    with pytest.raises(ValueError, match="开始时间不能晚于结束时间"):
        DeptTreeQuery(
            **{
                "params[beginTime]": "2026-08-02T00:00:00Z",
                "params[endTime]": "2026-08-01T00:00:00Z",
            }
        )
