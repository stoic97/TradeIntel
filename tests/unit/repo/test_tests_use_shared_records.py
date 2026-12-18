"""TICKET-1126: a test file gets its app, client and record from the shared helpers.

The same lines -- build an app, a client, sign up, consent, post the demo -- were pasted as a
per-test fixture across the suite, and every new page test copied the nearest one. A record
built once per worker and copied per test lives in ``tests/helpers/worlds.py``; this guard
refuses a new copy of those lines anywhere else.

A file is read as a syntax tree, never as text, and is flagged for any of:

* ``create_app`` -- it calls ``create_app(``;
* ``TestClient`` -- it calls ``TestClient(``;
* ``signup`` -- it signs up by HTTP: ``.post("/signup", ...)``, or a helper that does
  (``sign_up(``, ``consent_signed_in(``);
* ``consent`` -- it consents by HTTP: ``.post("/consent", ...)``;
* ``upload/demo`` -- it posts the demo: ``.post("/upload/demo", ...)``.

ALLOWED is every offender on main the day this landed, as ``file::what``. It may only shrink,
the same rule as test_no_cross_test_imports.py: a new entry fails, and an entry whose code has
gone must be deleted. The tickets that convert the files delete their entries as they go.

PATH_TESTS names the files that test those paths themselves -- sign-up, login, consent,
upload, rate limits -- and so keep the real requests, each with its reason. It is not a
list to add to for convenience.

``tests/helpers/`` is not scanned: it is where the shared lines live.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HELPERS = "tests/helpers/"

APP = "create_app"
CLIENT = "TestClient"
SIGNUP = "signup"
CONSENT = "consent"
DEMO = "upload/demo"

POSTED = {"/signup": SIGNUP, "/consent": CONSENT, "/upload/demo": DEMO}
SIGNUP_HELPERS = frozenset({"sign_up", "consent_signed_in"})

_A_CLIENT = (
    "a client on a copy of a seeded record: worlds.client_from(<record>, engine) "
    "from tests/helpers/worlds.py, or the folder's `client` fixture that calls it"
)
_A_TRADER = (
    "a trader already signed up and consented: worlds.client_from(worlds.TRADER, engine) "
    "from tests/helpers/worlds.py, or upload_client(engine) from tests/helpers/upload.py"
)
USE_INSTEAD = {
    APP: _A_CLIENT,
    CLIENT: _A_CLIENT,
    SIGNUP: _A_TRADER,
    CONSENT: _A_TRADER,
    DEMO: "a named record in RECORDS in tests/helpers/worlds.py, built once per worker, "
    "and worlds.client_from(<that record>, engine) for a copy of it",
}

PATH_TESTS: dict[str, str] = {
    "tests/e2e/test_trader_journey.py": "a trader's whole journey through the real requests, sign-up to Mirror",
    "tests/unit/api/test_consent.py": "the consent ledger, written by the consent route",
    "tests/unit/api/test_consent_reask.py": "the consent route asking again on a new text",
    "tests/unit/api/test_demo_upload.py": "the /upload/demo route itself",
    "tests/unit/api/test_door.py": "the sign-up form and the sign-in page",
    "tests/unit/api/test_identity.py": "sign-up, password, login session and CSRF",
    "tests/unit/api/test_open_sign_up.py": "the open sign-up door and what stays shut behind it",
    "tests/unit/api/test_rate_limits.py": "the sign-up and upload caps, met by real requests",
    "tests/unit/api/test_request_logging.py": "the log a real sign-up, upload and Mirror leaves, with every request counted and no private word in it",
    "tests/unit/api/test_session_bound_to_account.py": "a login session bound to one account",
    "tests/unit/api/test_sign_in_on_a_phone.py": "sign-up and sign-in reading a login id typed with spaces around it, from a phone",
    "tests/unit/api/test_upload.py": "the upload route and import review",
    "tests/unit/api/test_upload_groww.py": "the upload route reading a Groww workbook",
    "tests/unit/test_test_setup.py": "pins that a copied record equals what the real requests build, so builds both",
}

ALLOWED = frozenset(
    {
        "tests/unit/api/figure_pages.py::TestClient",
        "tests/unit/api/figure_pages.py::consent",
        "tests/unit/api/figure_pages.py::signup",
        "tests/unit/api/figure_pages.py::upload/demo",
        "tests/unit/api/test_add_charges.py::TestClient",
        "tests/unit/api/test_add_charges.py::create_app",
        "tests/unit/api/test_add_charges.py::signup",
        "tests/unit/api/test_admin_health.py::TestClient",
        "tests/unit/api/test_admin_health.py::create_app",
        "tests/unit/api/test_admin_health.py::signup",
        "tests/unit/api/test_admin_page.py::TestClient",
        "tests/unit/api/test_admin_page.py::create_app",
        "tests/unit/api/test_admin_page.py::signup",
        "tests/unit/api/test_admin_trader_page.py::create_app",
        "tests/unit/api/test_after_close_phone_list.py::TestClient",
        "tests/unit/api/test_after_close_phone_list.py::create_app",
        "tests/unit/api/test_after_close_phone_list.py::upload/demo",
        "tests/unit/api/test_app_skeleton.py::TestClient",
        "tests/unit/api/test_app_skeleton.py::create_app",
        "tests/unit/api/test_back_in_too_few_everywhere.py::TestClient",
        "tests/unit/api/test_back_in_too_few_everywhere.py::create_app",
        "tests/unit/api/test_back_in_too_few_everywhere.py::upload/demo",
        "tests/unit/api/test_budget.py::TestClient",
        "tests/unit/api/test_budget.py::create_app",
        "tests/unit/api/test_calendar_desktop.py::TestClient",
        "tests/unit/api/test_calendar_desktop.py::create_app",
        "tests/unit/api/test_calendar_desktop.py::signup",
        "tests/unit/api/test_calendar_desktop.py::upload/demo",
        "tests/unit/api/test_calendar_same_day.py::TestClient",
        "tests/unit/api/test_calendar_same_day.py::create_app",
        "tests/unit/api/test_calendar_same_day.py::signup",
        "tests/unit/api/test_calendar_same_day.py::upload/demo",
        "tests/unit/api/test_challenge.py::TestClient",
        "tests/unit/api/test_challenge.py::create_app",
        "tests/unit/api/test_challenge.py::signup",
        "tests/unit/api/test_challenge.py::upload/demo",
        "tests/unit/api/test_challenge_calendar.py::TestClient",
        "tests/unit/api/test_challenge_calendar.py::create_app",
        "tests/unit/api/test_challenge_calendar.py::signup",
        "tests/unit/api/test_challenge_calendar.py::upload/demo",
        "tests/unit/api/test_challenge_exchange_stored.py::TestClient",
        "tests/unit/api/test_challenge_exchange_stored.py::create_app",
        "tests/unit/api/test_challenge_exchange_stored.py::signup",
        "tests/unit/api/test_challenge_link_and_stop.py::TestClient",
        "tests/unit/api/test_challenge_link_and_stop.py::create_app",
        "tests/unit/api/test_challenge_link_and_stop.py::signup",
        "tests/unit/api/test_challenge_link_and_stop.py::upload/demo",
        "tests/unit/api/test_challenge_share_address.py::TestClient",
        "tests/unit/api/test_challenge_share_address.py::create_app",
        "tests/unit/api/test_challenge_share_address.py::signup",
        "tests/unit/api/test_challenge_share_address.py::upload/demo",
        "tests/unit/api/test_chapter_two_lead_and_next.py::TestClient",
        "tests/unit/api/test_chapter_two_lead_and_next.py::create_app",
        "tests/unit/api/test_chapter_two_lead_and_next.py::signup",
        "tests/unit/api/test_charts_toolkit.py::TestClient",
        "tests/unit/api/test_charts_toolkit.py::create_app",
        "tests/unit/api/test_charts_toolkit.py::signup",
        "tests/unit/api/test_charts_toolkit.py::upload/demo",
        "tests/unit/api/test_combined_record.py::TestClient",
        "tests/unit/api/test_combined_record.py::create_app",
        "tests/unit/api/test_combined_record.py::signup",
        "tests/unit/api/test_confirmed_duplicates.py::TestClient",
        "tests/unit/api/test_confirmed_duplicates.py::create_app",
        "tests/unit/api/test_confirmed_duplicates.py::signup",
        "tests/unit/api/test_d9_wording_merged.py::TestClient",
        "tests/unit/api/test_d9_wording_merged.py::create_app",
        "tests/unit/api/test_d9_wording_merged.py::upload/demo",
        "tests/unit/api/test_dates_read_one_way.py::TestClient",
        "tests/unit/api/test_dates_read_one_way.py::consent",
        "tests/unit/api/test_dates_read_one_way.py::create_app",
        "tests/unit/api/test_dates_read_one_way.py::signup",
        "tests/unit/api/test_dates_read_one_way.py::upload/demo",
        "tests/unit/api/test_dates_with_year.py::TestClient",
        "tests/unit/api/test_dates_with_year.py::create_app",
        "tests/unit/api/test_dates_with_year.py::signup",
        "tests/unit/api/test_day_page_rest.py::TestClient",
        "tests/unit/api/test_day_page_rest.py::create_app",
        "tests/unit/api/test_day_page_rest.py::signup",
        "tests/unit/api/test_day_page_rest.py::upload/demo",
        "tests/unit/api/test_day_page_settled.py::TestClient",
        "tests/unit/api/test_day_page_settled.py::create_app",
        "tests/unit/api/test_day_page_settled.py::signup",
        "tests/unit/api/test_day_page_settled.py::upload/demo",
        "tests/unit/api/test_day_page_worst_days_proven.py::TestClient",
        "tests/unit/api/test_day_page_worst_days_proven.py::create_app",
        "tests/unit/api/test_day_page_worst_days_proven.py::signup",
        "tests/unit/api/test_day_page_worst_days_proven.py::upload/demo",
        "tests/unit/api/test_days_replay.py::TestClient",
        "tests/unit/api/test_days_replay.py::create_app",
        "tests/unit/api/test_days_replay.py::signup",
        "tests/unit/api/test_days_replay.py::upload/demo",
        "tests/unit/api/test_deletion_page.py::TestClient",
        "tests/unit/api/test_deletion_page.py::create_app",
        "tests/unit/api/test_demo_then_read_fact.py::TestClient",
        "tests/unit/api/test_demo_then_read_fact.py::create_app",
        "tests/unit/api/test_demo_then_read_fact.py::signup",
        "tests/unit/api/test_demo_then_read_fact.py::upload/demo",
        "tests/unit/api/test_dial_minis.py::TestClient",
        "tests/unit/api/test_dial_minis.py::create_app",
        "tests/unit/api/test_dial_minis.py::upload/demo",
        "tests/unit/api/test_dial_reading_ring.py::TestClient",
        "tests/unit/api/test_dial_reading_ring.py::create_app",
        "tests/unit/api/test_dial_reading_ring.py::upload/demo",
        "tests/unit/api/test_dial_references.py::TestClient",
        "tests/unit/api/test_dial_references.py::create_app",
        "tests/unit/api/test_dial_references.py::upload/demo",
        "tests/unit/api/test_dial_states_facts.py::TestClient",
        "tests/unit/api/test_dial_states_facts.py::create_app",
        "tests/unit/api/test_dial_states_facts.py::upload/demo",
        "tests/unit/api/test_display_and_links.py::TestClient",
        "tests/unit/api/test_display_and_links.py::create_app",
        "tests/unit/api/test_display_and_links.py::upload/demo",
        "tests/unit/api/test_eligibility_page.py::TestClient",
        "tests/unit/api/test_eligibility_page.py::create_app",
        "tests/unit/api/test_execution_follow_ups.py::TestClient",
        "tests/unit/api/test_execution_follow_ups.py::create_app",
        "tests/unit/api/test_execution_follow_ups.py::signup",
        "tests/unit/api/test_execution_follow_ups.py::upload/demo",
        "tests/unit/api/test_fact_pages_phone_390.py::TestClient",
        "tests/unit/api/test_fact_pages_phone_390.py::create_app",
        "tests/unit/api/test_fact_pages_phone_390.py::signup",
        "tests/unit/api/test_fact_pages_phone_390.py::upload/demo",
        "tests/unit/api/test_factor_map.py::TestClient",
        "tests/unit/api/test_factor_map.py::create_app",
        "tests/unit/api/test_figures_agree.py::TestClient",
        "tests/unit/api/test_figures_agree.py::create_app",
        "tests/unit/api/test_figures_agree.py::signup",
        "tests/unit/api/test_figures_agree.py::upload/demo",
        "tests/unit/api/test_filter_states_and_folds.py::TestClient",
        "tests/unit/api/test_filter_states_and_folds.py::create_app",
        "tests/unit/api/test_filter_states_and_folds.py::signup",
        "tests/unit/api/test_filter_states_and_folds.py::upload/demo",
        "tests/unit/api/test_held_apart_one_date.py::TestClient",
        "tests/unit/api/test_held_apart_one_date.py::create_app",
        "tests/unit/api/test_held_apart_one_date.py::signup",
        "tests/unit/api/test_held_apart_one_date.py::upload/demo",
        "tests/unit/api/test_home.py::TestClient",
        "tests/unit/api/test_home.py::create_app",
        "tests/unit/api/test_home_card_read.py::TestClient",
        "tests/unit/api/test_home_card_read.py::create_app",
        "tests/unit/api/test_home_card_read.py::signup",
        "tests/unit/api/test_home_card_read.py::upload/demo",
        "tests/unit/api/test_home_link.py::TestClient",
        "tests/unit/api/test_home_link.py::create_app",
        "tests/unit/api/test_home_link.py::signup",
        "tests/unit/api/test_home_link.py::upload/demo",
        "tests/unit/api/test_honest_pages.py::TestClient",
        "tests/unit/api/test_honest_pages.py::create_app",
        "tests/unit/api/test_honest_pages.py::upload/demo",
        "tests/unit/api/test_how_you_traded_pages.py::TestClient",
        "tests/unit/api/test_how_you_traded_pages.py::create_app",
        "tests/unit/api/test_how_you_traded_pages.py::upload/demo",
        "tests/unit/api/test_journal_calendar_906.py::TestClient",
        "tests/unit/api/test_journal_calendar_906.py::create_app",
        "tests/unit/api/test_journal_calendar_906.py::signup",
        "tests/unit/api/test_journal_day_answers_915.py::TestClient",
        "tests/unit/api/test_journal_day_answers_915.py::create_app",
        "tests/unit/api/test_journal_one_import.py::TestClient",
        "tests/unit/api/test_journal_one_import.py::create_app",
        "tests/unit/api/test_journal_one_import.py::signup",
        "tests/unit/api/test_journals.py::TestClient",
        "tests/unit/api/test_journals.py::create_app",
        "tests/unit/api/test_journals_worth_writing.py::TestClient",
        "tests/unit/api/test_journals_worth_writing.py::create_app",
        "tests/unit/api/test_journals_worth_writing.py::signup",
        "tests/unit/api/test_labels_on_pages.py::TestClient",
        "tests/unit/api/test_labels_on_pages.py::create_app",
        "tests/unit/api/test_labels_on_pages.py::signup",
        "tests/unit/api/test_labels_on_pages.py::upload/demo",
        "tests/unit/api/test_landing_period.py::TestClient",
        "tests/unit/api/test_landing_period.py::create_app",
        "tests/unit/api/test_landing_period.py::signup",
        "tests/unit/api/test_landing_period.py::upload/demo",
        "tests/unit/api/test_lead_with_the_sting.py::TestClient",
        "tests/unit/api/test_lead_with_the_sting.py::create_app",
        "tests/unit/api/test_lead_with_the_sting.py::signup",
        "tests/unit/api/test_lead_with_the_sting.py::upload/demo",
        "tests/unit/api/test_lead_with_the_sting_gate.py::TestClient",
        "tests/unit/api/test_lead_with_the_sting_gate.py::create_app",
        "tests/unit/api/test_lead_with_the_sting_gate.py::signup",
        "tests/unit/api/test_lead_with_the_sting_gate.py::upload/demo",
        "tests/unit/api/test_lead_with_the_sting_headline.py::TestClient",
        "tests/unit/api/test_lead_with_the_sting_headline.py::create_app",
        "tests/unit/api/test_lead_with_the_sting_headline.py::signup",
        "tests/unit/api/test_lot_unit_not_a_500.py::TestClient",
        "tests/unit/api/test_market_chart.py::TestClient",
        "tests/unit/api/test_market_chart.py::create_app",
        "tests/unit/api/test_money_pages.py::TestClient",
        "tests/unit/api/test_money_pages.py::create_app",
        "tests/unit/api/test_money_pages.py::upload/demo",
        "tests/unit/api/test_numbers_day_links.py::TestClient",
        "tests/unit/api/test_numbers_day_links.py::create_app",
        "tests/unit/api/test_numbers_day_links.py::signup",
        "tests/unit/api/test_numbers_day_links.py::upload/demo",
        "tests/unit/api/test_numbers_expiry_section.py::TestClient",
        "tests/unit/api/test_numbers_expiry_section.py::create_app",
        "tests/unit/api/test_numbers_expiry_section.py::signup",
        "tests/unit/api/test_numbers_expiry_section.py::upload/demo",
        "tests/unit/api/test_numbers_fixed_deposit.py::upload/demo",
        "tests/unit/api/test_one_trade_one_figure.py::TestClient",
        "tests/unit/api/test_one_trade_one_figure.py::create_app",
        "tests/unit/api/test_one_trade_one_figure.py::signup",
        "tests/unit/api/test_one_trade_one_figure.py::upload/demo",
        "tests/unit/api/test_one_usual_one_net.py::TestClient",
        "tests/unit/api/test_one_usual_one_net.py::create_app",
        "tests/unit/api/test_one_usual_one_net.py::signup",
        "tests/unit/api/test_one_usual_one_net.py::upload/demo",
        "tests/unit/api/test_one_usual_size_every_page.py::TestClient",
        "tests/unit/api/test_one_usual_size_every_page.py::create_app",
        "tests/unit/api/test_one_usual_size_every_page.py::signup",
        "tests/unit/api/test_page_structure.py::TestClient",
        "tests/unit/api/test_page_structure.py::create_app",
        "tests/unit/api/test_page_structure.py::signup",
        "tests/unit/api/test_page_structure.py::upload/demo",
        "tests/unit/api/test_parts_add_up.py::TestClient",
        "tests/unit/api/test_parts_add_up.py::create_app",
        "tests/unit/api/test_parts_add_up.py::signup",
        "tests/unit/api/test_parts_add_up.py::upload/demo",
        "tests/unit/api/test_phone_360_fits.py::TestClient",
        "tests/unit/api/test_phone_360_fits.py::create_app",
        "tests/unit/api/test_phone_360_fits.py::signup",
        "tests/unit/api/test_phone_360_fits.py::upload/demo",
        "tests/unit/api/test_phone_dial_list.py::TestClient",
        "tests/unit/api/test_phone_dial_list.py::create_app",
        "tests/unit/api/test_phone_dial_list.py::upload/demo",
        "tests/unit/api/test_phone_dial_room.py::TestClient",
        "tests/unit/api/test_phone_dial_room.py::create_app",
        "tests/unit/api/test_phone_dial_room.py::upload/demo",
        "tests/unit/api/test_pnl_calendar.py::TestClient",
        "tests/unit/api/test_pnl_calendar.py::create_app",
        "tests/unit/api/test_pnl_calendar.py::signup",
        "tests/unit/api/test_pnl_calendar.py::upload/demo",
        "tests/unit/api/test_public_card_from_the_stored_row.py::TestClient",
        "tests/unit/api/test_public_card_from_the_stored_row.py::create_app",
        "tests/unit/api/test_public_card_from_the_stored_row.py::signup",
        "tests/unit/api/test_public_card_shows_nothing_of_the_file.py::TestClient",
        "tests/unit/api/test_public_card_shows_nothing_of_the_file.py::create_app",
        "tests/unit/api/test_public_card_shows_nothing_of_the_file.py::signup",
        "tests/unit/api/test_read_again.py::TestClient",
        "tests/unit/api/test_read_again.py::signup",
        "tests/unit/api/test_read_again.py::upload/demo",
        "tests/unit/api/test_report_filter.py::TestClient",
        "tests/unit/api/test_report_filter.py::create_app",
        "tests/unit/api/test_reveal_lockup_on_white_bar.py::upload/demo",
        "tests/unit/api/test_rules_pages.py::TestClient",
        "tests/unit/api/test_rules_pages.py::create_app",
        "tests/unit/api/test_same_day_sentence_scope.py::TestClient",
        "tests/unit/api/test_same_day_sentence_scope.py::create_app",
        "tests/unit/api/test_same_day_sentence_scope.py::signup",
        "tests/unit/api/test_same_day_sentence_scope.py::upload/demo",
        "tests/unit/api/test_sample.py::TestClient",
        "tests/unit/api/test_sample.py::create_app",
        "tests/unit/api/test_sample.py::signup",
        "tests/unit/api/test_sample_file_words.py::TestClient",
        "tests/unit/api/test_sample_file_words.py::create_app",
        "tests/unit/api/test_shape_links_exact.py::TestClient",
        "tests/unit/api/test_shape_links_exact.py::create_app",
        "tests/unit/api/test_shape_links_exact.py::signup",
        "tests/unit/api/test_shape_links_exact.py::upload/demo",
        "tests/unit/api/test_shape_of_your_days.py::TestClient",
        "tests/unit/api/test_shape_of_your_days.py::create_app",
        "tests/unit/api/test_shape_of_your_days.py::signup",
        "tests/unit/api/test_shape_of_your_days.py::upload/demo",
        "tests/unit/api/test_short_record_trading_days.py::TestClient",
        "tests/unit/api/test_short_record_trading_days.py::create_app",
        "tests/unit/api/test_short_record_trading_days.py::signup",
        "tests/unit/api/test_short_record_trading_days.py::upload/demo",
        "tests/unit/api/test_sign_in_page.py::TestClient",
        "tests/unit/api/test_sign_in_page.py::create_app",
        "tests/unit/api/test_signed_figures_and_book_names_349.py::TestClient",
        "tests/unit/api/test_signed_figures_and_book_names_349.py::create_app",
        "tests/unit/api/test_signed_figures_and_book_names_349.py::signup",
        "tests/unit/api/test_signed_figures_and_book_names_349.py::upload/demo",
        "tests/unit/api/test_static_assets_versioned.py::TestClient",
        "tests/unit/api/test_static_assets_versioned.py::create_app",
        "tests/unit/api/test_static_assets_versioned.py::upload/demo",
        "tests/unit/api/test_three_pages_have_a_way_out.py::TestClient",
        "tests/unit/api/test_three_pages_have_a_way_out.py::consent",
        "tests/unit/api/test_three_pages_have_a_way_out.py::create_app",
        "tests/unit/api/test_three_pages_have_a_way_out.py::signup",
        "tests/unit/api/test_three_pages_have_a_way_out.py::upload/demo",
        "tests/unit/api/test_trade_rows.py::TestClient",
        "tests/unit/api/test_trade_rows.py::create_app",
        "tests/unit/api/test_trading_days_one_count.py::TestClient",
        "tests/unit/api/test_trading_days_one_count.py::create_app",
        "tests/unit/api/test_trading_days_one_count.py::signup",
        "tests/unit/api/test_trading_days_one_count.py::upload/demo",
        "tests/unit/api/test_way_in_and_out.py::TestClient",
        "tests/unit/api/test_way_in_and_out.py::create_app",
        "tests/unit/api/test_way_in_and_out.py::upload/demo",
        "tests/unit/api/test_when_you_trade.py::TestClient",
        "tests/unit/api/test_when_you_trade.py::create_app",
        "tests/unit/api/test_when_you_trade.py::signup",
        "tests/unit/api/test_when_you_trade.py::upload/demo",
        "tests/unit/api/test_wins_gap.py::TestClient",
        "tests/unit/api/test_wins_gap.py::create_app",
        "tests/unit/api/test_wins_gap.py::signup",
        "tests/unit/api/test_wins_gap.py::upload/demo",
        "tests/unit/api/test_worst_books_phone.py::TestClient",
        "tests/unit/api/test_worst_books_phone.py::create_app",
        "tests/unit/api/test_worst_books_phone.py::signup",
        "tests/unit/api/test_worst_books_phone.py::upload/demo",
        "tests/unit/api/test_worst_books_same_day.py::TestClient",
        "tests/unit/api/test_worst_books_same_day.py::create_app",
        "tests/unit/api/test_worst_books_same_day.py::signup",
        "tests/unit/api/test_worst_books_same_day.py::upload/demo",
        "tests/unit/api/test_worst_days_run_sentences_shown_on_the_list.py::TestClient",
        "tests/unit/api/test_worst_days_run_sentences_shown_on_the_list.py::create_app",
        "tests/unit/api/test_worst_days_run_sentences_shown_on_the_list.py::signup",
        "tests/unit/api/test_worst_days_run_sentences_shown_on_the_list.py::upload/demo",
        "tests/unit/api/test_worst_days_what_they_share.py::TestClient",
        "tests/unit/api/test_worst_days_what_they_share.py::create_app",
        "tests/unit/api/test_worst_days_what_they_share.py::signup",
        "tests/unit/api/test_your_numbers.py::TestClient",
        "tests/unit/api/test_your_numbers.py::create_app",
        "tests/unit/api/test_your_numbers.py::signup",
        "tests/unit/api/test_your_numbers.py::upload/demo",
        "tests/unit/api/test_your_process.py::TestClient",
        "tests/unit/api/test_your_process.py::create_app",
        "tests/unit/api/test_your_process.py::signup",
        "tests/unit/api/test_your_process.py::upload/demo",
        "tests/unit/charges/test_brokerage_preset.py::upload/demo",
        "tests/unit/journal/test_held_in_summary.py::TestClient",
        "tests/unit/journal/test_held_in_summary.py::create_app",
        "tests/unit/journal/test_held_in_summary.py::signup",
        "tests/unit/mirror/conftest.py::TestClient",
        "tests/unit/mirror/conftest.py::create_app",
        "tests/unit/mirror/test_dwell.py::TestClient",
        "tests/unit/mirror/test_dwell.py::create_app",
        "tests/unit/mirror/test_home_leads_with_the_verdict.py::TestClient",
        "tests/unit/mirror/test_home_leads_with_the_verdict.py::create_app",
        "tests/unit/mirror/test_home_leads_with_the_verdict.py::signup",
        "tests/unit/mirror/test_home_signed_in.py::TestClient",
        "tests/unit/mirror/test_home_signed_in.py::create_app",
        "tests/unit/mirror/test_how_you_got_here.py::TestClient",
        "tests/unit/mirror/test_how_you_got_here.py::create_app",
        "tests/unit/mirror/test_how_you_got_here.py::signup",
        "tests/unit/mirror/test_how_you_got_here.py::upload/demo",
        "tests/unit/mirror/test_page.py::TestClient",
        "tests/unit/mirror/test_page.py::create_app",
        "tests/unit/mirror/test_report_spine.py::TestClient",
        "tests/unit/mirror/test_report_spine.py::create_app",
        "tests/unit/mirror/test_report_spine.py::signup",
        "tests/unit/mirror/test_report_spine.py::upload/demo",
        "tests/unit/mirror/test_run_sentence_names_its_span.py::TestClient",
        "tests/unit/mirror/test_run_sentence_names_its_span.py::create_app",
        "tests/unit/mirror/test_scope_home_read.py::TestClient",
        "tests/unit/mirror/test_scope_home_read.py::create_app",
        "tests/unit/mirror/test_scope_routes.py::TestClient",
        "tests/unit/mirror/test_scope_routes.py::create_app",
        "tests/unit/mirror/test_trades_past_number.py::TestClient",
        "tests/unit/mirror/test_trades_past_number.py::create_app",
        "tests/unit/mirror/test_trades_past_number.py::signup",
    }
)


def _called_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _route(call: ast.Call) -> str | None:
    """The path a ``.post(...)`` call names, when it is written in the call."""
    node = (
        call.args[0]
        if call.args
        else next((k.value for k in call.keywords if k.arg == "url"), None)
    )
    if isinstance(node, ast.JoinedStr) and node.values:
        node = node.values[0]
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.split("?", 1)[0]
    return None


def offences(path: Path, root: Path) -> set[str]:
    """Every pattern ``path`` holds, as file::what."""
    rel = path.relative_to(root).as_posix()
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
        if not isinstance(node, ast.Call):
            continue
        name = _called_name(node.func)
        if name in (APP, CLIENT):
            found.add(f"{rel}::{name}")
        elif name in SIGNUP_HELPERS:
            found.add(f"{rel}::{SIGNUP}")
        elif name == "post" and isinstance(node.func, ast.Attribute):
            what = POSTED.get(_route(node) or "")
            if what:
                found.add(f"{rel}::{what}")
    return found


def scan(root: Path) -> set[str]:
    found: set[str] = set()
    for path in sorted((root / "tests").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith(HELPERS) or rel in PATH_TESTS:
            continue
        found |= offences(path, root)
    return found


def explain(entries: list[str]) -> str:
    return "\n".join(
        f"{entry}  -- use instead: {USE_INSTEAD[entry.rsplit('::', 1)[1]]}" for entry in entries
    )


def test_no_new_test_builds_its_own_app_or_record():
    new = sorted(scan(ROOT) - ALLOWED)
    assert not new, (
        "a test file builds its own app, client or record; take a copy from the shared "
        "helpers instead (tests/helpers/__init__.py says where):\n" + explain(new)
    )


def test_allow_list_only_shrinks():
    gone = sorted(ALLOWED - scan(ROOT))
    assert not gone, "this code has gone; delete these from ALLOWED:\n" + "\n".join(gone)


def test_path_tests_are_named_with_a_reason():
    missing = sorted(f for f in PATH_TESTS if not (ROOT / f).is_file())
    assert not missing, "these files are gone; delete them from PATH_TESTS:\n" + "\n".join(missing)
    assert all(reason.strip() for reason in PATH_TESTS.values())
    assert not [e for e in ALLOWED if e.split("::", 1)[0] in PATH_TESTS]


def test_where_a_page_test_gets_its_record_is_written_down():
    for doc in ("tests/helpers/__init__.py", "README.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert "tests/helpers/worlds.py" in text, doc
        assert "worlds.client_from" in text, doc
        assert "test_tests_use_shared_records.py" in text, doc


def test_every_pattern_names_a_helper():
    assert set(USE_INSTEAD) == {APP, CLIENT, SIGNUP, CONSENT, DEMO}
    assert all("tests/helpers/worlds.py" in text for text in USE_INSTEAD.values())


PLANTED = {
    "test_builds_an_app.py": (
        (
            "from services.production.api import app as app_module\n"
            "def test_page():\n"
            "    app = app_module.create_app()\n"
        ),
        APP,
    ),
    "test_builds_a_client.py": (
        (
            "from fastapi.testclient import TestClient\n"
            "def client(app):\n"
            "    return TestClient(app)\n"
        ),
        CLIENT,
    ),
    "test_signs_up.py": (
        (
            "def test_page(client):\n"
            "    client.post(\n"
            "        '/signup', data={'login_id': 'made-up'})\n"
        ),
        SIGNUP,
    ),
    "test_signs_up_by_helper.py": (
        (
            "from tests.helpers.upload import sign_up\n"
            "def test_page(client, engine):\n"
            "    sign_up(client, engine, 'U-1', 'made-up')\n"
        ),
        SIGNUP,
    ),
    "test_consents.py": (
        (
            "def test_page(client):\n"
            "    client.post(url=f'/consent?next=/', data={'diagnosis': 'yes'})\n"
        ),
        CONSENT,
    ),
    "test_posts_the_demo.py": (
        (
            "def test_page(c, token):\n"
            "    c.post('/upload/demo', data={'csrf_token': token}, follow_redirects=False)\n"
        ),
        DEMO,
    ),
}


def test_guard_names_each_planted_pattern_and_its_helper(tmp_path):
    folder = tmp_path / "tests" / "unit" / "made_up"
    folder.mkdir(parents=True)
    for name, (source, _) in PLANTED.items():
        (folder / name).write_text(source, encoding="utf-8")
    shared = tmp_path / "tests" / "helpers" / "shared.py"
    shared.parent.mkdir(parents=True)
    shared.write_text(
        "from fastapi.testclient import TestClient\nTestClient(None)\n", encoding="utf-8"
    )

    found = scan(tmp_path)

    expected = {f"tests/unit/made_up/{name}::{what}" for name, (_, what) in PLANTED.items()}
    assert found == expected
    message = explain(sorted(found))
    for name, (_, what) in PLANTED.items():
        line = next(x for x in message.splitlines() if x.startswith(f"tests/unit/made_up/{name}"))
        assert "tests/helpers/worlds.py" in line, line
        assert USE_INSTEAD[what] in line, line


def test_plain_text_is_not_read_as_code(tmp_path):
    source = tmp_path / "tests" / "unit" / "made_up" / "test_words.py"
    source.parent.mkdir(parents=True)
    source.write_text(
        '"""Never call create_app( or TestClient( here; never post "/upload/demo"."""\n'
        "# client.post('/signup')\n"
        "ROUTE = '/consent'\n"
        "def test_page(client):\n"
        "    client.get('/upload/demo')\n"
        "    client.post('/upload')\n",
        encoding="utf-8",
    )
    assert scan(tmp_path) == set()
