"""Automated tests for TailorTrack helper functions (run: pytest -v)."""
import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tailortrack_v2 as tt  # noqa: E402


@pytest.fixture(autouse=True)
def temp_shop(tmp_path, monkeypatch):
    """Run every test in an empty folder so real shop data is never touched."""
    monkeypatch.chdir(tmp_path)
    tt.save_data(tt.CUSTOMERS_FILE, ["C001|Ahmed Ali|0321-4567890|42|36|44"])
    tt.save_data(tt.ORDERS_FILE, ["O001|C001|Kurta|20/06/2025|In Progress|1500"])
    return tmp_path


# ---- file helpers ----
def test_save_and_load_round_trip():
    tt.save_data("x.txt", ["a|1", "", "b|2"])
    assert tt.load_data("x.txt") == ["a|1", "b|2"]


def test_load_missing_file_returns_empty_list():
    assert tt.load_data("missing.txt") == []


def test_next_id_uses_highest_number_after_deletions():
    tt.save_data("ids.txt", ["C001|a", "C007|b", "C003|c"])
    assert tt.next_id("ids.txt", "C") == "C008"


def test_next_id_starts_at_001():
    assert tt.next_id("empty.txt", "D") == "D001"


# ---- validation and parsing ----
def test_clean_removes_field_separator():
    assert tt.clean("  Red | Blue ") == "Red / Blue"


def test_parse_date_valid():
    assert tt.parse_date("25/12/2026") == datetime(2026, 12, 25)


@pytest.mark.parametrize("bad", ["2026-12-25", "31/02/2026", "tomorrow", ""])
def test_parse_date_invalid_returns_none(bad):
    assert tt.parse_date(bad) is None


def test_legacy_status_is_normalised():
    assert tt.norm_status("In Progress") == "Stitching"
    assert tt.norm_status("Ready") == "Ready"


# ---- delivery pipeline ----
def test_order_status_reads_legacy_records():
    assert tt.order_status("O001") == "Stitching"


def test_set_order_status_updates_order_and_logs_history():
    assert tt.set_order_status("O001", "Out for Delivery", "Rider: Ali") is True
    assert tt.order_status("O001") == "Out for Delivery"
    log = tt.load_data(tt.DELIVERIES_FILE)
    assert len(log) == 1 and log[0].startswith("D001|O001|Out for Delivery|")
    assert log[0].endswith("Rider: Ali")


def test_set_order_status_unknown_order_returns_false():
    assert tt.set_order_status("O999", "Ready") is False
    assert tt.load_data(tt.DELIVERIES_FILE) == []


def test_customer_names_lookup():
    assert tt.customer_names() == {"C001": "Ahmed Ali"}


# ---- AI chatbot helpers ----
def test_snapshot_contains_shop_data():
    snap = tt.shop_snapshot()
    assert "Ahmed Ali" in snap and "O001" in snap and "Stitching" in snap


def test_system_prompt_without_data_excludes_records():
    assert "Ahmed Ali" not in tt.build_system_prompt(False)
    assert "Ahmed Ali" in tt.build_system_prompt(True)


@pytest.mark.parametrize("provider,reply", [
    ("Claude (Anthropic)", {"content": [{"type": "text", "text": "Hi"}]}),
    ("OpenAI", {"choices": [{"message": {"content": "Hi"}}]}),
    ("Gemini (Google)", {"candidates": [{"content": {"parts": [{"text": "Hi"}]}}]}),
])
def test_call_llm_parses_each_provider(monkeypatch, provider, reply):
    monkeypatch.setattr(tt, "_post_json", lambda *a, **k: reply)
    assert tt.call_llm(provider, "m", "key", "sys", [{"role": "user", "content": "hello"}]) == "Hi"


def test_call_llm_error_is_reported(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("Network error: offline")
    monkeypatch.setattr(tt, "_post_json", boom)
    with pytest.raises(RuntimeError, match="offline"):
        tt.call_llm("OpenAI", "m", "key", "sys", [])
