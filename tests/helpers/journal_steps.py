"""A Journal day's taps, answered as a trader answers them (TICKET-1390's page, one step at a time).

Shared so a test that needs a day he has looked back at gets there by the page's own forms.
"""

from __future__ import annotations

import re


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def step_form(html: str) -> tuple[str, dict[str, str]] | None:
    """The one step's form: its action and what its first chip posts, or None once the day
    has no step left to ask."""
    found = re.search(r'<section class="card jx-step"[^>]*>(.*?)</section>', _main(html), re.S)
    if not found:
        return None
    form = re.search(r'<form[^>]*action="([^"]+)"[^>]*>(.*?)</form>', found.group(1), re.S)
    if not form:
        return None
    data = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form.group(2)))
    name, value = re.search(r'<button[^>]*name="([^"]+)" value="([^"]+)"', form.group(2)).groups()
    data[name] = value
    return form.group(1), data


def answer(client, journal_id: int, taps: int | None = None) -> int:
    """Tap the first answer of each step, ``taps`` of them or until the day opens; how many."""
    done = 0
    while taps is None or done < taps:
        form = step_form(client.get(f"/journals/{journal_id}").text)
        if form is None:
            return done
        action, data = form
        assert client.post(action, data=data, follow_redirects=False).status_code == 303
        done += 1
        assert done <= 8, "the day never opened"
    return done


def steps_on_the_page(client, journal_id: int) -> int:
    """The "{i} of {n}" the day's page shows: n, its own count of taps; 0 when none is asked."""
    found = re.search(
        r'class="jx-step__top">.*?<span class="num">[^<]*</span> of <span class="num">([^<]+)</span>',
        client.get(f"/journals/{journal_id}").text,
        re.S,
    )
    return int(found.group(1)) if found else 0
