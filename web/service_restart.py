"""Guarded restart requests for the application Web and Worker services."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from typing import ContextManager

from web.cancel import CANCELLABLE_STATUSES
from web.pg import execute

RESTART_HELPER = "/usr/local/sbin/bacterial-restart-application-services"


class ServiceRestartError(RuntimeError):
    """The host did not accept the application service restart request."""


def has_active_jobs(connection: Callable[[], ContextManager]) -> bool:
    with connection() as db:
        row = execute(
            db,
            "SELECT EXISTS ("
            "SELECT 1 FROM jobs WHERE status = ANY(%s)"
            ") AS active",
            (list(CANCELLABLE_STATUSES),),
        ).fetchone()
    return bool(row["active"])


def request_service_restart() -> None:
    try:
        subprocess.run(
            ["/usr/bin/sudo", "-n", RESTART_HELPER],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ServiceRestartError from error
