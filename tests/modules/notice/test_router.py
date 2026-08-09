"""通知公告接口：入参怎么解析、响应长什么样。用例本身在 test_service.py 里。"""

from collections.abc import Iterator, Sequence
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.main import app
from app.modules.auth.dependencies import get_super_admin
from app.modules.notice.api.deps import get_notice_service
from app.modules.notice.constants import NoticeStatus, NoticeType
from app.modules.notice.exceptions import NoticeNotFound
from app.modules.notice.listing import NoticeCriteria
from app.modules.notice.service import NoticeDraft, NoticeView


def a_view(notice_id: int = 1, **overrides: object) -> NoticeView:
    fields: dict[str, object] = {
        "id": notice_id,
        "notice_title": "维护通知",
        "notice_type": NoticeType.NOTIFICATION,
        "notice_content": "维护内容",
        "status": NoticeStatus.NORMAL,
        "remark": "备注",
        "create_by": 1,
        "created_at": datetime(2026, 8, 5, 10, 30, 0),
        "create_by_name": "admin",
    }
    fields.update(overrides)
    return NoticeView(**fields)  # type: ignore[arg-type]


class FakeNoticeService:
    def __init__(self) -> None:
        self.criteria: list[NoticeCriteria] = []
        self.pages: list[PageWindow] = []
        self.created: list[NoticeDraft] = []
        self.updated: list[tuple[int, NoticeDraft]] = []
        self.deleted: list[Sequence[int]] = []

    async def list_notices(
        self, criteria: NoticeCriteria, page: PageWindow
    ) -> PageResult[NoticeView]:
        self.criteria.append(criteria)
        self.pages.append(page)
        return PageResult(records=[a_view()], total=1)

    async def get(self, notice_id: int) -> NoticeView:
        if notice_id != 1:
            raise NoticeNotFound(notice_id)
        return a_view(notice_id)

    async def create(self, draft: NoticeDraft) -> NoticeView:
        self.created.append(draft)
        return a_view()

    async def update(self, notice_id: int, draft: NoticeDraft) -> NoticeView:
        self.updated.append((notice_id, draft))
        return a_view(notice_id)

    async def delete(self, notice_ids: Sequence[int]) -> None:
        self.deleted.append(notice_ids)


@pytest.fixture
def notices() -> Iterator[FakeNoticeService]:
    service = FakeNoticeService()
    app.dependency_overrides[get_notice_service] = lambda: service
    app.dependency_overrides[get_super_admin] = lambda: object()

    yield service

    app.dependency_overrides.pop(get_notice_service, None)
    app.dependency_overrides.pop(get_super_admin, None)


def test_the_list_returns_ruoyi_field_names(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/notice/list",
        params={"noticeTitle": "维护", "noticeType": "1", "createByName": "admin"},
    )

    assert response.status_code == 200
    assert notices.criteria == [
        NoticeCriteria(
            notice_title="维护",
            notice_type=NoticeType.NOTIFICATION,
            status=None,
            create_by_name="admin",
        )
    ]
    assert response.json()["data"] == {
        "records": [
            {
                "noticeId": 1,
                "noticeTitle": "维护通知",
                "noticeType": "1",
                "noticeContent": "维护内容",
                "status": "0",
                "remark": "备注",
                "createBy": 1,
                "createByName": "admin",
                "createTime": "2026-08-05 10:30:00",
            }
        ],
        "total": 1,
        "current": 1,
        "size": 10,
    }


def test_the_list_takes_the_ruoyi_paging_and_sorting_parameters(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/notice/list",
        params={"pageNum": 2, "pageSize": 5, "orderByColumn": "createTime", "isAsc": "desc"},
    )

    assert response.status_code == 200
    assert notices.pages == [PageWindow(current=2, size=5)]
    assert notices.criteria[0].sort == (SortItem(field="createTime", direction=SortDirection.DESC),)
    assert response.json()["data"]["current"] == 2


def test_a_column_the_query_cannot_sort_on_is_refused(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.get(
        f"{v1_prefix}/system/notice/list",
        params={"orderByColumn": "noticeContent", "isAsc": "asc"},
    )

    assert response.status_code == 422
    assert notices.criteria == []


def test_a_notice_type_outside_the_dictionary_is_refused(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/notice",
        json={"noticeTitle": "维护通知", "noticeType": "9"},
    )

    assert response.status_code == 422
    assert notices.created == []


def test_a_notice_without_a_type_is_refused(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    """那一列 not null，漏传要等到 INSERT 才炸成一个 500。"""
    response = client.post(f"{v1_prefix}/system/notice", json={"noticeTitle": "维护通知"})

    assert response.status_code == 422
    assert notices.created == []


def test_a_created_notice_answers_201_with_the_stored_row(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.post(
        f"{v1_prefix}/system/notice",
        json={
            "noticeTitle": "维护通知",
            "noticeType": "1",
            "noticeContent": "维护内容",
            "status": "0",
            "remark": "备注",
        },
    )

    assert response.status_code == 201
    assert notices.created == [
        NoticeDraft(
            notice_title="维护通知",
            notice_type=NoticeType.NOTIFICATION,
            notice_content="维护内容",
            status=NoticeStatus.NORMAL,
            remark="备注",
        )
    ]
    assert response.json()["data"]["noticeId"] == 1


def test_an_updated_notice_carries_its_id_from_the_body(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.put(
        f"{v1_prefix}/system/notice",
        json={"noticeId": 7, "noticeTitle": "维护通知", "noticeType": "2"},
    )

    assert response.status_code == 200
    assert notices.updated[0][0] == 7
    assert notices.updated[0][1].notice_type is NoticeType.ANNOUNCEMENT


def test_the_ids_to_delete_come_comma_separated(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.delete(f"{v1_prefix}/system/notice/1,2,3")

    assert response.status_code == 200
    assert notices.deleted == [[1, 2, 3]]


def test_an_id_that_is_not_a_number_never_reaches_the_use_case(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.delete(f"{v1_prefix}/system/notice/1,abc")

    assert response.status_code == 422
    assert notices.deleted == []


def test_an_unknown_notice_answers_404_with_a_fixed_sentence(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.get(f"{v1_prefix}/system/notice/404")

    assert response.status_code == 404
    assert response.json()["msg"] == "公告不存在"


def test_the_detail_path_does_not_swallow_the_list_path(
    client: TestClient, v1_prefix: str, notices: FakeNoticeService
) -> None:
    response = client.get(f"{v1_prefix}/system/notice/list")

    assert response.status_code == 200
    assert notices.criteria == [NoticeCriteria()]
