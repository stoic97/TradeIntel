"""A figure is a value and its noun, on every page a trader reads.

Two checks hold it, because each misses what the other catches. Reading the templates finds a
filter written without a figure on a page no scene reaches. Rendering finds a number that went
straight onto a page with no filter at all. All of it runs on made-up files.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from jinja2 import nodes

from services.production.api.app import TEMPLATES
from services.production.api.figures import Figure, NoNoun
from tests.helpers.figures import KIT_SHA
from tests.helpers.rendered_site import CLOSE, OPEN, Page, marked

TEMPLATE_ROOT = Path("services/production/api/templates")
FORMATS = {
    "count",
    "rupees",
    "rupees_on_a_trade",
    "minutes",
    "hold",
    "price",
    "lots",
    "signed_percent",
}


def trader_facing() -> list[Path]:
    return sorted(p for p in TEMPLATE_ROOT.rglob("*.html") if not p.name.startswith("admin"))


# ---------- The type ----------


def test_a_figure_holds_its_value_its_noun_and_what_it_is_of():
    figure = Figure(8, "trades", of="your busiest day")
    assert (figure.value, figure.noun, figure.of) == (8, "trades", "your busiest day")


def test_what_it_is_of_is_optional():
    assert Figure(8, "trades").of is None


@pytest.mark.parametrize("noun", ["", "   ", "\n", None, 3])
def test_a_figure_with_no_noun_cannot_be_made(noun):
    with pytest.raises(NoNoun):
        Figure(3, noun)


def test_a_figure_with_its_noun_left_out_cannot_be_made():
    with pytest.raises(TypeError):
        Figure(3)


def test_a_page_with_a_nounless_figure_fails_rather_than_draws():
    template = TEMPLATES.env.from_string('{{ Figure(3, "")|count }}')
    with pytest.raises(NoNoun):
        template.render()


def test_a_figure_cannot_be_changed_once_made():
    with pytest.raises(AttributeError):
        Figure(3, "trades").noun = ""


@pytest.mark.parametrize(
    ("source", "plain"),
    [
        ("{{ Figure(1234567, 'rows')|count }}", "{{ 1234567|count }}"),
        ("{{ Figure(-1500, 'rupees')|rupees }}", "{{ -1500|rupees }}"),
        ("{{ Figure(1500, 'rupees')|rupees(signed=false) }}", "{{ 1500|rupees(signed=false) }}"),
        ("{{ Figure(-1500, 'rupees')|rupees_on_a_trade }}", "{{ -1500|rupees_on_a_trade }}"),
        ("{{ Figure(600, 'seconds')|minutes }}", "{{ 600|minutes }}"),
        ("{{ Figure(90000, 'seconds')|hold }}", "{{ 90000|hold }}"),
        ("{{ Figure(2345.5, 'rupees')|price }}", "{{ 2345.5|price }}"),
        ("{{ Figure(1.67, 'lots')|lots }}", "{{ 1.67|lots }}"),
        ("{{ Figure(-4.5, 'percent')|signed_percent }}", "{{ -4.5|signed_percent }}"),
        ("{{ Figure(8, 'trades') }}", "{{ 8 }}"),
        ("{{ Figure(xs|length, 'trades') }}", "{{ xs|length }}"),
    ],
)
def test_a_figure_writes_exactly_what_its_plain_value_writes(source, plain):
    env = TEMPLATES.env
    assert env.from_string(source).render(xs=[1, 2]) == env.from_string(plain).render(xs=[1, 2])


# ---------- Reading the templates ----------


def _figures_in(call: nodes.Call) -> bool:
    if not (isinstance(call.node, nodes.Name) and call.node.name == "Figure"):
        return False
    if len(call.args) < 2:
        return False
    noun = call.args[1]  # a noun worked out on the page is checked by the type when it is made
    return not isinstance(noun, nodes.Const) or (
        isinstance(noun.value, str) and bool(noun.value.strip())
    )


def _unwrapped(tree) -> list[str]:
    """Every number-writing filter not given a Figure, and every bare length or literal shown."""
    found = []
    for fil in tree.find_all(nodes.Filter):
        if fil.name in FORMATS and not (isinstance(fil.node, nodes.Call) and _figures_in(fil.node)):
            found.append(f"line {fil.lineno}: |{fil.name}")
    for output in tree.find_all(nodes.Output):
        for child in output.nodes:
            if isinstance(child, nodes.Filter) and child.name == "length":
                found.append(f"line {child.lineno}: |length shown bare")
            if isinstance(child, nodes.Const) and isinstance(child.value, int | float):
                found.append(f"line {child.lineno}: literal {child.value}")
    for call in tree.find_all(nodes.Call):
        if (
            isinstance(call.node, nodes.Name)
            and call.node.name == "Figure"
            and not _figures_in(call)
        ):
            found.append(f"line {call.lineno}: a Figure with no noun")
    return found


@pytest.mark.parametrize("path", trader_facing(), ids=lambda p: str(p.relative_to(TEMPLATE_ROOT)))
def test_no_trader_facing_template_writes_a_number_outside_a_figure(path):
    tree = TEMPLATES.env.parse(path.read_text(encoding="utf-8"))
    assert _unwrapped(tree) == []


@pytest.mark.parametrize(
    "source",
    [
        "{{ n|count }}",
        "{{ n|rupees(signed=false) }}",
        "{{ xs|length }}",
        "{{ 3 }}",
        "{{ Figure(n)|count }}",
        '{{ Figure(n, "")|count }}',
        '{{ Figure(n, " ")|count }}',
    ],
)
def test_that_reading_catches_each_way_of_getting_it_wrong(source):
    assert _unwrapped(TEMPLATES.env.parse(source))


def test_that_reading_passes_the_right_way_and_leaves_a_condition_alone():
    source = '{% if xs|length > 1 %}{{ Figure(xs|length, "trades") }}{{ Figure(n, "rows")|count }}{% endif %}'
    assert _unwrapped(TEMPLATES.env.parse(source)) == []


def test_the_admin_page_is_no_part_of_it():
    assert not any(p.name.startswith("admin") for p in trader_facing())
    assert (TEMPLATE_ROOT / "admin.html").exists()


# ---------- Rendering ----------


# What counts as a bare number, and the marks it is wrapped in on its way to a page (OPEN,
# CLOSE, marked), live in tests/helpers/rendered_site.py: the session's one render of every
# scene marks with the same ones (TICKET-1097).


@pytest.fixture()
def marking(monkeypatch):
    env = TEMPLATES.env
    monkeypatch.setattr(env, "finalize", marked)
    env.cache.clear()
    yield
    env.cache.clear()


def bare_in_text(html: str) -> list[str]:
    """Every marked number a trader would read, with the words around it. Tags are out of it."""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    text = re.sub(r"<[^>]*>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return [
        text[max(0, m.start() - 40) : m.end() + 30]
        for m in re.finditer(f"{OPEN}[^{CLOSE}]*{CLOSE}", text)
    ]


def test_no_bare_number_reaches_a_page_in_any_scene(rendered_site):
    """Every page of every scene as the session's one render marked it (TICKET-1097)."""
    found = {}
    for scene, pages in rendered_site.scenes.items():
        for path, page in pages.items():
            for words in bare_in_text(page.marked):
                found.setdefault(words, f"{scene} {path}")
    assert found == {}


def test_the_scan_catches_a_bare_number_planted_in_the_shared_render(rendered_site):
    page = rendered_site.scenes["demo"]["/mirror"]
    html = page.marked.replace("</main>", f"<p>{OPEN}17{CLOSE} trades</p></main>", 1)
    assert html != page.marked
    planted = rendered_site.with_page(
        "scenes", "/mirror", Page(page.status, page.html, html), scene="demo"
    )
    assert any(f"{OPEN}17{CLOSE} trades" in words for words in bare_in_text(html)), (
        "the plant is not read"
    )
    with pytest.raises(AssertionError) as failed:
        test_no_bare_number_reaches_a_page_in_any_scene(planted)
    # pytest shortens the found dict's words; the page it names is whole.
    assert "demo /mirror" in str(failed.value)


def test_a_version_hash_is_an_identifier_even_when_it_is_all_digits(marking):
    """The lineage line names the Scope version: the short git hash of the code that read the
    file. One hash in about 27 is all digits (6145022), and read as a bare number it failed the
    scenes test whenever CI's merge commit drew one. It is an identifier a trader may quote
    back, not a figure, and the page says so."""
    from types import SimpleNamespace

    imp = SimpleNamespace(id=7, code_version="6145022", rows_in=40, adapter_id="dhan_tradebook_v1")
    html = TEMPLATES.env.get_template("scope/_lineage.html").render(imp=imp)
    assert "6145022" in html
    assert bare_in_text(html) == []


def test_every_page_that_names_the_version_writes_it_as_an_identifier():
    """Both provenance lines (the lineage on the report, the line on the import page) and any
    added later: a bare code_version is a number one commit in 27."""
    for path in Path("services/production/api/templates").rglob("*.html"):
        for use in re.findall(r"\{\{[^}]*code_version[^}]*\}\}", path.read_text(encoding="utf-8")):
            assert "|identifier" in use.replace(" ", ""), f"{path}: {use}"


def test_that_rendering_check_catches_a_bare_number_in_text(marking):
    html = TEMPLATES.env.from_string("<p>{{ n }} trades</p>").render(n=3)
    assert bare_in_text(html)


def test_that_rendering_check_leaves_a_tag_alone(marking):
    html = TEMPLATES.env.from_string('<a href="/journals/{{ n }}">Open</a>').render(n=3)
    assert OPEN in html
    assert bare_in_text(html) == []


def test_that_rendering_check_passes_a_figure(marking):
    source = "<p>{{ Figure(n, 'trades') }} {{ Figure(n, 'trades')|count }}</p>"
    assert OPEN not in TEMPLATES.env.from_string(source).render(n=3)


# ---------- The kit ----------


def test_the_kit_stylesheet_is_untouched():
    """Its digest on main before this work: a figure changes nothing about how a page is drawn."""
    css = (
        Path("services/production/api/static/css/components.css")
        .read_bytes()
        .replace(b"\r\n", b"\n")
    )
    assert hashlib.sha256(css).hexdigest() == KIT_SHA
