"""Failure cases found in the final review: locked files, stale index, clock skew."""
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decigraph import DecisionService, Edge
from decigraph.graph import EdgeRepository
from decigraph.service import unit_of_work as uow_module
from decigraph.service.unit_of_work import UnitOfWork
from conftest import repo_snapshot


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def fail_replace_on(monkeypatch, call_number):
    real, calls = os.replace, {"n": 0}
    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == call_number:
            raise OSError("disk full")
        return real(src, dst)
    monkeypatch.setattr(uow_module.os, "replace", flaky)


def lock_against_writes(monkeypatch, locked: Path):
    """Simulate another program holding ``locked`` open: nothing can be copied onto it."""
    real = shutil.copy2
    def guarded(src, dst, **kwargs):
        if Path(dst) == locked:
            raise PermissionError("file is in use by another process")
        return real(src, dst, **kwargs)
    monkeypatch.setattr(uow_module.shutil, "copy2", guarded)


def test_rollback_does_not_touch_the_file_whose_replace_failed(tmp_path, monkeypatch):
    (tmp_path / "old.txt").write_text("old", encoding="utf-8")
    before = snapshot(tmp_path)
    uow = UnitOfWork()
    uow.write(tmp_path / "new1.txt", "1"); uow.write(tmp_path / "old.txt", "updated"); uow.write(tmp_path / "new2.txt", "2")
    fail_replace_on(monkeypatch, 2)                      # replacing old.txt fails...
    lock_against_writes(monkeypatch, tmp_path / "old.txt")   # ...because it is locked
    with pytest.raises(OSError, match="disk full"):
        uow.commit()
    assert snapshot(tmp_path) == before


def test_rollback_continues_when_one_file_cannot_be_restored(tmp_path, monkeypatch):
    (tmp_path / "old.txt").write_text("old", encoding="utf-8")
    uow = UnitOfWork()
    uow.write(tmp_path / "new1.txt", "1"); uow.write(tmp_path / "old.txt", "updated"); uow.write(tmp_path / "new2.txt", "2")
    fail_replace_on(monkeypatch, 3)
    lock_against_writes(monkeypatch, tmp_path / "old.txt")
    with pytest.raises(OSError, match="disk full") as info:
        uow.commit()
    # Everything that could be undone was undone, no temp files remain, and the
    # error names the one file that could not be put back.
    assert snapshot(tmp_path) == {"old.txt": b"updated"}
    assert info.value.unrestored == [tmp_path / "old.txt"]


def test_action_succeeds_with_a_warning_when_the_index_cannot_be_rebuilt(service, make_decision, human, monkeypatch):
    def broken_build(*args, **kwargs):
        raise PermissionError("graph.json is open in another program")
    monkeypatch.setattr(service._builder, "build", broken_build)
    result = service.propose(make_decision("Use PostgreSQL"), actor=human)
    assert [w.code for w in result.warnings] == ["index_rebuild_failed"]
    monkeypatch.undo()
    assert service.get(result.decisions[0].id) == result.decisions[0]
    assert [e.action for e in service.history(result.decisions[0].id)] == ["propose"]


def test_record_from_a_machine_with_a_fast_clock_can_still_be_changed(tmp_path, make_decision, human):
    now = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    ahead = DecisionService(tmp_path, clock=lambda: now + timedelta(minutes=5))
    d = ahead.propose(make_decision("Use PostgreSQL"), actor=human).decisions[0]
    local = DecisionService(tmp_path, clock=lambda: now)
    accepted = local.accept(d.id, actor=human).decisions[0]
    assert accepted.status == "accepted" and accepted.decided_at == now
    assert accepted.updated_at == d.updated_at          # never moves backwards


def test_edge_repository_contract_is_unchanged():
    class MinimalEdgeRepository:
        def create(self, edge: Edge) -> Edge: return edge
        def get(self, edge_id: str): return None
        def list_all(self): return []
    assert isinstance(MinimalEdgeRepository(), EdgeRepository)
