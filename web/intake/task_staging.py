"""暂存: on-disk work done while accepting an analysis task, undone as one unit.

``Staging`` records every directory, file, tree and moved read it touches. Until
``commit()`` is called, ``rollback()`` puts moved reads back where they came from
and removes whatever was created. Both are idempotent, so callers can roll back
in any ``except`` branch without tracking whether it already ran.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Mapping
from pathlib import Path

from web.infra.storage_paths import contained_path, is_inside

logger = logging.getLogger(__name__)


class Staging:
    def __init__(self) -> None:
        self._files: list[Path] = []
        self._dirs: list[Path] = []
        self._trees: list[Path] = []
        self._moves: list[tuple[Path, Path]] = []
        self._settled = False

    @property
    def settled(self) -> bool:
        return self._settled

    def track_file(self, *paths: Path) -> None:
        self._files.extend(paths)

    def track_dir(self, *paths: Path) -> None:
        """Remove with ``rmdir`` on rollback (children are listed before parents)."""
        self._dirs.extend(paths)

    def track_tree(self, path: Path) -> None:
        """Remove the whole tree on rollback."""
        self._trees.append(path)

    def make_dirs(self, *paths: Path) -> None:
        for path in paths:
            path.mkdir(parents=True)

    def move_in(self, source: Path, destination: Path) -> None:
        """Relocate a finished read into the task; rollback moves it back."""
        from web.infra.storage_paths import relocate_file

        relocate_file(source, destination)
        self._moves.append((destination, source))

    def commit(self) -> None:
        self._settled = True

    def rollback(self) -> None:
        if self._settled:
            return
        self._settled = True
        from web.infra.storage_paths import relocate_file

        for destination, source in reversed(self._moves):
            try:
                if destination.is_file():
                    relocate_file(destination, source)
            except OSError:
                logger.exception("Could not restore staged read %s", source)
        for path in self._files:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        for directory in self._dirs:
            try:
                directory.rmdir()
            except OSError:
                pass
        for tree in self._trees:
            shutil.rmtree(tree, ignore_errors=True)


def copy_job_inputs(
    row: Mapping, input_dir: Path, data_root: Path
) -> tuple[Path, Path]:
    copied = []
    for index, key in enumerate(("input_r1", "input_r2"), start=1):
        source = contained_path(data_root, row[key])
        if source.is_symlink() or not source.is_file() or source.stat().st_size <= 0:
            raise FileNotFoundError(key)
        destination = input_dir / "R{}{}".format(index, "".join(source.suffixes))
        if not is_inside(input_dir, destination):
            raise ValueError("path is outside the data root")
        shutil.copyfile(source, destination)
        copied.append(destination)
    return copied[0], copied[1]
