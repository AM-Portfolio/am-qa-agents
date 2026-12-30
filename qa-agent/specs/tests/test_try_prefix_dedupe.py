from specs.catalog.catalog_loader import _strip_dup_prefix


def test_strips_repeated_prefix():
    assert _strip_dup_prefix("https://h/subscriptions", "/subscriptions/plans") == "/plans"


def test_keeps_unrelated_path():
    assert _strip_dup_prefix("https://h/market", "/v1/quotes") == "/v1/quotes"


def test_no_base_path():
    assert _strip_dup_prefix("https://h", "/health") == "/health"


def test_not_partial_segment():
    assert _strip_dup_prefix("https://h/sub", "/subscriptions/me") == "/subscriptions/me"
