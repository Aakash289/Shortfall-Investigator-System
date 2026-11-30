"""Sources traced: the pack finds every record in its table, and a rerun gives the same pack."""

import hashlib
import os
from datetime import date

import pytest

os.environ["SHORTFALL_OFFLINE"] = "1"

from evaluation.run import offline_clients  # noqa: E402
from investigator import sources  # noqa: E402
from investigator.graph import investigate  # noqa: E402

AS_OF = date(2026, 3, 15)        # W-112, the morning after the 03/14 loss


def run_pack():
    out = investigate("W-112", AS_OF, "practice", save=False, **offline_clients())
    return sources.build_pack(*sources.stages_from(out))


@pytest.fixture(scope="module")
def pack():
    return run_pack()


def test_ids_map_to_their_tables():
    assert sources.table_for("N-1044")[:2] == ("shift_notes", "note_id")
    assert sources.table_for("P-110-20260302")[:2] == ("daily_production", "record_id")
    assert sources.table_for("F-CTB08-20260302")[:2] == ("facility_daily", "record_id")
    assert sources.table_for("WT-0945")[:2] == ("well_tests", "test_id")
    assert sources.table_for("EV-033")[:2] == ("events", "event_id")
    assert sources.table_for("PC-010")[:2] == ("past_cases", "case_id")
    assert sources.table_for("4000131")[:2] == ("work_orders", "wo_id")
    assert sources.table_for("W-112") is None


def test_well_forecast_and_reads(pack):
    assert pack["well"]["row"]["well_id"] == "W-112" and pack["well"]["row"]["facility_id"] == "CTB-04"
    assert pack["forecast"]["row"]["date"] == "03/14/2026" and pack["forecast"]["actual_id"] == "P-112-20260314"
    read = {r["table"]: r for r in pack["read"]}
    assert read["daily_production"]["rows"] > 0 and read["shift_notes"]["rows"] > 0
    assert read["wells"]["rows"] == 300


def test_cited_records_are_found_in_full(pack):
    ids = [c["record_id"] for c in pack["cited"]]
    assert "N-2231" in ids and "EV-031" in ids
    assert ids == sorted(ids, key=sources._sort_key)                 # fixed order
    for c in pack["cited"]:
        assert c["found"], c["record_id"]
        assert c["query"].startswith(f"SELECT * FROM {c['table']}")
    note = next(c for c in pack["cited"] if c["record_id"] == "N-2231")
    assert "wont restart" in note["row"]["text"] and note["used_as"]


def test_a_rerun_gives_the_same_pack_and_files(pack, tmp_path):
    again = run_pack()
    assert again["pack_hash"] == pack["pack_hash"] == sources.pack_hash(pack)
    a = sources.write_pack(pack, tmp_path / "a")
    b = sources.write_pack(again, tmp_path / "b")
    for x, y in zip(a, b):
        assert hashlib.sha256(x.read_bytes()).digest() == hashlib.sha256(y.read_bytes()).digest()
    assert a[0].read_bytes().startswith(b"%PDF") and a[0].name == "W-112_20260315_sources.pdf"
    assert "N-2231" in a[1].read_text(encoding="utf-8")
