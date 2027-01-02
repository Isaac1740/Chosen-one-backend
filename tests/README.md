# Tests

`pytest` from the repository root runs everything here against the `chosen_one_test` PostgreSQL
database. Frontend tests run with `npm test` in `chosen-one-frontend`.

## Adding a route

Every new route under `/api/v1` must be added to `test_permission_matrix.py`
(`test_every_route_is_classified` fails otherwise), in the list matching who may call it. That list
is what checks `401` without a session, `403` for the wrong role and `401` for a deactivated user.
A new WebSocket route needs its own handshake tests, as in `test_chat.py`.

# Acceptance criteria (spec Section 17)

43 criteria: 42 have automated tests, 1 rest on a manual check only,
2 have a manual check listed. `test_file.py::name` is a test in this folder; "frontend:" is
a test title in `chosen-one-frontend/src`. Status is from the Phase 9 run.

## Authentication and invitations

| AC | Criterion | Covered by | Status |
|---|---|---|---|
| AC-001 | No anonymous signup | `test_auth.py::test_ac001_no_signup_route`<br>`test_permission_matrix.py::test_every_route_is_classified` | pass |
| AC-002 | Only a hash of the invitation token is stored | `test_invitations.py::test_ac002_only_hash_is_stored` | pass |
| AC-003 | Invitation sets a password exactly once | `test_invitations.py::test_ac003_accept_once_then_generic_error` | pass |
| AC-004 | Expired link fails with the generic error | `test_invitations.py::test_ac004_expired_and_unknown_share_one_error`<br>`test_invitations.py::test_accept_route_generic_error_and_validation` | pass |
| AC-005 | Login sets HTTP-only cookies | `test_auth.py::test_ac005_login_sets_both_cookies`<br>`test_auth.py::test_ac005_secure_flag_follows_settings` | pass |
| AC-006 | Access 15 minutes, refresh 7 days | `test_auth.py::test_ac006_expired_tokens_rejected`<br>`test_auth.py::test_ac005_login_sets_both_cookies`<br>`test_config.py::test_valid_settings_and_defaults` | pass |
| AC-007 | `token_version` bump kills both tokens | `test_auth.py::test_ac007_token_version_bump_kills_both_tokens` | pass |
| AC-008 | Deactivated employee: no login, no API, chat closed | `test_auth.py::test_ac008_deactivated_user`<br>`test_users.py::test_deactivate_cuts_off_old_tokens_and_keeps_row`<br>`test_chat.py::test_deactivation_closes_the_users_open_sockets` | pass |
| AC-009 | Passwords are Argon2id hashes | `test_auth.py::test_ac009_hash_is_argon2id` | pass |
| AC-010 | CSRF protection; foreign origins rejected by CORS and WebSocket | `test_auth.py::test_ac010_csrf_on_login`<br>`test_auth.py::test_ac010_csrf_on_logout`<br>`test_auth.py::test_ac010_cors_allows_only_configured_origins`<br>`test_chat.py::test_origin_is_checked`<br>`test_chat.py::test_mark_read_needs_the_csrf_header` | pass |

## Roles and admin restrictions

| AC | Criterion | Covered by | Status |
|---|---|---|---|
| AC-020 | Employee gets 403 on every admin endpoint | `test_permission_matrix.py::test_admin_only_routes_reject_employees_and_deactivated_admins`<br>`test_permission_matrix.py::test_every_route_is_classified` | pass |
| AC-021 | Cannot deactivate self, another admin or the last admin | `test_users.py::test_ac021_self`<br>`test_users.py::test_ac021_other_admin`<br>`test_users.py::test_ac021_last_active_admin_service_level` | pass |
| AC-022 | Employee cannot create, edit or delete tasks | `test_tasks.py::test_ac022_employee_cannot_create_edit_delete` | pass |

## Tasks and dashboards

| AC | Criterion | Covered by | Status |
|---|---|---|---|
| AC-030 | Employee never sees another's tasks | `test_dashboard.py::test_ac030_ac031_employee_default_view`<br>`test_tasks.py::test_get_task_scoping`<br>`test_permission_matrix.py::test_employee_own_vs_other_task` | pass |
| AC-031 | Default view: every unsubmitted task, by due date | `test_dashboard.py::test_ac030_ac031_employee_default_view`<br>`test_dashboard.py::test_timezone_edge_uses_business_date_not_utc` | pass |
| AC-032 | Exact-date filter; clearing restores default | `test_dashboard.py::test_ac032_exact_date_for_both_roles`<br>frontend: "asks for the exact date picked, and for the default view when cleared (AC-032)" | pass |
| AC-033 | Submitted tasks only on the Submitted page | `test_dashboard.py::test_ac033_submitted_only_on_submitted_page` | pass |
| AC-034 | Soft delete hides, keeps row and history | `test_tasks.py::test_ac034_soft_delete_and_restore` | pass |
| AC-035 | History row in the same transaction | `test_tasks.py::test_ac035_one_history_row_per_write_in_order`<br>`test_tasks.py::test_history_is_rolled_back_with_a_failed_write` | pass |
| AC-036 | No 'Latest Tasks' section | frontend: "has no 'Latest Tasks' section for admins (AC-036)" | pass |
| AC-037 | Employee moves one stage forward only | `test_tasks.py::test_ac037_employee_forward_only`<br>`test_tasks.py::test_status_endpoint_is_status_only`<br>`test_tasks.py::test_employee_status_on_others_or_deleted_task_is_404`<br>`test_tasks.py::test_admin_any_status_submit_reopen_and_timestamps` | pass |

## Clients and billing

| AC | Criterion | Covered by | Status |
|---|---|---|---|
| AC-040 | One record per client and month; unique client names | `test_clients_billing.py::test_ac040_duplicate_month_409_and_service_level`<br>`test_clients_billing.py::test_client_create_trim_and_unique_case_insensitive`<br>`test_constraints.py::test_one_billing_record_per_client_per_month`<br>`test_constraints.py::test_client_name_is_unique_case_insensitively` | pass |
| AC-041 | Month not the first day is rejected | `test_clients_billing.py::test_ac041_month_must_be_first`<br>`test_constraints.py::test_billing_month_must_be_first_day` | pass |
| AC-042 | Payment status examples; expected must be positive | `test_clients_billing.py::test_ac042_examples_and_string_money`<br>`test_clients_billing.py::test_expected_validation`<br>`test_constraints.py::test_expected_amount_must_be_positive`<br>frontend: "edits the received amount in place, sending text and using the server's answer"<br>frontend: "groups the Indian way without losing precision" | pass |
| AC-043 | Employee cannot read or change clients or billing | `test_permission_matrix.py::test_admin_only_routes_reject_employees_and_deactivated_admins`<br>`test_clients_billing.py::test_ac043_service_level_employee_denied`<br>frontend: "offers billing to admins only, with no separate client page (AC-043, AC-044)" | pass |
| AC-044 | No standalone client page | frontend: "offers billing to admins only, with no separate client page (AC-043, AC-044)" | pass |

## Chat

| AC | Criterion | Covered by | Status |
|---|---|---|---|
| AC-050 | Messages appear live with sender and time | `test_chat.py::test_message_reaches_every_connected_socket`<br>Manual: Two browsers signed in as different users, both on Chat: a message sent in one appears in the other without reload, with name and time. | pass (tests); manual check open |
| AC-051 | History survives reload | `test_chat.py::test_history_survives_reconnect` | pass |
| AC-052 | Unauthenticated or deactivated users cannot connect | `test_chat.py::test_only_a_valid_ticket_authenticates`<br>`test_chat.py::test_cookies_and_the_query_string_do_not_authenticate` | pass |
| AC-053 | Unread indicator counts and clears | `test_chat.py::test_unread_count_and_mark_read`<br>`test_chat.py::test_new_account_starts_with_nothing_unread` | pass |

## Non-functional

| AC | Criterion | Covered by | Status |
|---|---|---|---|
| AC-060 | Usable at 320 px and desktop; keyboard only | Manual: At 320 px and at desktop width, using only the keyboard: log in, use the dashboard, change a task status, create a task, edit a billing amount, send a chat message, accept an invitation, log out. Pass: nothing scrolls sideways or is cut off, focus is always visible, every step can be done. | manual, owner to run |
| AC-061 | Validation errors use the envelope with field details | `test_errors.py::test_validation_error_has_field_details`<br>`test_clients_billing.py::test_ac041_month_must_be_first`<br>`test_tasks.py::test_ac074_assignee_must_be_active_employee` | pass |
| AC-062 | Migrations build the schema, which matches the models | `test_migrations.py::test_migrated_schema_matches_models`<br>`test_migrations.py::test_migrated_schema_has_exactly_the_six_tables`<br>`test_migrations.py::test_single_linear_head` | pass |

## Invitations, bootstrap, restore, accounts and access

| AC | Criterion | Covered by | Status |
|---|---|---|---|
| AC-070 | Copyable 72-hour link; resend replaces it | `test_invitations.py::test_ac070_expiry_is_72h_and_configurable`<br>`test_invitations.py::test_ac070_resend_invalidates_old_token`<br>`test_users.py::test_invite_route_returns_link_and_rejects_duplicate` | pass |
| AC-071 | First-admin command; no HTTP route makes admins | `test_cli.py::test_ac071_first_admin_once_only`<br>`test_cli.py::test_first_admin_refuses_even_if_existing_admin_inactive`<br>`test_permission_matrix.py::test_every_route_is_classified` | pass |
| AC-072 | Admin lists and restores deleted tasks | `test_tasks.py::test_ac034_soft_delete_and_restore`<br>`test_tasks.py::test_ac072_delete_and_restore_admin_only_at_service`<br>`test_dashboard.py::test_deleted_view_ignores_status_filter` | pass |
| AC-073 | No permanent user deletion | `test_users.py::test_every_users_route_is_in_the_matrix`<br>`test_invitations.py::test_ac079_revoke_deletes_pending_row_and_refuses_active` | pass |
| AC-074 | Deactivated employees keep tasks, get no new ones | `test_tasks.py::test_ac074_assignee_must_be_active_employee`<br>`test_tasks.py::test_ac075_assignee_rule_on_update` | pass |
| AC-075 | No tasks for admins | `test_tasks.py::test_ac074_assignee_must_be_active_employee`<br>`test_tasks.py::test_ac075_assignee_rule_on_update` | pass |
| AC-076 | No new tasks for inactive clients | `test_tasks.py::test_ac076_client_must_exist_and_be_active` | pass |
| AC-077 | After invitation: to login, no cookies; pending cannot log in | `test_invitations.py::test_pending_cannot_log_in_and_accept_does_not_sign_in`<br>frontend: "sets a password once both entries match, then sends the user to log in (AC-077)" | pass |
| AC-078 | 403 without permission, 404 for another's task | `test_permission_matrix.py::test_employee_own_vs_other_task`<br>`test_permission_matrix.py::test_admin_only_routes_reject_employees_and_deactivated_admins` | pass |
| AC-079 | Admin can revoke a pending invitation | `test_invitations.py::test_ac079_revoke_deletes_pending_row_and_refuses_active`<br>`test_users.py::test_resend_and_revoke_routes` | pass |
