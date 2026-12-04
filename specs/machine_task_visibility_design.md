# Feature: 本机活动任务可见性

## Requirements (EARS Format)

- While a user is logged in, when the user opens the overview page, the system shall show active tasks on the shared analysis server without replacing that account's own task statistics.
- While a user is logged in, when the user requests the machine active-task endpoint, the system shall return queued, running, and cancelling tasks from the shared queue, regardless of task owner.
- While an active task is returned, the system shall expose only a generic task label, the submitting account's existing username, status, queue/start timestamps, and aggregate progress.
- While a task is not queued, running, or cancelling, when the endpoint is requested, the system shall exclude that task.
- While a task is shown to a different account, the system shall not expose sample or file names, raw job data, inputs, outputs, logs, errors, result links, or artifacts, and shall not permit access to that task's details or operations.
- While a user is not logged in, when the user requests the machine active-task endpoint, the system shall reject the request using the application's existing authentication behavior.
- While a user views the machine task panel, the system shall provide no cross-account detail, download, cancellation, deletion, or rerun action.

## Architecture

### Frontend

- Keep the existing personal overview statistics and recent-task section unchanged.
- Add a separate “本机运行任务” panel listing a fixed generic label, username, human-readable status, queue/start time, and aggregate completed/total-step progress.
- Render no task links or user-provided job values. Use Jinja's normal escaping for the username and timestamps.
- Show an explicit empty state when no active jobs exist; preserve responsive table behavior already used by the overview.

### Backend

- Add a dedicated authenticated read model for machine-wide active-task metadata; do not broaden `/api/jobs`, the job detail route, or ownership helpers.
- Add `GET /api/machine/active-jobs` with an explicit response allowlist: `label`, `username`, `status`, `queued_at`, `started_at`, and `progress` (`finished_steps`, `total_steps`, `percent`).
- Query only the active statuses with parameterized SQL. Fetch only the columns required to identify owner, status, timestamps, and to reuse the existing step progress read model.
- Reuse the existing job-step read model to calculate aggregate progress, but never serialize work-item labels, errors, or other task fields into this response.
- Use the same read model for the overview's initial server-rendered panel. Do not change database schema.

### Security

- Require an active authenticated session for the page and API, consistent with current route guards.
- Cross-account scope is read-only and limited to the active metadata allowlist; no ID-based lookup or action is exposed by this feature.
- Bind SQL values as parameters. Do not use the general task serializer or return database rows/raw job objects.
- Rely on Jinja autoescaping; the endpoint returns JSON and does not render user-provided markup.
- Preserve existing owner checks for job details, reports, downloads, logs, cancellation, deletion, and reruns. This feature adds no state-changing route.

## Implementation Plan

1. Add this design record and the matching domain term to root `CONTEXT.md`.
2. Implement the parameterized active-task metadata reader and authenticated API route.
3. Add a separate overview panel with the approved fields while keeping personal statistics intact.
4. Add focused tests for cross-owner active visibility, exact field minimization, terminal-job exclusion, and authentication.
5. Run the smallest relevant test set and inspect the resulting diff for accidental exposure or permission changes.
