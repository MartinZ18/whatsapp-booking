# E2E report

- Run date: 2026-12-28T14:14:03+00:00
- Commit: b86c838
- Python: 3.13.14
- Postgres: 16.15 (Debian 16.15-1.pgdg13+2)
- Result: 308/316 passed

## Failure-mode coverage

| Failure mode | Tests | Passed | Status |
|--------------|-------|--------|--------|
| F1 | 5 | 5 | covered |
| F2 | 13 | 13 | covered |
| F3 | 8 | 8 | covered |
| F4 | 26 | 26 | covered |
| F5 | 8 | 8 | covered |
| F6 | 4 | 4 | covered |
| F7 | 8 | 8 | covered |
| F8 | 2 | 2 | covered |
| F9 | 7 | 7 | covered |
| F10 | 17 | 17 | covered |
| F11 | 16 | 16 | covered |
| F12 | 8 | 8 | covered |
| F13 | 6 | 6 | covered |
| F14 | 3 | 3 | covered |
| F15 | 3 | 3 | covered |
| F16 | 50 | 50 | covered |
| F17 | 2 | 2 | covered |
| F18 | 49 | 49 | covered |
| F19 | 7 | 7 | covered |
| F20 | 3 | 3 | covered |
| F21 | 27 | 27 | covered |
| F22 | 12 | 12 | covered |
| F23 | 44 | 44 | covered |

## Tests

| Test | Failure modes | Result | Seconds |
|------|---------------|--------|---------|
| `tests/security/test_assistant_abuse_e2e.py::test_payment_link_refreshes_share_a_per_number_budget_and_refusals_skip_mercadopago` | - | PASSED | 0.48 |
| `tests/security/test_assistant_abuse_e2e.py::test_compromised_model_cannot_mass_assign_privileged_fields` | - | PASSED | 0.41 |
| `tests/security/test_assistant_abuse_e2e.py::test_booking_and_two_reschedules_racing_for_one_slot_leave_exactly_one_owner[0]` | - | PASSED | 1.17 |
| `tests/security/test_assistant_abuse_e2e.py::test_booking_and_two_reschedules_racing_for_one_slot_leave_exactly_one_owner[1]` | - | PASSED | 1.24 |
| `tests/security/test_assistant_abuse_e2e.py::test_booking_and_two_reschedules_racing_for_one_slot_leave_exactly_one_owner[2]` | - | PASSED | 1.27 |
| `tests/security/test_assistant_abuse_e2e.py::test_booking_and_two_reschedules_racing_for_one_slot_leave_exactly_one_owner[3]` | - | PASSED | 1.20 |
| `tests/security/test_assistant_abuse_e2e.py::test_cancel_racing_an_approved_payment_never_loses_the_refund[10]` | - | PASSED | 0.44 |
| `tests/security/test_assistant_abuse_e2e.py::test_cancel_racing_an_approved_payment_never_loses_the_refund[11]` | - | PASSED | 0.48 |
| `tests/security/test_assistant_abuse_e2e.py::test_cancel_racing_an_approved_payment_never_loses_the_refund[12]` | - | PASSED | 0.45 |
| `tests/security/test_assistant_abuse_e2e.py::test_cancel_racing_an_approved_payment_never_loses_the_refund[13]` | - | PASSED | 0.45 |
| `tests/security/test_assistant_abuse_e2e.py::test_cancel_racing_an_approved_payment_never_loses_the_refund[14]` | - | PASSED | 0.46 |
| `tests/security/test_assistant_abuse_e2e.py::test_cancel_racing_an_approved_payment_never_loses_the_refund[15]` | - | PASSED | 0.48 |
| `tests/security/test_errors_headers_nodb.py::test_internal_failures_answer_a_generic_500_without_internals[assistant-list]` | - | PASSED | 0.37 |
| `tests/security/test_errors_headers_nodb.py::test_internal_failures_answer_a_generic_500_without_internals[assistant-cancel]` | - | PASSED | 0.35 |
| `tests/security/test_errors_headers_nodb.py::test_internal_failures_answer_a_generic_500_without_internals[operator-get]` | - | PASSED | 0.35 |
| `tests/security/test_errors_headers_nodb.py::test_internal_failures_answer_a_generic_500_without_internals[operator-outbox]` | - | PASSED | 0.35 |
| `tests/security/test_errors_headers_nodb.py::test_validation_errors_do_not_reflect_the_rejected_input` | - | SKIPPED | 0.36 |
| `tests/security/test_errors_headers_nodb.py::test_responses_carry_baseline_security_headers` | - | SKIPPED | 0.71 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[GET-/docs]` | - | PASSED | 0.34 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[GET-/redoc]` | - | PASSED | 0.35 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[GET-/openapi.json]` | - | PASSED | 0.35 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[GET-/docs/]` | - | PASSED | 0.35 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[GET-/openapi.json/]` | - | PASSED | 0.34 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[HEAD-/docs]` | - | PASSED | 0.35 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[HEAD-/redoc]` | - | PASSED | 0.35 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[HEAD-/openapi.json]` | - | PASSED | 0.36 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[HEAD-/docs/]` | - | PASSED | 0.34 |
| `tests/security/test_errors_headers_nodb.py::test_api_docs_and_schema_need_the_operator_key[HEAD-/openapi.json/]` | - | PASSED | 0.34 |
| `tests/security/test_infra_compose_exposure.py::test_every_published_port_is_bound_to_loopback_and_postgres_publishes_nothing` | - | PASSED | 0.00 |
| `tests/security/test_infra_compose_exposure.py::test_n8n_cannot_reach_postgres_and_the_db_password_is_not_a_repo_literal` | - | SKIPPED | 0.00 |
| `tests/security/test_infra_compose_exposure.py::test_n8n_never_persists_message_text_in_execution_logs` | - | SKIPPED | 0.00 |
| `tests/security/test_infra_compose_exposure.py::test_containers_drop_privileges_and_pin_images` | - | SKIPPED | 0.00 |
| `tests/security/test_infra_compose_exposure.py::test_api_image_runs_as_an_unprivileged_user` | - | PASSED | 0.00 |
| `tests/security/test_n8n_assistant_workflow.py::test_every_assistant_tool_is_a_fixed_internal_route_acting_as_the_sender_with_the_reduced_key` | - | PASSED | 0.00 |
| `tests/security/test_n8n_assistant_workflow.py::test_outbound_messages_go_only_to_the_sender_and_memory_is_per_sender` | - | PASSED | 0.00 |
| `tests/security/test_n8n_assistant_workflow.py::test_the_model_only_runs_behind_the_per_number_message_gate` | - | PASSED | 0.00 |
| `tests/security/test_n8n_assistant_workflow.py::test_every_outbound_send_reachable_from_the_trigger_is_behind_the_message_gate` | - | SKIPPED | 0.00 |
| `tests/security/test_n8n_assistant_workflow.py::test_system_prompt_holds_nothing_that_hurts_if_leaked` | - | PASSED | 0.00 |
| `tests/security/test_n8n_assistant_workflow.py::test_forged_inbound_whatsapp_webhook_is_rejected[unsigned]` | - | SKIPPED | 0.00 |
| `tests/security/test_n8n_assistant_workflow.py::test_forged_inbound_whatsapp_webhook_is_rejected[bad-signature]` | - | SKIPPED | 0.00 |
| `tests/test_assistant_key_e2e.py::test_assistant_acts_on_the_senders_own_reservations_through_the_me_routes` | F23, F18, F16 | PASSED | 0.57 |
| `tests/test_assistant_key_e2e.py::test_me_routes_reject_reservation_ids_that_are_not_uuids` | F23 | PASSED | 0.41 |
| `tests/test_assistant_key_e2e.py::test_assistant_cannot_see_or_change_another_customers_reservation_on_any_me_route` | F23, F16 | PASSED | 0.47 |
| `tests/test_assistant_key_e2e.py::test_phone_in_the_booking_body_is_rejected_and_never_touches_that_customer` | F23, F16 | PASSED | 0.39 |
| `tests/test_assistant_key_e2e.py::test_assistant_key_is_refused_everything_outside_the_exact_allow_list` | F23, F18 | PASSED | 0.46 |
| `tests/test_assistant_key_e2e.py::test_operator_key_keeps_full_access_and_ignores_the_customer_header` | F18 | PASSED | 0.19 |
| `tests/test_assistant_key_e2e.py::test_missing_wrong_and_near_miss_keys_stay_401` | F18 | PASSED | 1.41 |
| `tests/test_assistant_key_e2e.py::test_unset_assistant_key_never_accepts_an_empty_or_missing_key[missing-key-no-phone]` | F18 | PASSED | 1.29 |
| `tests/test_assistant_key_e2e.py::test_unset_assistant_key_never_accepts_an_empty_or_missing_key[missing-key-with-phone]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_unset_assistant_key_never_accepts_an_empty_or_missing_key[missing-key-blank-phone]` | F18 | PASSED | 1.33 |
| `tests/test_assistant_key_e2e.py::test_unset_assistant_key_never_accepts_an_empty_or_missing_key[empty-key-no-phone]` | F18 | PASSED | 1.29 |
| `tests/test_assistant_key_e2e.py::test_unset_assistant_key_never_accepts_an_empty_or_missing_key[empty-key-with-phone]` | F18 | PASSED | 1.27 |
| `tests/test_assistant_key_e2e.py::test_unset_assistant_key_never_accepts_an_empty_or_missing_key[empty-key-blank-phone]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_dot_segments_and_encoded_paths_never_reach_operator_routes_or_b_data` | F23, F18 | PASSED | 0.22 |
| `tests/test_assistant_key_e2e.py::test_missing_or_invalid_customer_header_is_refused_before_anything_runs` | F23, F18, F16 | PASSED | 4.69 |
| `tests/test_assistant_key_e2e.py::test_every_documented_argentine_format_is_one_identity_through_the_header[+5492615551234]` | F16 | PASSED | 0.38 |
| `tests/test_assistant_key_e2e.py::test_every_documented_argentine_format_is_one_identity_through_the_header[5492615551234]` | F16 | PASSED | 0.37 |
| `tests/test_assistant_key_e2e.py::test_every_documented_argentine_format_is_one_identity_through_the_header[54 9 261 555 1234]` | F16 | PASSED | 0.37 |
| `tests/test_assistant_key_e2e.py::test_every_documented_argentine_format_is_one_identity_through_the_header[+54 261 555-1234]` | F16 | PASSED | 0.37 |
| `tests/test_assistant_key_e2e.py::test_every_documented_argentine_format_is_one_identity_through_the_header[2615551234]` | F16 | PASSED | 0.37 |
| `tests/test_assistant_key_e2e.py::test_every_documented_argentine_format_is_one_identity_through_the_header[0261 15-555-1234]` | F16 | PASSED | 0.39 |
| `tests/test_assistant_key_e2e.py::test_every_documented_argentine_format_is_one_identity_through_the_header[(0261) 155551234]` | F16 | PASSED | 0.37 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[\u0662\u0666\u0661\u0665\u0665\u0665\u0661\u0662\u0663\u0664]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[\u06f2\u06f6\u06f1\u06f5\u06f5\u06f5\u06f1\u06f2\u06f3\u06f4]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[\uff12\uff16\uff11\uff15\uff15\uff15\uff11\uff12\uff13\uff14]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[+\u0665\u0664\u0669\u0662\u0666\u0661\u0665\u0665\u0665\u0661\u0662\u0663\u0664]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[447151234567]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[+447151234567]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[+44 7151 234567]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[+3312345678]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[+52 1 55 1234 5678]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[0054 9 261 555 1234]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[54 9261555123]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[+54 9 261 555 123]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[54 9 11 4444 555]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[9261555123]` | F16, F23 | PASSED | 0.02 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[0 9261555123]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[54+9261555 1234]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[2615551234+]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[261+5551234]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[+54 +9 261 555 1234]` | F16, F23 | PASSED | 0.05 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[261 15 555 1234 ]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity[261\xa05551234]` | F16, F23 | PASSED | 0.01 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[empty-operator-dev]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[empty-operator-prod]` | F18 | PASSED | 1.29 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[blank-operator-dev]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[blank-operator-prod]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[padded-operator-dev]` | F18 | PASSED | 1.25 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[padded-operator-prod]` | F18 | PASSED | 1.27 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[tab-operator-dev]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[tab-operator-prod]` | F18 | PASSED | 1.27 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[blank-assistant-dev]` | F18 | PASSED | 1.29 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[blank-assistant-prod]` | F18 | PASSED | 1.53 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[padded-left-assistant-dev]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[padded-left-assistant-prod]` | F18 | PASSED | 1.30 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[padded-right-assistant-dev]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[padded-right-assistant-prod]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[equal-keys-dev]` | F18 | PASSED | 1.39 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[equal-keys-prod]` | F18 | PASSED | 1.28 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[equal-after-strip-dev]` | F18 | PASSED | 1.33 |
| `tests/test_assistant_key_e2e.py::test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment[equal-after-strip-prod]` | F18 | PASSED | 1.29 |
| `tests/test_assistant_key_e2e.py::test_production_refuses_to_start_without_a_distinct_assistant_key[missing]` | F18 | PASSED | 1.27 |
| `tests/test_assistant_key_e2e.py::test_production_refuses_to_start_without_a_distinct_assistant_key[empty]` | F18 | PASSED | 1.27 |
| `tests/test_assistant_key_e2e.py::test_production_refuses_to_start_without_a_distinct_assistant_key[blank]` | F18 | PASSED | 1.27 |
| `tests/test_assistant_key_e2e.py::test_production_refuses_to_start_without_a_distinct_assistant_key[equals-operator-key]` | F18 | PASSED | 1.27 |
| `tests/test_assistant_key_e2e.py::test_production_starts_with_a_distinct_assistant_key_and_dev_without_one` | F18 | PASSED | 3.33 |
| `tests/test_booking_e2e.py::test_ten_simultaneous_requests_for_one_slot_yield_a_single_hold` | F1 | PASSED | 1.10 |
| `tests/test_booking_e2e.py::test_one_phone_booking_concurrently_ends_with_a_single_pending_hold` | F15 | PASSED | 0.75 |
| `tests/test_booking_e2e.py::test_reschedule_of_a_paid_reservation_is_atomic_and_rearms_the_reminder` | F7, F8 | PASSED | 0.08 |
| `tests/test_booking_e2e.py::test_pending_hold_keeps_its_deadline_when_rescheduled` | F7 | PASSED | 0.03 |
| `tests/test_booking_e2e.py::test_invalid_reschedule_target_is_rejected_and_changes_nothing[2026-11-07T10:00:00-03:00-non_workday]` | F7, F10 | PASSED | 0.04 |
| `tests/test_booking_e2e.py::test_invalid_reschedule_target_is_rejected_and_changes_nothing[2026-11-03T18:00:00-03:00-outside_hours]` | F7, F10 | PASSED | 0.03 |
| `tests/test_booking_e2e.py::test_invalid_reschedule_target_is_rejected_and_changes_nothing[2026-11-03T10:10:00-03:00-not_on_slot_grid]` | F7, F10 | PASSED | 0.03 |
| `tests/test_booking_e2e.py::test_invalid_reschedule_target_is_rejected_and_changes_nothing[2026-11-02T09:30:00-03:00-in_the_past]` | F7, F10 | PASSED | 0.03 |
| `tests/test_booking_e2e.py::test_cannot_reschedule_a_cancelled_or_lapsed_reservation` | F7 | PASSED | 0.07 |
| `tests/test_booking_e2e.py::test_same_customer_in_three_phone_formats_is_one_identity_with_one_live_hold` | F15, F16 | PASSED | 0.07 |
| `tests/test_booking_e2e.py::test_failed_request_does_not_replace_the_existing_hold` | F15 | PASSED | 0.05 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[+5492615551234-+5492615551234]` | F16 | PASSED | 0.03 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[2615551234-+5492615551234]` | F16 | PASSED | 0.02 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[0261 15-555-1234-+5492615551234]` | F16 | PASSED | 0.02 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[(0261) 155551234-+5492615551234]` | F16 | PASSED | 0.02 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[+54 261 555-1234-+5492615551234]` | F16 | PASSED | 0.02 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[54 9 261 555 1234-+5492615551234]` | F16 | PASSED | 0.02 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[011 15-4444-5555-+5491144445555]` | F16 | PASSED | 0.03 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[+54 9 11 4444-5555-+5491144445555]` | F16 | PASSED | 0.02 |
| `tests/test_booking_e2e.py::test_argentine_phone_formats_normalize_to_e164[11 4444 5555-+5491144445555]` | F16 | PASSED | 0.02 |
| `tests/test_booking_e2e.py::test_unparseable_phone_is_rejected[]` | F16 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_unparseable_phone_is_rejected[abc]` | F16 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_unparseable_phone_is_rejected[12345]` | F16 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_unparseable_phone_is_rejected[+1 202 555 0100]` | F16 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_unparseable_phone_is_rejected[26155512345678]` | F16 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_unparseable_phone_is_rejected[0261 15-555-123x]` | F16 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_every_advertised_slot_is_accepted_and_returns_the_same_instant` | F10, F11 | PASSED | 0.33 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-03T08:30:00-03:00-outside_hours]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-03T18:00:00-03:00-outside_hours]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-03T17:45:00-03:00-not_on_slot_grid]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-03T09:10:00-03:00-not_on_slot_grid]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-03T09:00:30-03:00-not_on_slot_grid]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-07T10:00:00-03:00-non_workday]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-08T10:00:00-03:00-non_workday]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-02T09:30:00-03:00-in_the_past]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-02T10:00:00-03:00-in_the_past]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_slot_rules_in_business_local_time[2026-11-03T09:00:00+00:00-outside_hours]` | F10, F11 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_offsets_are_converted_and_storage_is_utc` | F10, F11 | PASSED | 0.03 |
| `tests/test_booking_e2e.py::test_availability_follows_the_clock_and_skips_non_workdays` | F10, F11 | PASSED | 0.06 |
| `tests/test_booking_e2e.py::test_response_times_are_always_business_local` | F11 | PASSED | 0.03 |
| `tests/test_booking_e2e.py::test_expired_hold_frees_the_slot_for_someone_else` | F1 | PASSED | 0.11 |
| `tests/test_booking_e2e.py::test_a_lapsed_hold_that_was_not_swept_does_not_block_the_slot` | F1 | PASSED | 0.06 |
| `tests/test_booking_e2e.py::test_confirmed_reservations_are_never_swept` | F1 | PASSED | 0.05 |
| `tests/test_booking_e2e.py::test_cancelling_a_paid_reservation_flags_a_refund_and_frees_the_slot` | F9 | PASSED | 0.08 |
| `tests/test_booking_e2e.py::test_cancelling_an_unpaid_hold_owes_no_refund` | F9 | PASSED | 0.08 |
| `tests/test_booking_e2e.py::test_unexpected_free_text_never_reaches_storage` | F17 | PASSED | 0.01 |
| `tests/test_booking_e2e.py::test_lookups_and_references_fail_cleanly` | - | PASSED | 0.05 |
| `tests/test_booking_e2e.py::test_seed_data_lets_the_demo_run` | - | PASSED | 0.00 |
| `tests/test_booking_e2e.py::test_time_travel_does_not_exist_outside_the_test_environment[dev]` | - | PASSED | 0.91 |
| `tests/test_booking_e2e.py::test_time_travel_does_not_exist_outside_the_test_environment[prod]` | - | PASSED | 0.89 |
| `tests/test_customer_scope_e2e.py::test_another_customer_cannot_read_move_cancel_or_relink_a_reservation` | F23, F16 | PASSED | 0.21 |
| `tests/test_customer_scope_e2e.py::test_owner_acts_on_their_reservation_with_any_phone_format` | F23, F16 | PASSED | 0.08 |
| `tests/test_customer_scope_e2e.py::test_a_failed_reschedule_by_the_owner_still_reports_the_real_reason` | F23 | PASSED | 0.05 |
| `tests/test_customer_scope_e2e.py::test_scoped_routes_need_the_api_key_and_a_valid_phone` | F23, F18 | PASSED | 0.04 |
| `tests/test_customer_scope_e2e.py::test_listing_shows_only_my_active_future_reservations_in_local_time` | F23, F11 | PASSED | 0.17 |
| `tests/test_customer_scope_e2e.py::test_a_name_that_closes_the_json_string_cannot_change_the_booking` | F23 | PASSED | 0.02 |
| `tests/test_customer_scope_e2e.py::test_names_that_are_empty_oversized_or_carry_control_characters_are_rejected[]` | F23 | PASSED | 0.01 |
| `tests/test_customer_scope_e2e.py::test_names_that_are_empty_oversized_or_carry_control_characters_are_rejected[   ]` | F23 | PASSED | 0.01 |
| `tests/test_customer_scope_e2e.py::test_names_that_are_empty_oversized_or_carry_control_characters_are_rejected[Ana\nP\xe9rez]` | F23 | PASSED | 0.01 |
| `tests/test_customer_scope_e2e.py::test_names_that_are_empty_oversized_or_carry_control_characters_are_rejected[Ana\x00]` | F23 | PASSED | 0.01 |
| `tests/test_customer_scope_e2e.py::test_names_that_are_empty_oversized_or_carry_control_characters_are_rejected[Ana\tP\xe9rez]` | F23 | PASSED | 0.01 |
| `tests/test_customer_scope_e2e.py::test_names_that_are_empty_oversized_or_carry_control_characters_are_rejected[Ana\u2028P\xe9rez]` | F23 | PASSED | 0.01 |
| `tests/test_customer_scope_e2e.py::test_names_that_are_empty_oversized_or_carry_control_characters_are_rejected[AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA]` | F23 | PASSED | 0.01 |
| `tests/test_customer_scope_e2e.py::test_names_are_trimmed_and_accept_accents_quotes_and_the_full_length` | F23 | PASSED | 0.04 |
| `tests/test_customer_scope_e2e.py::test_unknown_fields_and_non_integer_ids_are_rejected` | F23, F17 | PASSED | 0.06 |
| `tests/test_customer_scope_e2e.py::test_queued_messages_carry_mendoza_local_time_with_offset` | F11 | PASSED | 0.04 |
| `tests/test_customer_scope_e2e.py::test_plain_digit_string_ids_from_n8n_still_book` | F23 | PASSED | 0.02 |
| `tests/test_delivery_e2e.py::test_three_parallel_claimers_get_disjoint_reminders_and_each_is_sent_once` | F12 | PASSED | 0.98 |
| `tests/test_delivery_e2e.py::test_a_crashed_claimer_loses_its_lease_and_its_late_ack_is_rejected` | F12 | PASSED | 0.15 |
| `tests/test_delivery_e2e.py::test_a_slow_but_valid_ack_after_the_lease_is_still_accepted_when_nobody_reclaimed` | F12 | PASSED | 0.06 |
| `tests/test_delivery_e2e.py::test_reschedule_after_a_claim_invalidates_it_and_rearms_for_the_new_time` | F13 | PASSED | 0.10 |
| `tests/test_delivery_e2e.py::test_a_reminder_already_sent_is_sent_again_for_the_new_time` | F13 | PASSED | 0.08 |
| `tests/test_delivery_e2e.py::test_cancelling_after_a_claim_rejects_the_ack_and_removes_the_reminder_for_good` | F13 | PASSED | 0.09 |
| `tests/test_delivery_e2e.py::test_a_refund_after_a_claim_rejects_the_ack` | F13, F22 | PASSED | 0.08 |
| `tests/test_delivery_e2e.py::test_no_reminder_when_confirmed_less_than_24_hours_before_the_start` | F13 | PASSED | 0.10 |
| `tests/test_delivery_e2e.py::test_rescheduling_into_the_last_24_hours_drops_the_reminder` | F13 | PASSED | 0.05 |
| `tests/test_delivery_e2e.py::test_a_reservation_whose_start_has_passed_is_never_claimable` | F12 | PASSED | 0.03 |
| `tests/test_delivery_e2e.py::test_only_confirmed_reservations_with_an_unsent_due_reminder_are_claimed` | F12 | PASSED | 0.08 |
| `tests/test_delivery_e2e.py::test_two_parallel_outbox_claimers_split_the_messages_from_a_duplicate_storm` | F3, F12 | PASSED | 2.38 |
| `tests/test_delivery_e2e.py::test_outbox_is_oldest_first_and_carries_what_the_notifier_needs` | F3 | PASSED | 1.94 |
| `tests/test_delivery_e2e.py::test_outbox_lease_expiry_acks_are_idempotent_and_stale_acks_lose` | F12 | PASSED | 0.12 |
| `tests/test_delivery_e2e.py::test_delivery_routes_require_the_api_key[/reminders/claim]` | F18 | PASSED | 0.00 |
| `tests/test_delivery_e2e.py::test_delivery_routes_require_the_api_key[/outbox/claim]` | F18 | PASSED | 0.00 |
| `tests/test_delivery_e2e.py::test_delivery_routes_require_the_api_key[/reminders/00000000-0000-0000-0000-000000000000/sent]` | F18 | PASSED | 0.00 |
| `tests/test_delivery_e2e.py::test_delivery_routes_require_the_api_key[/outbox/1/sent]` | F18 | PASSED | 0.00 |
| `tests/test_delivery_e2e.py::test_claim_and_ack_inputs_are_validated` | F12 | PASSED | 0.05 |
| `tests/test_payments_e2e.py::test_booking_creates_a_deposit_preference_that_expires_with_the_hold` | F6 | PASSED | 0.02 |
| `tests/test_payments_e2e.py::test_five_identical_notifications_in_parallel_confirm_once` | F3 | PASSED | 0.67 |
| `tests/test_payments_e2e.py::test_late_payment_after_the_slot_was_rebooked_is_orphaned_for_refund` | F2 | PASSED | 0.08 |
| `tests/test_payments_e2e.py::test_late_payment_for_a_still_free_slot_confirms[swept]` | F2 | PASSED | 0.06 |
| `tests/test_payments_e2e.py::test_late_payment_for_a_still_free_slot_confirms[lapsed-not-swept]` | F2 | PASSED | 0.05 |
| `tests/test_payments_e2e.py::test_late_payment_confirms_over_another_customers_lapsed_unswept_hold` | F2 | PASSED | 0.06 |
| `tests/test_payments_e2e.py::test_payment_for_a_slot_that_already_started_is_orphaned` | F2 | PASSED | 0.04 |
| `tests/test_payments_e2e.py::test_payment_for_a_cancelled_reservation_is_flagged_for_refund` | F2 | PASSED | 0.06 |
| `tests/test_payments_e2e.py::test_body_cannot_force_approval_and_a_rejected_payment_can_be_retried` | F4, F6 | PASSED | 0.07 |
| `tests/test_payments_e2e.py::test_invalid_signatures_are_rejected_before_anything_is_fetched_or_changed[wrong-secret]` | F4 | PASSED | 0.03 |
| `tests/test_payments_e2e.py::test_invalid_signatures_are_rejected_before_anything_is_fetched_or_changed[missing]` | F4 | PASSED | 0.03 |
| `tests/test_payments_e2e.py::test_invalid_signatures_are_rejected_before_anything_is_fetched_or_changed[garbled]` | F4 | PASSED | 0.03 |
| `tests/test_payments_e2e.py::test_invalid_signatures_are_rejected_before_anything_is_fetched_or_changed[other-payment-id]` | F4 | PASSED | 0.03 |
| `tests/test_payments_e2e.py::test_invalid_signatures_are_rejected_before_anything_is_fetched_or_changed[tampered-request-id]` | F4 | PASSED | 0.03 |
| `tests/test_payments_e2e.py::test_only_the_test_environment_may_run_without_a_secret_and_a_secret_is_always_enforced` | F4, F21 | PASSED | 0.97 |
| `tests/test_payments_e2e.py::test_payment_with_a_foreign_reference_is_acknowledged_and_ignored[<lambda>0]` | F5 | PASSED | 0.01 |
| `tests/test_payments_e2e.py::test_payment_with_a_foreign_reference_is_acknowledged_and_ignored[<lambda>1]` | F5 | PASSED | 0.01 |
| `tests/test_payments_e2e.py::test_unknown_reservation_reference_is_acknowledged_without_touching_any_reservation` | F5 | PASSED | 0.04 |
| `tests/test_payments_e2e.py::test_only_payment_notifications_are_processed` | F5 | PASSED | 0.02 |
| `tests/test_payments_e2e.py::test_approved_payment_with_the_wrong_amount_or_currency_is_not_confirmed[100-ARS]` | F19 | PASSED | 0.05 |
| `tests/test_payments_e2e.py::test_approved_payment_with_the_wrong_amount_or_currency_is_not_confirmed[5000-USD]` | F19 | PASSED | 0.05 |
| `tests/test_payments_e2e.py::test_approved_payment_with_the_wrong_amount_or_currency_is_not_confirmed[5000.5-ARS]` | F19 | PASSED | 0.05 |
| `tests/test_payments_e2e.py::test_provider_outage_on_booking_leaves_no_hold_and_keeps_the_old_one[500]` | F14 | PASSED | 0.06 |
| `tests/test_payments_e2e.py::test_provider_outage_on_booking_leaves_no_hold_and_keeps_the_old_one[timeout]` | F14 | PASSED | 1.57 |
| `tests/test_payments_e2e.py::test_payment_link_refresh_fails_cleanly_when_the_provider_is_down` | F14, F6 | PASSED | 0.03 |
| `tests/test_payments_e2e.py::test_payment_link_only_for_a_live_pending_hold` | F6 | PASSED | 0.11 |
| `tests/test_payments_e2e.py::test_provider_failure_during_a_webhook_is_5xx_and_a_retry_succeeds[500]` | F20 | PASSED | 0.05 |
| `tests/test_payments_e2e.py::test_provider_failure_during_a_webhook_is_5xx_and_a_retry_succeeds[timeout]` | F20 | PASSED | 1.57 |
| `tests/test_payments_e2e.py::test_database_failure_during_a_webhook_is_5xx_and_leaves_nothing_half_done` | F20 | PASSED | 0.07 |
| `tests/test_payments_e2e.py::test_refund_after_confirmation_frees_the_slot_and_stops_reminders[refunded]` | F22 | PASSED | 0.10 |
| `tests/test_payments_e2e.py::test_refund_after_confirmation_frees_the_slot_and_stops_reminders[charged_back]` | F22 | PASSED | 0.10 |
| `tests/test_payments_e2e.py::test_refund_notification_for_an_unconfirmed_reservation_changes_nothing` | F22 | PASSED | 0.03 |
| `tests/test_payments_e2e.py::test_every_extra_approved_payment_on_a_confirmed_reservation_is_refund_due_with_its_own_message` | F2, F3 | PASSED | 0.10 |
| `tests/test_payments_e2e.py::test_redelivering_a_duplicate_payment_notification_queues_one_message` | F3 | PASSED | 0.50 |
| `tests/test_payments_e2e.py::test_correct_payment_after_a_mismatch_confirms_and_the_mismatched_one_stays_refund_due` | F19 | PASSED | 0.07 |
| `tests/test_payments_e2e.py::test_correct_payment_after_a_mismatch_is_orphaned_when_the_slot_was_taken` | F19, F2 | PASSED | 0.09 |
| `tests/test_payments_e2e.py::test_refunding_a_duplicate_payment_leaves_the_confirmed_booking_alone` | F22 | PASSED | 0.09 |
| `tests/test_payments_e2e.py::test_refunding_the_confirming_payment_frees_the_slot_but_keeps_other_refunds_pending` | F22 | PASSED | 0.10 |
| `tests/test_payments_e2e.py::test_production_refuses_to_start_without_payment_configuration[nothing]` | F21 | PASSED | 1.46 |
| `tests/test_payments_e2e.py::test_production_refuses_to_start_without_payment_configuration[no-secret]` | F21 | PASSED | 1.27 |
| `tests/test_payments_e2e.py::test_production_refuses_to_start_without_payment_configuration[no-token]` | F21 | PASSED | 1.27 |
| `tests/test_payments_e2e.py::test_production_refuses_to_start_without_payment_configuration[no-public-url]` | F21 | PASSED | 1.27 |
| `tests/test_payments_e2e.py::test_production_starts_with_complete_payment_configuration` | F21 | PASSED | 1.69 |
| `tests/test_payments_hardening_e2e.py::test_cancelling_a_confirmed_reservation_flags_the_confirming_payment` | F9 | PASSED | 0.07 |
| `tests/test_payments_hardening_e2e.py::test_cancelling_an_unpaid_hold_or_a_mismatch_owes_nothing_extra` | F9 | PASSED | 0.04 |
| `tests/test_payments_hardening_e2e.py::test_redelivering_the_confirming_payment_after_cancel_is_a_no_op` | F2, F9 | PASSED | 0.09 |
| `tests/test_payments_hardening_e2e.py::test_refunding_the_deposit_of_a_cancelled_booking_clears_the_debt[refunded]` | F22 | PASSED | 0.08 |
| `tests/test_payments_hardening_e2e.py::test_refunding_the_deposit_of_a_cancelled_booking_clears_the_debt[charged_back]` | F22 | PASSED | 0.08 |
| `tests/test_payments_hardening_e2e.py::test_refunding_a_mismatched_payment_clears_the_debt` | F19, F22 | PASSED | 0.06 |
| `tests/test_payments_hardening_e2e.py::test_refunding_an_orphaned_payment_clears_the_debt_and_leaves_the_new_owner_alone` | F2, F22 | PASSED | 0.09 |
| `tests/test_payments_hardening_e2e.py::test_after_a_mismatch_only_the_mismatched_payment_is_owed` | F19 | PASSED | 0.10 |
| `tests/test_payments_hardening_e2e.py::test_refunding_the_confirming_payment_still_frees_the_slot_with_nothing_owed` | F22 | PASSED | 0.08 |
| `tests/test_payments_hardening_e2e.py::test_migration_006_moves_the_legacy_reservation_flag_onto_payments` | F9, F2 | PASSED | 1.78 |
| `tests/test_payments_hardening_e2e.py::test_migration_006_refuses_to_drop_a_flag_that_has_no_payment_to_carry_it` | F9 | PASSED | 0.31 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET-None-dev]` | F21 | PASSED | 1.29 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET-None-prod]` | F21 | PASSED | 1.26 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET--dev]` | F21 | PASSED | 1.26 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET--prod]` | F21 | PASSED | 1.28 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET-   -dev]` | F21 | PASSED | 1.27 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET-   -prod]` | F21 | PASSED | 1.26 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET- secret-dev]` | F21 | PASSED | 1.27 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET- secret-prod]` | F21 | PASSED | 1.26 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET-secret -dev]` | F21 | PASSED | 1.26 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_WEBHOOK_SECRET-secret -prod]` | F21 | PASSED | 1.27 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN-None-dev]` | F21 | PASSED | 1.26 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN-None-prod]` | F21 | PASSED | 1.25 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN--dev]` | F21 | PASSED | 1.28 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN--prod]` | F21 | PASSED | 1.25 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN-   -dev]` | F21 | PASSED | 1.27 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN-   -prod]` | F21 | PASSED | 1.26 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN- token-dev]` | F21 | PASSED | 1.33 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN- token-prod]` | F21 | PASSED | 1.26 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN-token\t-dev]` | F21 | PASSED | 1.30 |
| `tests/test_payments_hardening_e2e.py::test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test[MP_ACCESS_TOKEN-token\t-prod]` | F21 | PASSED | 1.33 |
| `tests/test_payments_hardening_e2e.py::test_dev_starts_with_both_secrets_and_only_the_test_environment_may_omit_them` | F21 | PASSED | 4.77 |
| `tests/test_payments_hardening_e2e.py::test_an_unsigned_id_is_never_processed_even_with_a_valid_signature_for_something_else` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_a_conflicting_id_parameter_cannot_redirect_the_signed_id` | F4 | PASSED | 0.04 |
| `tests/test_payments_hardening_e2e.py::test_a_non_digit_payment_id_is_rejected_before_any_provider_call[traversal]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_a_non_digit_payment_id_is_rejected_before_any_provider_call[space]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_a_non_digit_payment_id_is_rejected_before_any_provider_call[letters]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_a_non_digit_payment_id_is_rejected_before_any_provider_call[arabic-indic]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_a_non_digit_payment_id_is_rejected_before_any_provider_call[huge]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_a_non_digit_payment_id_is_rejected_before_any_provider_call[encoded-slash]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_a_non_digit_payment_id_is_rejected_before_any_provider_call[negative]` | F4 | PASSED | 0.04 |
| `tests/test_payments_hardening_e2e.py::test_a_non_digit_payment_id_is_rejected_before_any_provider_call[float]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_signature_timestamp_must_be_fresh[ms-too-old]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_signature_timestamp_must_be_fresh[ms-too-far-future]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_signature_timestamp_must_be_fresh[ms-recent]` | F4 | PASSED | 0.04 |
| `tests/test_payments_hardening_e2e.py::test_signature_timestamp_must_be_fresh[ms-slightly-ahead]` | F4 | PASSED | 0.05 |
| `tests/test_payments_hardening_e2e.py::test_signature_timestamp_must_be_fresh[s-too-old]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_signature_timestamp_must_be_fresh[s-too-far-future]` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_signature_timestamp_must_be_fresh[s-recent]` | F4 | PASSED | 0.04 |
| `tests/test_payments_hardening_e2e.py::test_signature_timestamp_must_be_fresh[s-slightly-ahead]` | F4 | PASSED | 0.04 |
| `tests/test_payments_hardening_e2e.py::test_a_non_numeric_timestamp_is_rejected` | F4 | PASSED | 0.03 |
| `tests/test_payments_hardening_e2e.py::test_five_different_payments_in_a_stalled_transaction_window_confirm_exactly_one` | F3, F2 | PASSED | 2.11 |
| `tests/test_payments_hardening_e2e.py::test_booking_race_then_reschedule_then_late_duplicated_payment` | F1, F2, F3, F7, F8 | PASSED | 1.21 |
| `tests/test_payments_hardening_e2e.py::test_approved_payment_for_an_unknown_reservation_is_recorded_as_owed` | F5 | PASSED | 0.07 |
| `tests/test_payments_hardening_e2e.py::test_only_approved_money_for_an_unknown_reservation_is_recorded[pending]` | F5 | PASSED | 0.02 |
| `tests/test_payments_hardening_e2e.py::test_only_approved_money_for_an_unknown_reservation_is_recorded[rejected]` | F5 | PASSED | 0.02 |
| `tests/test_payments_hardening_e2e.py::test_only_approved_money_for_an_unknown_reservation_is_recorded[refunded]` | F5 | PASSED | 0.02 |
| `tests/test_payments_hardening_e2e.py::test_a_stale_approved_snapshot_after_a_refund_changes_nothing` | F22 | PASSED | 0.08 |
| `tests/test_payments_hardening_e2e.py::test_an_older_snapshot_by_date_never_overwrites_a_newer_one` | F3 | PASSED | 0.07 |
| `tests/test_perf_indexes_e2e.py::test_customer_listing_uses_an_index_and_returns_exactly_that_customers_rows` | - | PASSED | 0.20 |
| `tests/test_rate_limit_e2e.py::test_app_refuses_to_start_with_a_placeholder_or_empty_api_key[change-me]` | - | PASSED | 1.41 |
| `tests/test_rate_limit_e2e.py::test_app_refuses_to_start_with_a_placeholder_or_empty_api_key[CHANGE-ME]` | - | PASSED | 1.39 |
| `tests/test_rate_limit_e2e.py::test_app_refuses_to_start_with_a_placeholder_or_empty_api_key[]` | - | PASSED | 1.39 |
| `tests/test_rate_limit_e2e.py::test_app_refuses_to_start_with_a_placeholder_or_empty_api_key[   ]` | - | PASSED | 1.36 |
| `tests/test_rate_limit_e2e.py::test_each_number_has_its_own_message_budget_that_resets_with_the_window` | - | PASSED | 1.11 |
| `tests/test_rate_limit_e2e.py::test_message_gate_is_for_the_assistant_only_and_does_not_charge_anyone_else` | - | PASSED | 0.36 |
| `tests/test_rate_limit_e2e.py::test_a_number_over_its_hold_limit_gets_429_and_no_hold_and_no_mercadopago_call` | - | PASSED | 0.83 |
| `tests/test_rate_limit_e2e.py::test_attempts_that_never_reach_a_hold_do_not_burn_the_budget` | - | PASSED | 0.87 |
| `tests/test_rate_limit_e2e.py::test_message_budget_and_hold_budget_are_independent` | - | PASSED | 0.41 |
| `tests/test_rate_limit_e2e.py::test_a_burst_of_parallel_holds_from_one_number_cannot_exceed_the_limit` | - | PASSED | 0.85 |
| `tests/test_rate_limit_e2e.py::test_the_wait_notice_is_requested_once_per_block_and_per_number` | - | PASSED | 0.81 |
| `tests/test_scaffold_e2e.py::test_health_is_public_and_reports_database_up` | F18 | PASSED | 0.02 |
| `tests/test_scaffold_e2e.py::test_protected_routes_reject_bad_credentials[missing]` | F18 | PASSED | 0.36 |
| `tests/test_scaffold_e2e.py::test_protected_routes_reject_bad_credentials[wrong]` | F18 | PASSED | 0.36 |
| `tests/test_scaffold_e2e.py::test_protected_routes_reject_bad_credentials[empty]` | F18 | PASSED | 0.35 |
| `tests/test_scaffold_e2e.py::test_protected_routes_reject_bad_credentials[wrong-case]` | F18 | PASSED | 0.36 |
| `tests/test_scaffold_e2e.py::test_protected_routes_reject_bad_credentials[wrong-header]` | F18 | PASSED | 0.36 |
| `tests/test_scaffold_e2e.py::test_valid_key_passes_authentication` | F18 | PASSED | 0.01 |
| `tests/test_scaffold_e2e.py::test_webhook_route_is_exempt_from_api_key` | F18 | PASSED | 0.00 |
| `tests/test_scaffold_e2e.py::test_health_reports_503_when_database_goes_away` | F18 | PASSED | 14.73 |
| `tests/test_scaffold_e2e.py::test_migrations_apply_in_order_once_and_a_failing_one_leaves_no_trace` | - | PASSED | 2.09 |
