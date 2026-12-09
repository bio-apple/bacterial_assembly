# Feature: 应用服务重启

## Confirmed Decisions

- Restart only `bacterial-web.service`, `bacterial-worker-qc.service`, and `bacterial-worker-assembly.service`.
- Do not restart PostgreSQL, Redis, Docker, reverse proxies, or other host services.
- Only the platform administrator can request a restart.
- Require an explicit confirmation dialog.
- Refuse the request while any task is queued, running, or cancelling.

## Requirements (EARS Format)

- While a platform administrator is logged in, when they open `/device`, the system shall show a separate control for restarting the application services.
- While a non-administrator is logged in, when they open `/device`, the system shall not show the restart control.
- While an administrator submits a restart request, the system shall require a valid CSRF token and an explicit client-side confirmation.
- While any task is queued, running, or cancelling, when a restart request is submitted, the system shall refuse to schedule a restart and explain that active tasks must finish first.
- While there are no active tasks, when a valid restart request is submitted, the system shall asynchronously request a restart of the Web and two Worker units only.
- If the restart helper is missing, unauthorized, or cannot be scheduled, the system shall report that the request failed rather than claiming success.
- While application services restart, the system shall preserve database records, uploads, results, and external infrastructure services.

## Architecture

### Frontend

- Add an administrator-only panel to `device.html` with the exact service scope and active-task restriction.
- Reuse the existing shared confirmation dialog; submit through a CSRF-protected POST form.
- Show the server's flashed result after redirect. Keep non-admin page content unchanged.

### Backend

- Add an administrator-only `POST /admin/services/restart` route using the existing platform-admin guard and CSRF hook.
- Check the shared task table for `queued`, `running`, and `cancelling` tasks before scheduling.
- Call a fixed, no-argument privileged helper using `sudo -n`, without a shell or user-controlled command arguments.
- The root-owned helper shall launch a transient systemd unit that restarts only the three application units, so stopping the Web unit does not kill the restart controller.
- Install the helper and an exact-command sudoers rule through `deploy/install_host.sh`; gracefully report unavailable configuration on hosts that have not installed it.
- Do not modify task/result data or database schema.

### Security and Operations

- Enforce administrator authorization server-side even though the UI hides the button.
- Require CSRF validation and reject non-POST requests.
- Restrict the privileged path to one root-owned helper with no arguments; the helper contains a fixed command allowlist and uses no shell expansion or request data.
- Check all active task states before scheduling and fail closed if the database check fails.
- Log blocked, failed, and accepted requests without logging secrets or task contents.
- PostgreSQL, Redis, Docker, reverse proxies, and unrelated system services are outside the privileged command.

## Implementation Plan

1. Record the service/restart terms in `CONTEXT.md` and this design.
2. Add the admin-only device-page control, confirmation behavior, and guarded restart route.
3. Add the fixed systemd helper and narrowly scoped sudoers installation; update deployment/security docs.
4. Add focused tests for authorization, CSRF, active-task blocking, fixed command scope, and error handling.
5. Run related route/unit tests and shell syntax checks; inspect the final diff.
