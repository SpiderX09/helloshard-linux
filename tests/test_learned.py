"""The per-site memory behind the Automatic method."""
from __future__ import annotations

import json

from helloshard import learned, shaping


def test_only_sites_that_need_another_method_are_kept(tmp_path):
    memory = learned.Learned(tmp_path / "m.json")
    assert memory.worked("a.org", shaping.SPLIT_NAME, 2) is False
    assert len(memory) == 0 and not (tmp_path / "m.json").exists()
    assert memory.worked("A.org", shaping.RECORDS, 2) is True
    assert memory.get("a.org") == (shaping.RECORDS, 0)
    assert memory.worked("a.org", shaping.RECORDS, 5) is False
    # Back to the first method: the record goes.
    assert memory.worked("a.org", shaping.SPLIT_NAME, 2) is True
    assert len(memory) == 0


def test_the_remembered_method_is_tried_first(tmp_path):
    memory = learned.Learned(tmp_path / "m.json")
    assert memory.order("a.org", 2) == [(m, 2) for m in learned.ORDER]
    memory.worked("a.org", shaping.PIECES, 1)
    order = memory.order("a.org", 2)
    assert order[0] == (shaping.PIECES, 1)
    assert (shaping.PIECES, 2) in order and len(order) == len(learned.ORDER) + 1
    memory.worked("b.org", shaping.RECORDS, 1)
    order = memory.order("b.org", 3)
    assert order[0] == (shaping.RECORDS, 3) and len(order) == len(learned.ORDER)


def test_kept_between_runs_and_forgotten_on_request(tmp_path):
    path = tmp_path / "m.json"
    memory = learned.Learned(path)
    changes = []
    memory.listen(lambda: changes.append(1))
    memory.worked("a.org", shaping.RECORDS_PIECES, 4)
    assert learned.Learned(path).get("a.org") == (shaping.RECORDS_PIECES, 4)
    memory.forget_all()
    assert len(memory) == 0 and not path.exists() and changes == [1, 1]
    assert learned.Learned(path).get("a.org") is None


def test_a_damaged_file_is_ignored(tmp_path):
    path = tmp_path / "m.json"
    for text in ("nonsense", "[]", '{"version": 1, "sites": []}',
                 '{"version": 9, "sites": {"a.org": [2, 0]}}'):
        path.write_text(text)
        assert len(learned.Learned(path)) == 0
    path.write_text(json.dumps({"version": 1, "sites": {
        "good.org": [2, 0], "bad.org": [7, 0], "worse.org": "x", "big.org": [0, 9999]}}))
    assert len(learned.Learned(path)) == 1


def test_the_oldest_sites_make_room(tmp_path, monkeypatch):
    monkeypatch.setattr(learned, "MAX_SITES", 3)
    memory = learned.Learned(tmp_path / "m.json")
    for name in "abcd":
        memory.worked(f"{name}.org", shaping.RECORDS, 2)
    assert memory.get("a.org") is None and memory.get("d.org") is not None
