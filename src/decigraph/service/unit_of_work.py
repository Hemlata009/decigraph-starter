"""All-or-nothing writes across several files.

Nothing touches disk until ``commit()``. If any step of the commit fails, every
file is put back exactly as it was. A power cut in the middle of a commit can
still leave a partial state (a plain filesystem has no multi-file transaction);
``DecisionService.validate()`` will detect that.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path


def _temp_path(directory: Path) -> Path:
    fd, name = tempfile.mkstemp(prefix=".uow.", suffix=".tmp", dir=directory)
    os.close(fd)
    return Path(name)


class UnitOfWork:
    def __init__(self) -> None:
        self._writes: dict[Path, str] = {}
        self._deletes: list[Path] = []
        self._committed = False

    def write(self, path: Path, content: str) -> None:
        self._writes[Path(path)] = content

    def delete(self, path: Path) -> None:
        if Path(path) not in self._deletes:
            self._deletes.append(Path(path))

    def commit(self) -> None:
        if self._committed:
            raise RuntimeError("this unit of work has already been committed")
        self._committed = True
        for target in self._deletes:
            if not target.exists():
                raise FileNotFoundError(f"cannot delete missing file: {target}")

        staged: dict[Path, Path] = {}    # target -> temp file holding the new content
        backups: dict[Path, Path] = {}   # target -> copy of the original content
        applied: list[Path] = []         # targets already replaced or removed
        try:
            for target, content in self._writes.items():
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = _temp_path(target.parent)
                staged[target] = temp
                with open(temp, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
            for target in [*self._writes, *self._deletes]:
                if target.exists() and target not in backups:
                    backup = _temp_path(target.parent)
                    backups[target] = backup
                    shutil.copy2(target, backup)
            for target, temp in staged.items():
                applied.append(target)
                os.replace(temp, target)
            for target in self._deletes:
                applied.append(target)
                target.unlink()
        except BaseException:
            # Put every touched file back. Restoring copies the backup rather than
            # renaming it, so rollback does not depend on the call that just failed.
            for target in reversed(applied):
                if target in backups:
                    shutil.copy2(backups[target], target)
                else:
                    target.unlink(missing_ok=True)
            for leftover in [*staged.values(), *backups.values()]:
                leftover.unlink(missing_ok=True)
            raise
        for backup in backups.values():
            backup.unlink(missing_ok=True)
