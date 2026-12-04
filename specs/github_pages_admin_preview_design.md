# Feature: GitHub Pages 管理员视图静态预览

## Confirmed Decisions

- Static Pages should represent the interface visible to the local `admin` account across all preview pages.
- Use fictional or placeholder content only.
- Administrator controls may be visible for layout parity but must be disabled and non-functional.
- The public Pages site must not access the live backend, host metrics, deployment paths, task records, or user records.

## Requirements (EARS Format)

- While a visitor opens a static preview page, the system shall identify the displayed account as the administrator demo view.
- While a visitor opens the static overview, the page shall retain the administrator's personal-statistics area and show a distinct machine-active-task panel with clearly identified placeholder rows.
- While a visitor opens the static task list, the page shall show the administrator-only owner filter as a disabled control.
- While a visitor opens the static device page, the page shall show the administrator-only service-restart and factory-reset sections with disabled controls and clear static-demo messaging.
- While a visitor opens any static preview, the page shall use only placeholder content and shall not make requests to the application backend or expose real host, user, task, or file data.
- While a visitor activates a displayed administrator control, the static page shall not submit a request or perform an administrative action.

## Architecture

### Static UI

- Keep the root HTML pages as the GitHub Pages source; they are independent static documents, not Flask templates.
- Align administrator-only page structure with `web/templates/overview.html`, `history.html`, `device.html`, and `admin_accounts.html`.
- Use existing `assets/style.css` and demo styles. Mark the top-bar identity as `admin` in the authenticated static examples.
- Add the overview machine task panel and disabled admin owner filter; preserve mock/empty personal data.
- Add disabled service restart and factory reset controls to the device preview, with the same service scope and active-task warning as the live page.

### Security

- Keep the static preview banner and explicitly label mock data as illustrative.
- Do not embed production usernames beyond the fixed `admin` role, current task contents, host metrics, real filesystem paths, credentials, or API URLs.
- Do not add forms or enabled buttons that could submit administrative requests. Static buttons use the native disabled state.
- Do not add JavaScript fetches, authentication flows, or server connections to the static preview.

## Implementation Plan

1. Update the static overview, history, device, and account identity to match the administrator-visible layout.
2. Keep administrator controls disabled and use fictitious values or explanatory placeholders.
3. Update README preview notes and add parity/security assertions to static-preview tests.
4. Run static preview tests and inspect all changed root HTML for live endpoints or real values.
