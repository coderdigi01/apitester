from app.models.request import KeyValue
from app.services.url_utils import params_from_url, parse_query, split_url, url_with_params


def test_split_url():
    assert split_url("https://a/b?x=1&y#frag") == ("https://a/b", "x=1&y", "frag")
    assert split_url("{{base}}/users") == ("{{base}}/users", None, None)


def test_parse_query_keeps_raw_values():
    assert parse_query("a=1&b=&c&d={{v}}&e=x%20y") == [("a", "1"), ("b", ""), ("c", ""), ("d", "{{v}}"),
                                                       ("e", "x%20y")]


def test_url_with_params_skips_disabled_and_keeps_fragment():
    params = [KeyValue("a", "1"), KeyValue("off", "x", enabled=False), KeyValue("flag", "")]
    assert url_with_params("http://h/p?old=1#top", params) == "http://h/p?a=1&flag#top"
    assert url_with_params("http://h/p?old=1", []) == "http://h/p"


def test_params_from_url_preserves_disabled_rows_and_descriptions():
    existing = [KeyValue("a", "1", description="first"), KeyValue("off", "x", enabled=False),
                KeyValue("b", "2")]
    result = params_from_url("http://h?a=9&c=3", existing)
    assert [(p.key, p.value, p.enabled, p.description) for p in result] == [
        ("a", "9", True, "first"), ("off", "x", False, ""), ("c", "3", True, "")]
    assert params_from_url("http://h?a=1&b=2&z=3", [])[-1].key == "z"
