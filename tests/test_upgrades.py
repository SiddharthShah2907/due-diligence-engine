"""Tests for the ten-upgrade programme (docs/upgrade-plan.md)."""

import numpy as np
import pandas as pd
import pytest

from atlas.services.history import clean_ticker_param, push_recent


# ------------------------------------------------------------------ 1. recents / links
def test_push_recent_newest_first_deduplicated_and_capped():
    r = []
    for t in ["NKE", "KO", "AAPL", "KO", "MSFT", "DECK", "JPM", "V"]:
        r = push_recent(r, t, limit=6)
    assert r == ["V", "JPM", "DECK", "MSFT", "KO", "AAPL"]


def test_push_recent_does_not_mutate_input():
    src = ["KO"]
    push_recent(src, "NKE")
    assert src == ["KO"]


@pytest.mark.parametrize("raw,expected", [("ko", "KO"), (" brk-b ", "BRK-B"), ("<script>", None), ("", None),
                                          ("ABCDEFGHIJKL", None), (["nke"], "NKE")])
def test_clean_ticker_param(raw, expected):
    assert clean_ticker_param(raw) == expected
