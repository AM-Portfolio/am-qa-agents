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
