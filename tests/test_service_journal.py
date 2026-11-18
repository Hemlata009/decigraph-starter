from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError
from decigraph.service.actors import Actor
from decigraph.service.errors import RepositoryUnreadable
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, serialize_event

T0 = datetime(2026, 11, 18, 9, 30, 0, 123456, tzinfo=timezone.utc)

def event(ts=T0, action="propose"):
    return JournalEvent(timestamp=ts, actor=Actor.agent("claude-code"), action=action,
                        decision_ids=["dec_" + "a" * 32],
                        changes=[RecordChange(record_id="dec_" + "a" * 32, kind="decision", change="created", after_revision=1, after_status="proposed")])

def test_file_name_sorts_by_time_and_uses_event_id(tmp_path):
    repo, e = JournalRepository(tmp_path), event()
    assert repo.path_for(e).name == f"20261118T093000123456Z_{e.event_id[4:]}.json"
    assert repo.path_for(e).parent == tmp_path / "journal"

def test_file_name_uses_utc(tmp_path):
    ist = timezone(timedelta(hours=5, minutes=30))
    e = event(ts=T0.astimezone(ist))
    assert JournalRepository(tmp_path).path_for(e).name.startswith("20261118T093000123456Z_")

def test_round_trip_and_order(tmp_path):
    repo = JournalRepository(tmp_path)
    later, earlier = event(T0 + timedelta(seconds=1), "accept"), event(T0)
    for e in (later, earlier):
        repo.path_for(e).write_text(serialize_event(e), encoding="utf-8")
    (repo.storage_dir / ".uow.leftover.tmp").write_text("junk", encoding="utf-8")
    assert repo.list_all() == [earlier, later]

def test_naive_timestamp_rejected():
    with pytest.raises(ValidationError):
        event(ts=datetime(2026, 1, 1))

def test_unparseable_files_are_all_reported(tmp_path):
    repo = JournalRepository(tmp_path)
    bad1, bad2 = repo.storage_dir / "20260101T000000000000Z_x.json", repo.storage_dir / "20260102T000000000000Z_y.json"
    bad1.write_text("<<<<<<< HEAD", encoding="utf-8"); bad2.write_text("{}", encoding="utf-8")
    with pytest.raises(RepositoryUnreadable) as info:
        repo.list_all()
    assert set(info.value.paths) == {bad1, bad2}
