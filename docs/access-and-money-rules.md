# Access and money rules

These six rules hold for every route. Each one is held in place by the tests named under it. Change a rule here and in its tests together, never in the code alone.

Rules for routes live in one table, `app/_shared/access.py`. A route that is not in the table is refused, and a test fails.

## 1. People see and change only their own camps, and only the pages their job covers

The server decides this. Hiding a button in the web app is a courtesy, not the protection.

- Managers belong to an organisation and can open every camp in it.
- Volunteers have a job in one camp. The job lists the pages it opens, and ends the day after the camp unless a manager sets another date.

Tests: `test_every_route_has_a_rule_and_every_rule_a_route`, `test_a_route_without_a_rule_is_refused`, `test_the_manager_of_another_camp_is_refused_on_every_camp_route`, `test_staff_without_the_page_are_refused_and_nothing_is_changed`, `test_one_permission_opens_only_its_own_routes`, `test_access_ends_the_day_after_the_camp_unless_a_manager_extends_it`, `test_a_manager_runs_every_camp_in_the_organisation_and_none_outside`

## 2. A camper's record opens only to that camp's staff, or to the camper

A camper proves who they are with their camper code and a one-time code sent to the phone and email on their registration. The code lasts ten minutes, works once, and locks after five wrong tries. It opens one record for two hours.

Tests: `test_strangers_are_refused_on_every_protected_route`, `test_a_camper_opens_only_their_own_record`, `test_a_code_works_once`, `test_a_code_stops_working_after_ten_minutes`, `test_five_wrong_tries_lock_the_code`, `test_the_same_camper_code_in_two_camps_means_the_camp_that_is_still_on`, `test_a_camper_token_lasts_two_hours`, `test_set_up_answers_carry_no_camper_details`

## 3. Campers never change their own payment, arrival or price

Tests: `test_a_camper_cannot_change_payment_arrival_or_price`, `test_a_camper_token_opens_no_staff_route`

## 4. Staff accounts come only from a manager

Nobody can sign themselves up as staff or raise their own access. An organisation always keeps at least one manager.

Tests: `test_nobody_can_sign_themselves_up_as_staff`, `test_nobody_can_change_their_own_access`, `test_only_managers_of_this_organisation_reach_its_team`, `test_the_last_manager_cannot_be_removed_or_demoted`

## 5. Money received is recorded once

One payment makes one ledger entry, for the full amount received. A payment for several campers is shared by what each one owes. Anything above that is extra income, not a second entry.

- To undo a payment, void it. That covers the whole receipt and keeps the record.
- Other ledger entries can be corrected or deleted, always with a reason, and a deleted entry can come back.
- The old version sometimes wrote an overpayment twice. Those entries are listed for a person to check. Nothing changes them automatically.

Tests: `test_share_out`, `test_an_overpayment_is_one_income_row_for_what_was_received`, `test_a_group_with_different_balances_uses_all_the_money`, `test_voiding_undoes_the_whole_receipt_and_keeps_the_rows`, `test_editing_keeps_who_recorded_it_and_what_it_said_before`, `test_a_deleted_entry_needs_a_reason_and_can_come_back`, `test_old_overpayments_are_listed_and_can_be_removed_by_hand`

## 6. A room and an arrival are separate facts

Giving someone a bed does not check them in, and taking the bed away does not undo their arrival. This holds for one camper and for hundreds at once.

Checking in or placing many campers follows the same rules as doing it one at a time. A camp that checks in paid campers only still does, and a room never takes more people than it has beds.

Tests: `test_giving_someone_a_room_does_not_mean_they_arrived`, `test_taking_someone_out_of_a_room_does_not_undo_their_arrival`, `test_a_whole_church_is_checked_in_together_by_the_same_rules`, `test_rooms_are_filled_for_everyone_or_no_one`
