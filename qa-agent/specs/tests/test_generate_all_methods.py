from specs.payloads.payload_pipeline import filter_apis_by_method

APIS = [
    {"id": "a", "method": "GET"},
    {"id": "b", "method": "post"},
    {"id": "c", "method": "DELETE"},
    {"id": "d"},
]


def test_default_keeps_everything():
    assert filter_apis_by_method(APIS, None) == APIS
    assert filter_apis_by_method(APIS, []) == APIS


def test_get_only_skips_mutating_methods():
    out = filter_apis_by_method(APIS, ["get"])
    assert [a["id"] for a in out] == ["a", "d"]  # missing method defaults to GET


def test_multiple_methods():
    assert [a["id"] for a in filter_apis_by_method(APIS, ["POST", "DELETE"])] == ["b", "c"]


def test_harvest_reads_bare_list_and_camel_case_ids():
    from specs.payloads.payload_pipeline import _harvest_ids_from_body

    ctx = _harvest_ids_from_body([{"portfolioId": "abc-1", "portfolioName": "x"}])
    assert ctx["portfolioId"] == "abc-1"
    assert _harvest_ids_from_body([{"id": "p9", "name": "n"}])["id"] == "p9"
    assert _harvest_ids_from_body([]) == {}


def test_run_context_fills_query_and_path_params():
    from specs.payloads.payload_pipeline import _apply_run_context

    req = {
        "path": "/v1/portfolios/{portfolioId}",
        "path_params": {"portfolioId": "example"},
        "query": {"portfolioId": "example", "page": 0, "persona": "example"},
    }
    out = _apply_run_context(req, {"portfolioId": "abc-1"})
    assert out["path_params"]["portfolioId"] == "abc-1"
    assert out["query"]["portfolioId"] == "abc-1"
    assert out["query"]["persona"] == "example"  # no id known -> untouched
    assert out["query"]["page"] == 0
