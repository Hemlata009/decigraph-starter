import pytest
from decigraph import paths


@pytest.mark.parametrize("pattern, path, expected", [
    ("src/payments", "src/payments/api.py", True),
    ("src/payments/", "src/payments", True),
    ("src/pay", "src/payments/api.py", False),          # a folder name is not a text prefix
    ("src/payments/api.py", "src/payments/api.py", True),
    ("./src", "src/a.py", True),
    (".", "anything/at/all.py", True),
    ("src/*.py", "src/a.py", True),
    ("src/*.py", "src/deep/a.py", False),               # * stays inside one folder
    ("src/**/*.py", "src/deep/er/a.py", True),
    ("src/**/*.py", "src/a.py", True),
    ("**/migrations", "apps/orders/migrations/0001.sql", True),
    ("docs/*.md", "docs/a.txt", False),
    ("src/[ab].py", "src/a.py", True),
    ("src/[!ab].py", "src/a.py", False),
    ("src\\win", "src/win/a.py", True),
])
def test_covers(pattern, path, expected):
    assert paths.covers(pattern, path) is expected


def test_best_match_prefers_the_most_specific_pattern():
    assert paths.best_match(["src", "src/payments", "**/*.py"], "src/payments/api.py") == "src/payments"
    assert paths.best_match(["docs"], "src/a.py") is None
    assert paths.specificity(".") < paths.specificity("src") < paths.specificity("src/payments/api.py")
