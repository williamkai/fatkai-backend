"""全家離線匯出流程：使用模擬 HTTP 回應，不連線到外部網站。"""

import json
from pathlib import Path

import httpx
import pytest

from scripts.export_family_foods import (
    FamilyExportError,
    ListSelection,
    build_document,
    build_parser,
    crawl_details,
    export_products,
    read_ids,
    select_product,
)

pytestmark = pytest.mark.unit


def _list_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "RESULT_CODE": "00",
            "LIST": [
                {
                    "ITEM": [
                        {"CMNO": "0558422"},
                        {"CMNO": "0558422"},
                        {"CMNO": "0612008"},
                    ]
                }
            ],
        },
    )


def _detail_response(cmno: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "RESULT_CODE": "00",
            "LIST": [
                {
                    "CMNO": cmno,
                    "PRODNAME": "飯糰",
                    "VEND_DESC": "屏榮食品股份有限公司",
                    "CATEGORY_ID": "1",
                    "CATEGORY_NAME": "壽司手卷飯糰",
                    "NOTE": "每份熱量179大卡;",
                    "PROD_PIC": "003004.0558422.jpg",
                    "NUTRIENTS": [{"PROTEIN": 5.8, "CAFFEINE": None}],
                    "ANAPHY": [""],
                    "ADDR": "不應匯出",
                    "TEL": "不應匯出",
                }
            ],
        },
    )


def test_export_given_duplicate_ids_will_preserve_selected_data(tmp_path: Path) -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        if request.url.path.endswith("QueryFsProductListByQKQ"):
            return _list_response()
        cmno = json.loads(request.content)["CMNO"]
        requests.append(cmno)
        return _detail_response(cmno)

    output = tmp_path / "foods.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        export_products(client, output, ListSelection(qkq_ids=[2]), 0, None)
    data = json.loads(output.read_text())
    assert requests == ["0558422", "0612008"]
    assert data["status"] == "completed"
    assert data["discovered_count"] == 2
    assert data["products"][0] == {
        "CMNO": "0558422",
        "PRODNAME": "飯糰",
        "VEND_DESC": "屏榮食品股份有限公司",
        "CATEGORY_ID": "1",
        "CATEGORY_NAME": "壽司手卷飯糰",
        "NOTE": "每份熱量179大卡;",
        "PROD_PIC": "003004.0558422.jpg",
        "NUTRIENTS": [{"PROTEIN": 5.8, "CAFFEINE": None}],
        "ANAPHY": [],
    }


def test_list_export_given_five_filters_will_save_ids_without_detail_requests(tmp_path: Path) -> None:
    filters: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("QueryFsProductListByFilter")
        filters.append(json.loads(request.content)["FS01"])
        return _list_response()

    output = tmp_path / "ids.json"
    selection = ListSelection(fs01_codes=[f"FS0100{value}" for value in range(1, 6)], list_only=True)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        export_products(client, output, selection, 0, None)
    data = json.loads(output.read_text())
    assert filters == ["FS01001", "FS01002", "FS01003", "FS01004", "FS01005"]
    assert data["status"] == "ids_collected"
    assert data["selected_cmnos"] == ["0558422", "0612008"]
    assert data["products"] == []


def test_detail_export_given_saved_ids_will_skip_list_requests(tmp_path: Path) -> None:
    ids_file = tmp_path / "ids.json"
    ids_file.write_text(
        json.dumps(
            {
                "format_version": 1,
                "source": "family",
                "selected_cmnos": ["0558422", "0558422", "0612008"],
            }
        )
    )
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("QueryFsProductByItem")
        cmno = json.loads(request.content)["CMNO"]
        requested.append(cmno)
        return _detail_response(cmno)

    output = tmp_path / "foods.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        export_products(client, output, ListSelection(ids_file=ids_file), 0, 1)
    data = json.loads(output.read_text())
    assert requested == ["0558422"]
    assert data["discovered_count"] == 2
    assert data["selected_count"] == 1
    assert data["status"] == "completed"


@pytest.mark.parametrize("picture", [None, ""])
def test_product_selection_given_unavailable_picture_will_preserve_value(picture: str | None) -> None:
    result = select_product(
        {
            "CMNO": "0558422",
            "PRODNAME": "飯糰",
            "CATEGORY_NAME": "壽司手卷飯糰",
            "NOTE": "每份熱量179大卡;",
            "PROD_PIC": picture,
            "NUTRIENTS": [],
        },
        "0558422",
    )
    assert result["PROD_PIC"] == picture


def test_product_selection_given_invalid_picture_will_raise_typed_error() -> None:
    with pytest.raises(FamilyExportError, match="PROD_PIC"):
        select_product(
            {
                "CMNO": "0558422",
                "PRODNAME": "飯糰",
                "CATEGORY_NAME": "壽司手卷飯糰",
                "NOTE": "每份熱量179大卡;",
                "PROD_PIC": 123,
                "NUTRIENTS": [],
            },
            "0558422",
        )


def test_read_ids_given_numeric_cmno_will_reject_lost_leading_zero(tmp_path: Path) -> None:
    ids_file = tmp_path / "ids.json"
    ids_file.write_text(json.dumps({"format_version": 1, "source": "family", "selected_cmnos": [558422]}))
    with pytest.raises(FamilyExportError, match="CMNO"):
        read_ids(ids_file)


def test_parser_given_filter_outside_one_to_five_will_reject() -> None:
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(["--output", "foods.json", "--filter", "6"])
    assert error.value.code == 2


def test_export_given_one_product_denied_will_record_failure_and_continue(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("QueryFsProductListByQKQ"):
            return _list_response()
        cmno = json.loads(request.content)["CMNO"]
        return _detail_response(cmno) if cmno == "0558422" else httpx.Response(403)

    output = tmp_path / "foods.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        export_products(client, output, ListSelection(qkq_ids=[2]), 0, None)
    data = json.loads(output.read_text())
    assert data["status"] == "completed"
    assert data["completed_cmnos"] == ["0558422"]
    assert [item["cmno"] for item in data["failed_cmnos"]] == ["0612008"]
    assert "403" in data["failed_cmnos"][0]["reason"]
    assert len(data["products"]) == 1


def test_export_given_product_not_found_will_skip_without_failing(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("QueryFsProductListByQKQ"):
            return _list_response()
        cmno = json.loads(request.content)["CMNO"]
        if cmno == "0558422":
            return _detail_response(cmno)
        return httpx.Response(200, json={"RESULT_CODE": "99", "RESULT_DESC": "查無資料"})

    output = tmp_path / "foods.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        export_products(client, output, ListSelection(qkq_ids=[2]), 0, None)
    data = json.loads(output.read_text())
    assert data["status"] == "completed"
    assert data["completed_cmnos"] == ["0558422"]
    assert data["skipped_cmnos"] == ["0612008"]
    assert data["failed_cmnos"] == []


def test_crawl_details_given_consecutive_failures_will_stop_and_keep_progress(tmp_path: Path) -> None:
    cmnos = [f"000000{index}" for index in range(8)]
    output = tmp_path / "foods.json"
    document = build_document(ListSelection(qkq_ids=[2]), cmnos, cmnos)
    with (
        httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(403))) as client,
        pytest.raises(FamilyExportError, match="連續 5 筆失敗"),
    ):
        crawl_details(client, output, document, cmnos, 0)
    data = json.loads(output.read_text())
    assert len(data["failed_cmnos"]) == 5
    assert data["status"] == "in_progress"


@pytest.mark.parametrize("value", [None, [], [""], ["  "]])
def test_select_product_given_empty_allergens_will_store_empty_list(value: object) -> None:
    item = {
        "CMNO": "0558422",
        "PRODNAME": "飯糰",
        "CATEGORY_NAME": "壽司手卷飯糰",
        "NOTE": "每份熱量179大卡;",
        "PROD_PIC": None,
        "NUTRIENTS": [{}],
        "ANAPHY": value,
    }
    assert select_product(item, "0558422")["ANAPHY"] == []


def test_select_product_given_non_string_allergen_will_reject() -> None:
    item = {
        "CMNO": "0558422",
        "PRODNAME": "飯糰",
        "CATEGORY_NAME": "壽司手卷飯糰",
        "NOTE": "每份熱量179大卡;",
        "PROD_PIC": None,
        "NUTRIENTS": [{}],
        "ANAPHY": [1],
    }
    with pytest.raises(FamilyExportError, match="ANAPHY"):
        select_product(item, "0558422")


def test_export_given_existing_file_will_reject_overwrite(tmp_path: Path) -> None:
    output = tmp_path / "foods.json"
    output.write_text("保留原檔", encoding="utf-8")
    with httpx.Client() as client, pytest.raises(FamilyExportError, match="已存在"):
        export_products(client, output, ListSelection(qkq_ids=[2]), 0, None)
    assert output.read_text(encoding="utf-8") == "保留原檔"


def test_export_given_overlapping_filters_will_query_each_once_and_deduplicate(tmp_path: Path) -> None:
    filters: list[str] = []
    products: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert request.method == "POST"
        if request.url.path.endswith("QueryFsProductListByFilter"):
            assert payload["KEYWORD"] == ""
            assert payload["MEMBER"] == "N"
            assert "QKQ_ID" not in payload
            filters.append(payload["FS01"])
            return _list_response()
        assert request.url.path.endswith("QueryFsProductByItem")
        products.append(payload["CMNO"])
        return _detail_response(payload["CMNO"])

    output = tmp_path / "foods.json"
    selection = ListSelection(fs01_codes=["FS01001", "test-filter", "FS01001"])
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        export_products(client, output, selection, 0, None)
    data = json.loads(output.read_text())
    assert filters == ["FS01001", "test-filter"]
    assert products == ["0558422", "0612008"]
    assert data["qkq_ids"] == []
    assert data["fs01_codes"] == selection.fs01_codes
    assert data["status"] == "completed"
