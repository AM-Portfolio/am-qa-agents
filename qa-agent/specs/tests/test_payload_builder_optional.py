from specs.payloads.payload_builder import example_from_param


def test_optional_string_without_spec_value_is_placeholder():
    # The builder skips these (see build_payload): the placeholder is "example".
    assert example_from_param({"name": "persona", "in": "query", "schema": {"type": "string"}}) == "example"


def test_spec_values_still_win():
    assert example_from_param({"name": "t", "schema": {"type": "string", "enum": ["a", "b"]}}) == "a"
    assert example_from_param({"name": "t", "schema": {"type": "string", "default": "x"}}) == "x"
    assert example_from_param({"name": "page", "schema": {"type": "integer"}}) == 0
