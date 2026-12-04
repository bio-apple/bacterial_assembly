"""Guarded restart requests for the application Web and Worker services."""

from __future__ import annotations

import subprocess

RESTART_HELPER = "/usr/local/sbin/bacterial-restart-application-services"


class ServiceRestartError(RuntimeError):
    """The host did not accept the application service restart request."""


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
