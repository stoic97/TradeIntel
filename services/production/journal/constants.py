"""The product constants, in one place, each with the argument for it.

PRD 13.4 and 14: these are chosen numbers, not fitted ones. None is derived from any
trader's history, and the kickoff changes any of them by editing one line here.

``ARGUMENTS`` is not decoration. A constant whose reasoning lives only in someone's
memory becomes unchallengeable: nobody can argue with a number whose basis they
cannot read. A test asserts every constant here has an argument long enough to
review.
"""

from __future__ import annotations

from decimal import Decimal

DENSITY_THRESHOLD_TRIPS_PER_DAY = 2
JOURNALS_ON_SURFACE = 5
WTP_DAYS_SINCE_FIRST_UPLOAD = 14
WTP_PRICE_INR = 500
DEFAULT_TRIPS_PER_JOURNAL = 10
NEW_DAY_WITHIN_DAYS = 7

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_ROWS = 50_000
MAX_REQUEST_BYTES = MAX_UPLOAD_BYTES + 1024 * 1024

SIGNUPS_PER_IP_PER_HOUR = 10
LOGIN_FAILURES_PER_ID_PER_HOUR = 20
LOGIN_FAILURES_PER_IP_PER_HOUR = 100
RESET_REQUESTS_PER_IP_PER_HOUR = 10
RESET_EMAILS_PER_ACCOUNT_PER_HOUR = 3
UPLOADS_PER_ACCOUNT_PER_DAY = 20
UPLOADS_REFUSED_AT_DISK_PERCENT = 85

FIXED_DEPOSIT_RATE_PERCENT = Decimal("6.25")
FIXED_DEPOSIT_RATE_READ_ON = "2026-12-03"

ARGUMENTS: dict[str, str] = {
    "DENSITY_THRESHOLD_TRIPS_PER_DAY": (
        "A trading day with one trade on it makes a thin Journal: there is nothing to "
        "compare within the day, and a daily entry would mostly repeat the trade. Two "
        "is the smallest count at which a day holds a comparison. Below it the Journal "
        "groups by trade count instead. The trader's own setting always overrides."
    ),
    "JOURNALS_ON_SURFACE": (
        "A historical upload can generate thirty Journals at once, and thirty entries "
        "on a screen is an archive, not a read. Five is about what fits on a phone "
        "without scrolling past the fold; the rest are one tap away in the catch-up "
        "list, which is where they belong rather than gone."
    ),
    "WTP_DAYS_SINCE_FIRST_UPLOAD": (
        "The willingness-to-pay question must not fire on day one of a backfill, when "
        "the trader has read nothing and used nothing. Fourteen days is long enough "
        "that he has either come back or not -- both of which are answers -- and "
        "short enough to ask while the product is still fresh to him."
    ),
    # Two rules beside the trigger rather than numbers, so no constant above: wtp.py holds them
    # (shows_worst_day_to_date, day_net_sign), and their arguments live here beside it.
    "WTP_SKIPS_WORST_DAY_TO_DATE": (
        "A rule beside the trigger, not a number: the trigger is unchanged, and the question is "
        "never asked on a Journal showing his worst day to date by net -- of his days up to and "
        "including that one, the lowest net, the earlier day on a tie. That Journal is passed "
        "over and the next eligible one he opens asks. Asking a man for money on the page "
        "showing him his worst day is a bad thing to do to him, and recording that it happened "
        "would not stop it. Waiting for a winning day instead would never ask a trader without "
        "one, and losing traders are who Scope is for (the founder's ruling, 5 Dec 2026)."
    ),
    "WTP_STORES_DAY_NET_SIGN": (
        "With each answer the sign of that day's net is stored: 1 won, -1 lost, 0 flat, empty "
        "where none of his trades on the day could be read. Scope states no price yet, so these "
        "answers are the input to setting one, and an answer given on a losing day may not mean "
        "what one given on a winning day does. Kept, the two can be read apart; not kept, the "
        "bias is in the only data there is (the founder's ruling, 5 Dec 2026)."
    ),
    "WTP_PRICE_INR": (
        "A placeholder price, not a decided one. It exists so the question is concrete "
        "rather than abstract: 'would you pay for this' gets a polite yes, 'would you "
        "pay Rs 500 a month' gets a real answer. The number is the kickoff's to set, "
        "and the answer is stored with it so a later change is interpretable."
    ),
    "DEFAULT_TRIPS_PER_JOURNAL": (
        "When a trader's days are too thin for a daily Journal, ten trades is a "
        "stretch of trading he can remember as a stretch -- long enough to hold a "
        "pattern, short enough that the first trade in it is still recent."
    ),
    "NEW_DAY_WITHIN_DAYS": (
        "Arbitrary, and labelled so (the founder's ruling on TICKET-906, 13 Nov 2026). A "
        "day within seven calendar days of today asks its questions straight away; an "
        "older one first asks whether he remembers it, because a trader cannot honestly "
        "answer about a Tuesday eight months ago. Seven is a trading week and its weekend. "
        "It is measured from today, not the export date, so a stale upload only makes the "
        "prompt more careful. Every Yes and No is kept with the day's age, which is how "
        "this number gets checked, and changed if three or fourteen is the right window."
    ),
    "MAX_UPLOAD_BYTES": (
        "Uploads are processed synchronously (ADR 007), so a pathological file would "
        "hold the request open. Ten megabytes is far beyond any tradebook we have "
        "seen -- the largest real history so far is well under one -- and the limit is "
        "stated on the upload page rather than discovered by failing."
    ),
    "MAX_UPLOAD_ROWS": (
        "The row equivalent of the byte cap, since a file can be small and still have "
        "very many rows. Fifty thousand is roughly fifteen times the largest real "
        "history we hold."
    ),
    "MAX_REQUEST_BYTES": (
        "The form parser writes a whole body to temporary files before any route runs, so "
        "the byte cap above can't protect the disk on its own. This is checked first, from "
        "the stated length. The extra megabyte is room for the form around a file at the "
        "byte cap, so that file still gets the byte cap's own sentence."
    ),
    "SIGNUPS_PER_IP_PER_HOUR": (
        "One person needs one account. Ten leaves room for the case that is real here: "
        "Indian mobile networks put many people behind one address, and a link handed round "
        "a room or a family all arrives from it. It stops a script filling the database "
        "with accounts, not a determined person, and it isn't meant to."
    ),
    "LOGIN_FAILURES_PER_ID_PER_HOUR": (
        "Enough for a person who has forgotten a password to try everything they use. It "
        "stops guessing one account from many addresses. A stranger can use it to keep an "
        "owner out for up to an hour, which is the price of the cap, so it is set high: "
        "the founder's call, 6 Nov 2026."
    ),
    "LOGIN_FAILURES_PER_IP_PER_HOUR": (
        "Five times the per-id number, because Indian mobile networks put many people behind "
        "one address. It stops one connection walking through many login ids. Set high: the "
        "founder's call, 6 Nov 2026."
    ),
    "RESET_REQUESTS_PER_IP_PER_HOUR": (
        "Each request may send an email, and Resend's free plan sends 100 a day. A person who "
        "forgot a password asks once or twice; ten an hour from one connection is far past "
        "that and keeps one connection from spending the day's sends or walking through "
        "login ids. The same cap as sign-ups, for the same reason: a phone network shares "
        "one address."
    ),
    "RESET_EMAILS_PER_ACCOUNT_PER_HOUR": (
        "The connection cap stops one connection; many connections could still fill one "
        "person's inbox with reset emails. Someone who forgot a password asks once, perhaps "
        "twice if the first went to spam; three an hour covers that. Past it the page gives "
        "the same answer and sends nothing, so the cap never says whether an account exists."
    ),
    "UPLOADS_PER_ACCOUNT_PER_DAY": (
        "A trader sends a file, gets the wrong report, sends the right one, and perhaps a "
        "newer export and a charges file: about five on a busy day. Twenty is well past "
        "that. At the ten megabyte cap it also limits one account to 200 MB a day, which "
        "the 85 percent disk line can absorb while someone notices."
    ),
    "UPLOADS_REFUSED_AT_DISK_PERCENT": (
        "The droplet's disk is 8.65 GB and was at 58.7 percent on 5 Nov 2026. Eighty-five "
        "leaves more than a gigabyte for what must keep writing after uploads stop: the "
        "database, the logs and a deploy. It refuses long before a write could fail halfway "
        "through, and it costs nothing to raise once the disk is bigger."
    ),
    "FIXED_DEPOSIT_RATE_PERCENT": (
        "Confirmed by Pawan on the ticket, 4 Dec 2026. "
        "Source: State Bank of India, one-year fixed deposit, general public, below ₹3 "
        "crore, effective 15 Dec 2025 (as published, read 3 Dec 2026). A per cent a year, "
        "compounded quarterly as a bank deposit is. Your numbers sets what his trades made "
        "beside what his declared capital would have earned at this rate over the same "
        "dates: the one benchmark every Indian saver knows, on the same money. It is a "
        "published figure read on a date, not fitted to anyone. It changes here when the bank "
        "changes it, with FIXED_DEPOSIT_RATE_READ_ON beside it: the day it was read, which "
        "the page prints after the line. The interest is shown as about a figure: "
        "a benchmark worked from a published rate, not money anyone held."
    ),
}
