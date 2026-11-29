"""On-demand parties: Actions → Refresh → Run workflow with inputs dospeli + deti_vek (refresh.yml) -> env ->
run.apply_extra_parties() -> site/data/extra_parties.json, valid for 7 days."""
import json

import pytest

import run
from config import CONFIG, SettingsError, criteria_for_display, dispatch_party, load_extra_parties


def test_dispatch_party_parsing():
    p = dispatch_party("2", "12, 8 10", CONFIG, "2026-11-29")
    assert p["id"] == "a2-c8-10-12" and p["adults"] == 2 and p["children_ages"] == [8, 10, 12]
    assert p["nazov"] == "2+3 (8,10,12) – na požiadanie"
    assert p["added"] == "2026-11-29" and p["expires"] == "2026-12-06" and p["on_demand"]
    assert len(p["children_birthdates"]) == 3
    assert dispatch_party("3.0", "", CONFIG, "2026-11-29")["id"] == "a3"  # number input may come as '3.0'
    assert dispatch_party("1", "10;12", CONFIG, "2026-11-29")["nazov"] == "1+2 (10,12) – na požiadanie"


@pytest.mark.parametrize("adults,ages", [(None, None), ("", ""), ("0", ""), (0, None)])
def test_dispatch_without_inputs_is_nothing(adults, ages):
    assert dispatch_party(adults, ages, CONFIG, "2026-11-29") is None


@pytest.mark.parametrize("adults,ages,msg", [
    ("7", "", "adults"), ("x", "", "celé číslo"), ("2", "10,18", "deti_vek"), ("2", "a,b", "celé číslo"),
    ("", "10,12", "chýba dospeli"), ("4", "1,2,3,4,5", "8 osôb"), ("1", "1,2,3,4,5,6,7", "najviac 6"),
])
def test_dispatch_validation(adults, ages, msg):
    with pytest.raises(SettingsError, match=msg):
        dispatch_party(adults, ages, CONFIG, "2026-11-29")


def test_lifetime_and_file(tmp_path):
    path = tmp_path / "extra_parties.json"
    cfg = run.apply_extra_parties(CONFIG, "2026-11-29", {"DOVOLENKA_DOSPELI": "2", "DOVOLENKA_DETI_VEK": "8,10,12"},
                                  path)
    assert [p["id"] for p in cfg["parties"]][-1] == "a2-c8-10-12"
    assert cfg["parties"][0]["id"] == CONFIG["parties"][0]["id"]  # primary stays first
    assert CONFIG["parties"][-1]["id"] != "a2-c8-10-12"  # CONFIG itself untouched
    saved = json.loads(path.read_text())
    assert saved == [{"id": "a2-c8-10-12", "adults": 2, "children_ages": [8, 10, 12],
                      "nazov": "2+3 (8,10,12) – na požiadanie", "added": "2026-11-29", "expires": "2026-12-06"}]
    # a later scheduled run (no inputs) keeps it until it expires …
    for day in ("2026-11-30", "2026-12-06"):
        cfg = run.apply_extra_parties(CONFIG, day, {}, path)
        assert cfg["parties"][-1]["id"] == "a2-c8-10-12"
    # … and then drops it from the page and the file
    cfg = run.apply_extra_parties(CONFIG, "2026-12-07", {}, path)
    assert [p["id"] for p in cfg["parties"]] == [p["id"] for p in CONFIG["parties"]]
    assert json.loads(path.read_text()) == []


def test_at_most_two_newest_and_no_duplicates_of_skupiny(tmp_path):
    path = tmp_path / "x.json"
    for day, a in (("2026-11-20", "3"), ("2026-11-21", "4"), ("2026-11-22", "5")):
        run.apply_extra_parties(CONFIG, day, {"DOVOLENKA_DOSPELI": a}, path)
    cfg = run.apply_extra_parties(CONFIG, "2026-11-22", {}, path)
    assert [p["id"] for p in cfg["parties"][len(CONFIG["parties"]):]] == ["a5", "a4"]
    # asking again for a party of nastavenia.yml adds nothing
    primary = CONFIG["parties"][0]
    ages = ",".join(str(a) for a in primary["children_ages"])
    cfg = run.apply_extra_parties(CONFIG, "2026-11-22", {"DOVOLENKA_DOSPELI": str(primary["adults"]),
                                                         "DOVOLENKA_DETI_VEK": ages}, path)
    assert sum(p["id"] == primary["id"] for p in cfg["parties"]) == 1


def test_broken_file_entries_are_ignored():
    raw = [{"id": "x", "adults": 9, "children_ages": [], "added": "2026-11-29", "expires": "2026-12-06"},
           {"adults": 2, "children_ages": ["a"], "added": "2026-11-29", "expires": "2026-12-06"},
           {"adults": 2, "children_ages": [5], "added": "nope", "expires": "2026-12-06"},
           "junk", {"adults": 2, "children_ages": [5], "added": "2026-11-29", "expires": "2026-12-06"}]
    got = load_extra_parties(raw, CONFIG, "2026-11-30")
    assert [p["id"] for p in got] == ["a2-c5"]
    assert load_extra_parties({"not": "a list"}, CONFIG, "2026-11-30") == []


def test_on_demand_party_shown_on_the_page(tmp_path):
    cfg = run.apply_extra_parties(CONFIG, "2026-11-29", {"DOVOLENKA_DOSPELI": "2", "DOVOLENKA_DETI_VEK": "8,10,12"},
                                  tmp_path / "e.json")
    shown = criteria_for_display(cfg)["parties"][-1]
    assert shown["on_demand"] and shown["expires"] == "2026-12-06" and shown["party_size"] == 5
    assert "on_demand" not in criteria_for_display(cfg)["parties"][0]
