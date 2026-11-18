import os
import pytest
from decigraph.service import unit_of_work as uow_module
from decigraph.service.unit_of_work import UnitOfWork

def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

def test_nothing_written_before_commit(tmp_path):
    uow = UnitOfWork(); uow.write(tmp_path / "a.txt", "A")
    assert snapshot(tmp_path) == {}

def test_commit_creates_overwrites_and_deletes(tmp_path):
    (tmp_path / "old.txt").write_text("old", encoding="utf-8")
    (tmp_path / "gone.txt").write_text("bye", encoding="utf-8")
    uow = UnitOfWork()
    uow.write(tmp_path / "sub" / "new.txt", "new\n"); uow.write(tmp_path / "old.txt", "updated\n"); uow.delete(tmp_path / "gone.txt")
    uow.commit()
    assert snapshot(tmp_path) == {"old.txt": b"updated\n", "sub/new.txt": b"new\n"}

@pytest.mark.parametrize("fail_on_call", [1, 2, 3])
def test_failure_mid_commit_restores_everything(tmp_path, monkeypatch, fail_on_call):
    (tmp_path / "old.txt").write_text("old", encoding="utf-8")
    (tmp_path / "gone.txt").write_text("bye", encoding="utf-8")
    before = snapshot(tmp_path)
    real, calls = os.replace, {"n": 0}
    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == fail_on_call:
            raise OSError("disk full")
        return real(src, dst)
    uow = UnitOfWork()
    uow.write(tmp_path / "new1.txt", "1"); uow.write(tmp_path / "old.txt", "updated"); uow.write(tmp_path / "new2.txt", "2"); uow.delete(tmp_path / "gone.txt")
    monkeypatch.setattr(uow_module.os, "replace", flaky)
    with pytest.raises(OSError, match="disk full"):
        uow.commit()
    monkeypatch.setattr(uow_module.os, "replace", real)
    assert snapshot(tmp_path) == before

def test_deleting_a_missing_file_fails_and_rolls_back(tmp_path):
    uow = UnitOfWork(); uow.write(tmp_path / "a.txt", "A"); uow.delete(tmp_path / "missing.txt")
    with pytest.raises(FileNotFoundError):
        uow.commit()
    assert snapshot(tmp_path) == {}

def test_commit_twice_is_an_error(tmp_path):
    uow = UnitOfWork(); uow.commit()
    with pytest.raises(RuntimeError):
        uow.commit()
