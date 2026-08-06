from pathlib import Path

from fastapi import FastAPI
from starlette.testclient import TestClient

from app.core.excel.response import XLSX_MEDIA_TYPE, content_disposition, xlsx_response


def test_ascii_filenames_get_both_forms() -> None:
    header = content_disposition("users.xlsx")

    assert header == "attachment; filename=\"users.xlsx\"; filename*=UTF-8''users.xlsx"


def test_chinese_filenames_fall_back_to_ascii_in_the_plain_form() -> None:
    header = content_disposition("用户数据.xlsx")

    assert 'filename="____.xlsx"' in header
    assert "filename*=UTF-8''%E7%94%A8%E6%88%B7%E6%95%B0%E6%8D%AE.xlsx" in header


def test_quotes_in_the_filename_cannot_break_out_of_the_header() -> None:
    header = content_disposition('a"b\\c.xlsx')

    assert 'filename="a_b_c.xlsx"' in header


def test_the_file_is_sent_and_then_removed(tmp_path: Path) -> None:
    path = tmp_path / "export.xlsx"
    path.write_bytes(b"binary content")
    app = FastAPI()
    app.get("/download")(lambda: xlsx_response(path, "用户数据.xlsx"))

    with TestClient(app) as client:
        response = client.get("/download")

    assert response.content == b"binary content"
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert not path.exists()
