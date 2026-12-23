"""Tests of the hooks of the documentation website, .github/mkdocs_blueprint.py."""

from __future__ import annotations

import gzip
import hashlib
import html
import importlib.util
import io
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from blueprint import website as steps

ROOT = Path(__file__).resolve().parents[1]


def hooks() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "mkdocs_blueprint", ROOT / ".github/mkdocs_blueprint.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def config(
    site: Path, *locales: tuple[str, bool, bool], building: str = ""
) -> SimpleNamespace:
    """The parts of a MkDocs configuration that the hooks read: the i18n plugin with
    its languages as (locale, default, build) and the language it builds, the default
    one unless named, or no such plugin, and no address."""
    plugins: dict[str, SimpleNamespace] = {}
    if locales:
        languages = [
            SimpleNamespace(
                locale=locale, name=locale.title(), default=default, build=build
            )
            for locale, default, build in locales
        ]
        default = next(language.locale for language in languages if language.default)
        plugins["i18n"] = SimpleNamespace(
            config=SimpleNamespace(languages=languages),
            is_default_language_build=building in ("", default),
            current_language=building or default,
        )
    return SimpleNamespace(site_dir=str(site), site_url=None, plugins=plugins)


def mkdocs_config(root: Path = Path("demo"), **more: Any) -> SimpleNamespace:
    """The parts of a configuration of MkDocs that on_config reads, for a website in
    one language whose mkdocs.yml is in root, without an address or a repository,
    with more: without a repository, nothing reads the folder."""
    return SimpleNamespace(
        **{
            "config_file_path": str(root / "mkdocs.yml"),
            "docs_dir": str(root / "docs"),
            "plugins": {},
            "extra_css": [],
            "extra_javascript": [],
            "nav": None,
            "theme": {"language": "en"},
            "extra": {},
            "site_url": None,
            "repo_url": None,
            "edit_uri": None,
            **more,
        }
    )


def site(root: Path, *pages: str) -> None:
    """A built website: its sitemap at the root and the given pages."""
    (root / "sitemap.xml").write_text("<urlset/>\n", encoding="utf-8")
    for page in pages:
        (root / page).parent.mkdir(parents=True, exist_ok=True)
        (root / page).write_text("<html></html>\n", encoding="utf-8")


def sitemaps(root: Path) -> list[str]:
    """Every sitemap of the website, by its path from the root."""
    return sorted(
        path.relative_to(root).as_posix() for path in root.rglob("sitemap.xml")
    )


def test_every_folder_of_pages_gets_the_sitemap(tmp_path: Path) -> None:
    site(
        tmp_path,
        "index.html",
        "decisions/0006-beta-channel.html",
        "de/index.html",
        "de/decisions/0006-beta-channel.html",
        "assets/images/favicon.png",
    )

    hooks().on_post_build(
        config(tmp_path, ("en", True, True), ("de", False, True), ("fr", False, False))
    )

    assert sitemaps(tmp_path) == [
        "de/decisions/sitemap.xml",
        "de/sitemap.xml",
        "decisions/sitemap.xml",
        "sitemap.xml",
    ]
    copy = tmp_path / "de/decisions/sitemap.xml"
    assert copy.read_text(encoding="utf-8") == "<urlset/>\n"


def test_a_page_in_its_own_folder_gets_the_sitemap(tmp_path: Path) -> None:
    # With use_directory_urls, the switch asks next to decisions/0006-beta-channel/.
    site(tmp_path, "index.html", "decisions/0006-beta-channel/index.html")

    hooks().on_post_build(config(tmp_path, ("en", True, True), ("de", False, True)))

    assert sitemaps(tmp_path) == [
        "decisions/0006-beta-channel/sitemap.xml",
        "sitemap.xml",
    ]


def test_a_website_in_one_language_keeps_its_one_sitemap(tmp_path: Path) -> None:
    site(tmp_path, "index.html", "decisions/0006-beta-channel.html")

    hooks().on_post_build(config(tmp_path))
    hooks().on_post_build(config(tmp_path, ("en", True, True), ("de", False, False)))

    assert sitemaps(tmp_path) == ["sitemap.xml"]


def test_without_a_sitemap_nothing_is_copied(tmp_path: Path) -> None:
    (tmp_path / "de").mkdir()
    (tmp_path / "de/index.html").write_text("<html></html>\n", encoding="utf-8")

    hooks().on_post_build(config(tmp_path, ("en", True, True), ("de", False, True)))

    assert sitemaps(tmp_path) == []


def test_a_further_language_leaves_the_404_page_to_the_default_one(
    tmp_path: Path,
) -> None:
    languages = (("en", True, True), ("de", False, True))
    page = '<html lang="de">'

    further = config(tmp_path, *languages, building="de")
    default = config(tmp_path, *languages, building="en")

    assert hooks().on_post_template(page, "404.html", further) == ""
    assert hooks().on_post_template(page, "404.html", default) == page
    assert hooks().on_post_template(page, "sitemap.xml", further) == page


def test_a_website_in_one_language_keeps_its_404_page(tmp_path: Path) -> None:
    page = '<html lang="en">'

    assert hooks().on_post_template(page, "404.html", config(tmp_path)) == page


def material_404(lang: str = "en") -> str:
    """The 404 page as Material writes it: a heading and nothing else."""
    return (
        f'<html lang="{lang}"><head><title>Demo</title></head><body>'
        '<article class="md-content__inner md-typeset">\n  \n'
        "  <h1>404 - Not found</h1>\n\n</article></body></html>"
    )


def not_found_part(words: dict[str, str], home: str, heading: str, lang: str) -> str:
    named = f' lang="{lang}"' if lang else ""
    return (
        f"<section{named}><{heading}>{words['title']}</{heading}>"
        f"<p>{words['text']}</p>"
        f'<p><a class="md-button md-button--primary" href="{home}">'
        f"{words['home']}</a></p><p>{words['search']}</p></section>"
    )


def test_the_404_page_leads_on_in_the_language_of_the_website(tmp_path: Path) -> None:
    module = hooks()
    words = module.NOT_FOUND
    one = config(tmp_path)
    one.theme = {"language": "de"}
    one.site_url = "https://owner.github.io/demo"

    page = module.on_post_template(material_404("de"), "404.html", one)

    assert page == (
        '<html lang="de"><head><title>Seite nicht gefunden - Demo</title></head>'
        '<body><article class="md-content__inner md-typeset">'
        '<div id="not-found">'
        + not_found_part(words["de"], "/demo/", "h1", "")
        + "</div>"
        + module.NOT_FOUND_SCRIPT
        + "</article></body></html>"
    )


def test_the_404_page_leads_on_in_every_language_of_the_website(
    tmp_path: Path,
) -> None:
    module = hooks()
    words = module.NOT_FOUND
    # Italian has no words: the website in Italian takes the English ones, and a
    # further language without them gets no part.
    two = config(tmp_path, ("en", True, True), ("de", False, True), ("it", False, True))
    italian = config(tmp_path, ("it", True, True), ("de", False, True))
    two.site_url = italian.site_url = "https://example.org/docs/"

    english = module.on_post_template(material_404(), "404.html", two)
    other = module.on_post_template(material_404("it"), "404.html", italian)

    assert (
        '<div id="not-found">'
        + not_found_part(words["en"], "/docs/", "h1", "")
        + not_found_part(words["de"], "/docs/de/", "h2", "de")
        + "</div>"
    ) in english
    assert "<title>Page not found - Demo</title>" in english
    assert (
        '<div id="not-found">'
        + not_found_part(words["en"], "/docs/", "h1", "en")
        + not_found_part(words["de"], "/docs/de/", "h2", "de")
        + "</div>"
    ) in other
    assert "<title>Page not found - Demo</title>" in other


@pytest.mark.parametrize("name", ["TOGGLES", "OWNER_LINKS", "NOT_FOUND"])
def test_every_language_of_the_hooks_has_all_of_their_words(name: str) -> None:
    words = getattr(hooks(), name)
    english = words.get("en") or {text: text for text in words["de"]}
    further = {language: words[language] for language in words if language != "en"}

    assert set(further) == {"de", "es", "fr", "nl"}
    for language, own in further.items():
        assert own.keys() == english.keys(), language
        for key, text in own.items():
            # In its own words, with the name of the owner where English has it.
            assert text != english[key], (language, key)
            assert re.findall(r"{\w+}", text) == re.findall(r"{\w+}", english[key])


def test_a_website_without_an_address_leads_to_the_root(tmp_path: Path) -> None:
    module = hooks()
    one = config(tmp_path)
    one.theme = {"language": None}

    page = module.on_post_template(material_404(), "404.html", one)

    assert 'href="/">Go to the home page</a>' in page


def test_a_404_page_of_the_project_stays_as_it_is(tmp_path: Path) -> None:
    own = material_404().replace("404 - Not found", "Lost?")

    assert hooks().on_post_template(own, "404.html", config(tmp_path)) == own


@pytest.mark.skipif(shutil.which("node") is None, reason="the script runs in Node")
@pytest.mark.parametrize(
    ("path", "found", "tried", "shown", "went"),
    [
        # An address in the style of folders leads on to its page.
        ("/demo/faq/", True, "/demo/faq.html", False, "/demo/faq.html?q=1#a"),
        ("/demo/faq", True, "/demo/faq.html", False, "/demo/faq.html?q=1#a"),
        # The content shows when that is no page either, or the request fails.
        ("/demo/faq/", False, "/demo/faq.html", True, ""),
        ("/demo/faq/", None, "/demo/faq.html", True, ""),
        # Two slashes at the start lead to a page of the website, never to a host.
        (
            "//demo.example/faq",
            True,
            "/demo.example/faq.html",
            False,
            ("/demo.example/faq.html?q=1#a"),
        ),
        ("///demo.example/faq/", False, "/demo.example/faq.html", True, ""),
        # A page of .html, a file and the root are no address to try.
        ("/demo/gone.html", True, "", True, ""),
        ("/demo/logo.png", True, "", True, ""),
        ("/", True, "", True, ""),
    ],
)
def test_the_404_page_tries_the_address_as_a_page(
    path: str, found: bool | None, tried: str, shown: bool, went: str
) -> None:
    script = hooks().NOT_FOUND_SCRIPT.removeprefix("<script>").removesuffix("</script>")
    program = (
        "const tried=[],went=[],d={hidden:false};"
        f"globalThis.location={{pathname:{json.dumps(path)},search:'?q=1',hash:'#a',"
        "replace:(u)=>went.push(u)};"
        "globalThis.document={getElementById:()=>d};"
        "globalThis.fetch=(u,o)=>{tried.push(u+' '+o.method);"
        f"const found={json.dumps(found)};"
        "return found===null?Promise.reject(new Error('offline'))"
        ":Promise.resolve({ok:found})};"
        f"{script};"
        "setTimeout(()=>console.log(JSON.stringify({tried,went,shown:!d.hidden})));"
    )

    result = subprocess.run(
        ["node", "-e", program], capture_output=True, text=True, check=True
    )

    assert json.loads(result.stdout) == {
        "tried": [f"{tried} HEAD"] if tried else [],
        "went": [went] if went else [],
        "shown": shown,
    }


class Network:
    """The requests of a plugin, with its errors, and an answer or an error for every
    download in turn: a status code or an exception. Each download must come with
    the time limit timeout, which is the privacy plugin's own by default."""

    class ConnectionError(Exception):
        pass

    class Timeout(Exception):
        pass

    def __init__(self, *outcomes: int | bytes | Exception, timeout: object = 5) -> None:
        self.outcomes = list(outcomes)
        self.timeout = timeout
        self.downloads: list[str] = []

    def get(self, url: str, **kwargs: Any) -> SimpleNamespace:
        """The next outcome: an error, the status of an answer without a body, or the
        body of an answer of 200."""
        assert kwargs == {"timeout": self.timeout}
        self.downloads.append(url)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, bytes):
            return SimpleNamespace(status_code=200, content=outcome)
        return SimpleNamespace(status_code=outcome)


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The seconds that the hook waits, without waiting them."""
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    return waits


def plugin(monkeypatch: pytest.MonkeyPatch, name: str, network: Network) -> Any:
    """A plugin whose module downloads with the given requests, as those of Material."""
    module: Any = ModuleType(f"material.plugins.{name}.plugin")
    module.requests = network
    monkeypatch.setitem(sys.modules, module.__name__, module)
    made = type("Plugin", (), {"__module__": module.__name__})()
    made.card_layer_pool_jobs = {}
    return made


def requests_of(plugin: Any) -> Any:
    """What the module of the plugin downloads with."""
    return sys.modules[type(plugin).__module__].requests


def downloading(monkeypatch: pytest.MonkeyPatch, network: Network) -> Any:
    """The requests of the privacy plugin, after the hook has set it up."""
    privacy = plugin(monkeypatch, "privacy", network)
    hooks().on_config(mkdocs_config(plugins={"material/privacy": privacy}))
    return requests_of(privacy)


URL = "https://fonts.gstatic.com/s/robotomono/v31/L0x7DF4xlVMF.woff2"


def test_a_download_that_times_out_is_tried_again(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    network = Network(
        Network.Timeout("Read timed out."), Network.ConnectionError(), 200
    )

    response = downloading(monkeypatch, network).get(URL, timeout=5)

    assert response.status_code == 200
    assert network.downloads == [URL, URL, URL]
    assert waits == [1, 2]


def test_a_download_without_a_time_limit_gets_one(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    # The social plugin downloads the fonts of its preview cards with no time limit:
    # a server that stops answering would hold the build of the website until its step
    # runs out of time. Now an attempt ends when the connection or the next bytes take
    # too long, and the next starts.
    module = hooks()
    network = Network(Network.Timeout("Read timed out."), 200, timeout=module.TIMEOUT)
    social = plugin(monkeypatch, "social", network)
    module.on_config(mkdocs_config(plugins={"material/social": social}))

    assert requests_of(social).get(URL).status_code == 200
    assert network.downloads == [URL, URL]
    assert waits == [1]
    # Every attempt, with its pauses, ends well within the five minutes of the step
    # that builds the website.
    connect, read = module.TIMEOUT
    assert module.ATTEMPTS * (connect + read) + sum(range(module.ATTEMPTS)) < 5 * 60


def test_a_download_is_tried_again_after_an_error_of_the_server(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    network = Network(503, 200)

    assert downloading(monkeypatch, network).get(URL, timeout=5).status_code == 200
    assert waits == [1]


def test_the_plugin_gets_the_error_of_the_third_attempt(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    timeouts = Network(*(Network.Timeout(f"attempt {n}") for n in (1, 2, 3)))
    errors = Network(500, 502, 503)

    with pytest.raises(Network.Timeout, match="attempt 3"):
        downloading(monkeypatch, timeouts).get(URL, timeout=5)
    assert downloading(monkeypatch, errors).get(URL, timeout=5).status_code == 503
    assert waits == [1, 2, 1, 2]


def test_a_missing_file_or_a_wrong_address_is_not_tried_again(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    missing = Network(404)
    wrong = Network(ValueError("Invalid URL"))

    assert downloading(monkeypatch, missing).get(URL, timeout=5).status_code == 404
    with pytest.raises(ValueError, match="Invalid URL"):
        downloading(monkeypatch, wrong).get("htp:/fonts", timeout=5)
    assert missing.downloads == [URL]
    assert waits == []


def test_both_plugins_that_download_try_again_and_nothing_else_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names = ("privacy", "social", "search")
    privacy, social, search = (plugin(monkeypatch, n, Network()) for n in names)
    module = hooks()
    config = mkdocs_config(
        plugins={
            "material/privacy": privacy,
            "material/social": social,
            "material/search": search,
        },
    )

    module.on_config(config)
    retrying = requests_of(privacy)
    # Every build of mkdocs serve sets it up again, and once is enough.
    module.on_config(config)

    assert isinstance(retrying, module.Retrying)
    assert requests_of(privacy) is retrying
    assert isinstance(requests_of(social), module.Retrying)
    assert isinstance(requests_of(search), Network)
    # The rest of requests is the same.
    assert retrying.Timeout is Network.Timeout


def drawing_layers(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The jobs of the layers of the social plugin, after the hook has set it up."""
    social = plugin(monkeypatch, "social", Network())
    hooks().on_config(mkdocs_config(plugins={"material/social": social}))
    return social.card_layer_pool_jobs


def second_card_while_the_first_starts_the_layer(
    jobs: Any, job: Future[str]
) -> Future[str]:
    """What the threads of two cards with the same layer do in
    material/plugins/social/plugin.py, in the order that hung the build: the second
    one asks for the layer before the first has put its job in place of its
    placeholder. The future that the second one waits for."""
    placeholder: Future[str] = Future()
    assert jobs.setdefault("layer", placeholder) is placeholder
    other: Future[str] = Future()
    assert jobs.setdefault("layer", other) is placeholder
    waiting: Future[str] = jobs["layer"]
    jobs["layer"] = job
    return waiting


def test_a_card_that_asks_for_a_layer_while_it_starts_gets_its_picture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The build of the website hung until its step ran out of its five minutes, seven
    # times in the Variants from 2026-10-13 to 2026-10-26, always without an error
    # and with no network needed (#179, #491): the second card waited for a future
    # that nothing ever finishes.
    jobs = drawing_layers(monkeypatch)
    job: Future[str] = Future()
    waiting = second_card_while_the_first_starts_the_layer(jobs, job)

    assert not waiting.done()
    job.set_result("picture")

    assert waiting.result(timeout=0) == "picture"
    assert jobs["layer"] is job


def test_a_card_that_asks_for_a_layer_while_it_starts_gets_its_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job: Future[str] = Future()
    waiting = second_card_while_the_first_starts_the_layer(
        drawing_layers(monkeypatch), job
    )

    job.set_exception(OSError("unknown file format"))

    with pytest.raises(OSError, match="unknown file format"):
        waiting.result(timeout=0)


def test_a_card_that_asks_for_a_layer_while_it_starts_stops_when_it_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The plugin cancels the jobs that haven't started when the build ends, also after
    # an error: a card that keeps waiting would hold the end of the build.
    job: Future[str] = Future()
    waiting = second_card_while_the_first_starts_the_layer(
        drawing_layers(monkeypatch), job
    )

    assert job.cancel()

    assert waiting.cancelled()


def test_a_layer_whose_job_ended_before_it_took_its_place_finishes_as_well(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job: Future[str] = Future()
    job.set_result("picture")

    waiting = second_card_while_the_first_starts_the_layer(
        drawing_layers(monkeypatch), job
    )

    assert waiting.result(timeout=0) == "picture"


def test_every_card_of_real_threads_ends_when_their_layers_start_slowly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The same as the plugin with real threads, and with the time that a job takes to
    # start made long enough to see each thread arrive in it. Without the hook, this
    # ends only by the time limit of the first card.
    jobs = drawing_layers(monkeypatch)
    arrived = threading.Barrier(4)

    def card(layers: ThreadPoolExecutor) -> str:
        placeholder: Future[str] = Future()
        arrived.wait(timeout=10)
        if jobs.setdefault("layer", placeholder) is placeholder:
            time.sleep(0.2)
            jobs["layer"] = layers.submit(lambda: "picture")
        return str(jobs["layer"].result(timeout=5))

    with ThreadPoolExecutor(1) as layers, ThreadPoolExecutor(4) as cards:
        drawn = [cards.submit(card, layers) for _ in range(4)]
        assert [each.result(timeout=10) for each in drawn] == ["picture"] * 4


def test_the_jobs_of_the_layers_stay_when_a_build_starts_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # mkdocs serve and each further language run the hook again with the same plugin,
    # whose jobs hold the layers that it may use again.
    module = hooks()
    social = plugin(monkeypatch, "social", Network())
    done: Future[str] = Future()
    social.card_layer_pool_jobs["layer"] = done
    config = mkdocs_config(plugins={"material/social": social})

    module.on_config(config)
    jobs = social.card_layer_pool_jobs
    module.on_config(config)

    assert isinstance(jobs, module.Layers)
    assert social.card_layer_pool_jobs is jobs
    assert jobs["layer"] is done
    # A job with no placeholder before it just takes its place.
    jobs["other"] = done
    assert jobs["other"] is done


def test_a_social_plugin_without_the_jobs_says_what_to_look_at(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A version of Material that renames the jobs may have closed the gap, or may leave
    # it open with the hook doing nothing. A warning fails the strict build and names
    # what to look at, where a raw AttributeError would only name the attribute.
    social = plugin(monkeypatch, "social", Network())
    del social.card_layer_pool_jobs

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        hooks().on_config(mkdocs_config(plugins={"material/social": social}))

    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "card_layer_pool_jobs" in caplog.text
    assert "decision 0089" in caplog.text
    assert ".github/mkdocs_blueprint.py" in caplog.text
    assert not hasattr(social, "card_layer_pool_jobs")


def test_a_build_that_nearly_ran_out_of_its_time_says_where_each_thread_stands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Seven hangs left a log that ended with the last font, which sent the search to
    # the network (0061). Before the CI ends the step, the stacks say where it stands.
    module = hooks()
    calls: list[int] = []
    monkeypatch.setattr(module.faulthandler, "dump_traceback_later", calls.append)

    module.on_startup(command="build", dirty=False)
    # A preview runs for as long as the author writes.
    module.on_startup(command="serve", dirty=False)

    assert calls == [module.STACKS_AFTER]
    assert 60 < module.STACKS_AFTER < 5 * 60


# The events of MkDocs 1.6. MkDocs takes every function of a hook whose name starts
# with on_ for the event that the rest of its name names, and fails every build on
# any other name, such as on_main, which no test of a function would notice.
EVENTS = {
    "build_error",
    "config",
    "env",
    "files",
    "nav",
    "page_content",
    "page_context",
    "page_markdown",
    "page_read_source",
    "post_build",
    "post_page",
    "post_template",
    "pre_build",
    "pre_page",
    "pre_template",
    "serve",
    "shutdown",
    "startup",
    "template_context",
}


def test_every_function_of_the_hooks_named_on_is_an_event_of_mkdocs() -> None:
    names = {name for name in vars(hooks()) if name.startswith("on_")}

    assert {name.removeprefix("on_") for name in names} <= EVENTS


def picture(src: str, dark: str = "") -> str:
    """A <picture> of a diagram, as scripts/diagrams.sh --extract writes it."""
    dark = dark or src.replace(".svg", ".dark.svg")
    return (
        "<picture>\n"
        f'  <source media="(prefers-color-scheme: dark)" srcset="{dark}">\n'
        f'  <img src="{src}" alt="Steps: one and two">\n'
        "</picture>"
    )


def svg(width: str = "650.51", height: str = "1014.6", inside: str = "") -> bytes:
    """A picture of a diagram, as scripts/diagrams.sh draws it."""
    return (
        f'<svg width="{width}" height="{height}" viewBox="-12 -12 {width} {height}" '
        'id="diagram-steps" xmlns="http://www.w3.org/2000/svg" class="flowchart" '
        f'role="graphics-document document">{inside}</svg>\n'
    ).encode()


def shown(src: str, dark: str, width: str = "651", height: str = "1015") -> str:
    """The pictures of a diagram for each scheme, as the website shows them."""
    return "".join(
        f'<img src="{path}" alt="Steps: one and two" width="{width}" '
        f'height="{height}" loading="lazy" decoding="async">'
        for path in (f"{src}#only-light", f"{dark}#only-dark")
    )


def test_the_website_shows_a_diagram_as_its_pictures(tmp_path: Path) -> None:
    # A README, which names the pictures from the root of the repository, and a page
    # of docs/, which names them from its folder. The pictures follow the scheme
    # that the reader switches to, load as the reader comes to them and keep their
    # place while they load; no Mermaid draws them.
    html = (
        "<h1>Demo</h1>\n"
        f"<p>{picture('docs/images/diagrams/steps.svg')}</p>\n"
        "<p>Text.</p>\n"
        f"<p>\n{picture('../images/diagrams/steps.svg')}\n</p>\n"
    )
    media = {
        "images/diagrams/steps.svg": svg(),
        "images/diagrams/steps.dark.svg": svg(),
    }

    result = pictures(tmp_path, html, media, page="kinds/python.html")

    assert result == (
        "<h1>Demo</h1>\n"
        "<p>"
        + shown("../images/diagrams/steps.svg", "../images/diagrams/steps.dark.svg")
        + "</p>\n<p>Text.</p>\n<p>\n"
        + shown("../images/diagrams/steps.svg", "../images/diagrams/steps.dark.svg")
        + "\n</p>\n"
    )
    assert "mermaid" not in result


def test_a_page_in_a_further_language_shows_the_pictures_of_its_language(
    tmp_path: Path,
) -> None:
    # The i18n plugin serves images/diagrams/steps.de.svg for the German pages at
    # de/images/diagrams/steps.svg, and steps.de.dark.svg, whose suffix names no
    # language, as it is, for every page.
    docs = tmp_path / "docs"
    files = []
    for name, served in (
        ("images/diagrams/steps.de.svg", "de/images/diagrams/steps.svg"),
        ("images/diagrams/steps.de.dark.svg", "images/diagrams/steps.de.dark.svg"),
        ("guide.de.md", "de/guide.html"),
    ):
        (docs / name).parent.mkdir(parents=True, exist_ok=True)
        (docs / name).write_bytes(svg("40", "30"))
        files.append(File(name, str(docs), str(tmp_path / "site"), False))
        files[-1].dest_uri = served
    html = (
        f"<p>{picture('docs/images/diagrams/steps.de.svg')}</p>\n"
        f"<p>{picture('images/diagrams/steps.de.svg')}</p>\n"
        # A language that the website lacks.
        '<p><img src="images/diagrams/steps.fr.svg" alt="Steps"></p>\n'
    )

    # The configuration as a test of a project builds it, without repo_url and
    # config_file_path, as the tests of issue-assistant do.
    result = hooks().on_page_content(
        html,
        page=SimpleNamespace(file=files[-1], meta={}),
        config=SimpleNamespace(docs_dir=str(docs), plugins={}),
        files=files,
    )

    pair = shown(
        "images/diagrams/steps.svg", "../images/diagrams/steps.de.dark.svg", "40", "30"
    )
    assert result == (
        f"<p>{pair}</p>\n<p>{pair}</p>\n"
        '<p><img src="images/diagrams/steps.fr.svg" alt="Steps" loading="lazy"'
        ' decoding="async"></p>\n'
    )


def test_a_picture_without_an_image_stays_as_it_is(tmp_path: Path) -> None:
    html = '<p><picture><source srcset="images/card.webp"></picture></p>\n'

    assert pictures(tmp_path, html, {}) == html


# The stylesheet and the script of the blueprint


class Script:
    """An entry of extra_javascript, which MkDocs keeps as an ExtraScriptValue."""

    def __init__(self, path: str) -> None:
        self.path = path

    def __str__(self) -> str:
        return self.path


def test_every_page_gets_the_stylesheet_and_the_script_before_the_project_s() -> None:
    module = hooks()
    project = Script("javascripts/extra.js")
    config = mkdocs_config(
        extra_css=["stylesheets/extra.css"], extra_javascript=[project]
    )

    module.on_config(config)
    # Every build of mkdocs serve sets it up again, and once is enough.
    module.on_config(config)

    assert config.extra_css == [module.STYLESHEET, "stylesheets/extra.css"]
    assert config.extra_javascript == [module.SCRIPT, project]
    assert module.STYLESHEET == "assets/stylesheets/blueprint.css"
    assert module.SCRIPT == "assets/javascripts/blueprint.js"


class File:
    """A file of MkDocs, by the arguments of mkdocs.structure.files.File."""

    def __init__(
        self,
        path: str,
        src_dir: str | None,
        dest_dir: str,
        use_directory_urls: bool,
        *,
        dest_uri: str | None = None,
    ) -> None:
        self.src_uri = path
        self.dest_uri = dest_uri or path
        self.abs_src_path = str(Path(src_dir) / path) if src_dir else None
        self.site = (dest_dir, use_directory_urls)


def theme(tmp_path: Path, script: str) -> File:
    """The script of Material in the folder of its theme."""
    folder = tmp_path / "material"
    name = "assets/javascripts/bundle.d7400e89.min.js"
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(script, encoding="utf-8")
    return File(name, str(folder), str(tmp_path / "site"), False)


def build(
    tmp_path: Path, *files: File, module: ModuleType | None = None, **more: Any
) -> list[File]:
    """The files of the website after on_files, with more of the configuration."""
    config = SimpleNamespace(
        **{
            "config_file_path": str(tmp_path / "mkdocs.yml"),
            "docs_dir": str(tmp_path / "docs"),
            "site_dir": str(tmp_path / "site"),
            "use_directory_urls": False,
            "site_url": None,
            "plugins": {},
            "extra_css": [],
            "extra_javascript": [],
            **more,
        }
    )
    result: list[File] = (module or hooks()).on_files(list(files), config)
    return result


LOADER = 'let m="https://unpkg.com/mermaid@11/dist/mermaid.min.js";'


def test_the_website_serves_the_stylesheet_and_the_script_beside_the_hook(
    tmp_path: Path,
) -> None:
    page = File("index.md", str(tmp_path / "docs"), str(tmp_path / "site"), False)

    files = {file.dest_uri: file for file in build(tmp_path, page)}

    assert files["index.md"] is page
    stylesheet = files["assets/stylesheets/blueprint.css"]
    script = files["assets/javascripts/blueprint.js"]
    assert stylesheet.abs_src_path == str(ROOT / ".github/mkdocs-blueprint.css")
    assert script.abs_src_path == str(ROOT / ".github/mkdocs-blueprint.js")
    assert stylesheet.site == (str(tmp_path / "site"), False)


def test_the_script_of_material_loads_the_pinned_mermaid(tmp_path: Path) -> None:
    module = hooks()
    bundle = theme(tmp_path, LOADER + LOADER)
    original = bundle.abs_src_path
    assert original is not None

    build(tmp_path, bundle)

    copy = tmp_path / ".cache/plugin/blueprint" / bundle.src_uri
    assert bundle.abs_src_path == str(copy)
    pinned = f'let m="{module.MERMAID}";'
    assert copy.read_text(encoding="utf-8") == pinned + pinned
    assert Path(original).read_text(encoding="utf-8") == LOADER + LOADER
    assert re.fullmatch(
        r"https://unpkg\.com/mermaid@11\.\d+\.\d+/dist/mermaid\.min\.js", module.MERMAID
    )


@pytest.mark.parametrize(
    ("script", "warning"),
    [
        (LOADER.replace("@11/", "@12/"), "Material loads Mermaid 12"),
        ('let m="https://cdn.example/mermaid.js";', "no longer loads Mermaid"),
    ],
)
def test_a_material_that_loads_mermaid_otherwise_fails_a_strict_build(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, script: str, warning: str
) -> None:
    bundle = theme(tmp_path, script)
    original = bundle.abs_src_path

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        build(tmp_path, bundle)

    assert bundle.abs_src_path == original
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert warning in caplog.text
    # A strict build of MkDocs fails on every warning of a logger below mkdocs.
    assert caplog.records[0].name.startswith("mkdocs.")


def test_other_scripts_stay_as_they_are(tmp_path: Path) -> None:
    other = File("assets/javascripts/glightbox.min.js", str(tmp_path), "site", False)
    generated = File("assets/javascripts/bundle.0000.min.js", None, "site", False)

    build(tmp_path, other, generated)

    assert other.abs_src_path == str(tmp_path / "assets/javascripts/glightbox.min.js")
    assert generated.abs_src_path is None
    assert not (tmp_path / ".cache").exists()


def test_renovate_keeps_the_pinned_mermaid_current() -> None:
    renovate = (ROOT / ".github/renovate.json5").read_text(encoding="utf-8")
    assert '"/^\\\\.github/mkdocs-blueprint-pins\\\\.toml$/"' in renovate
    # The pattern of the manager, as JSON reads its string, in the syntax of Python.
    written = re.search(r'\n {8}("# renovate: [^\n]+"),\n', renovate)
    assert written is not None
    pattern = json.loads(written[1]).replace("(?<", "(?P<")
    pins = (ROOT / ".github/mkdocs-blueprint-pins.toml").read_text(encoding="utf-8")
    found = [match.groupdict() for match in re.finditer(pattern, pins)]
    version = hooks().MERMAID.split("@")[1].split("/")[0]
    assert found == [
        {"datasource": "npm", "depName": "mermaid", "currentValue": version}
    ]
    # pins.py writes the sha256 of the release that Renovate moved to.
    rule = renovate[renovate.index('matchDepNames: ["mermaid"]') :]
    assert '"python3 pins.py"' in rule[: rule.index("}")]


def privacy_plugin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, network: Network, **options: Any
) -> Any:
    """The privacy plugin of Material, which downloads the files of other servers for
    the website into its cache in tmp_path, with the given options."""
    made = plugin(monkeypatch, "privacy", network)
    made.config = SimpleNamespace(
        **{
            "enabled": True,
            "assets": True,
            "assets_fetch": True,
            "cache_dir": str(tmp_path / ".cache/plugin/privacy"),
            "assets_fetch_dir": "assets/external",
            **options,
        }
    )
    return made


SITE_URL = "https://owner.github.io/demo/"


def served_mermaid(module: ModuleType) -> str:
    """The path where the website serves Mermaid."""
    return str(module.MERMAID).replace("https://", "assets/external/")


def test_the_website_serves_mermaid_from_its_own_address(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = hooks()
    privacy = privacy_plugin(monkeypatch, tmp_path, Network())
    bundle = theme(tmp_path, LOADER)
    plugins = {"material/privacy": privacy}

    build(tmp_path, bundle, module=module, plugins=plugins, site_url=SITE_URL)

    # The full address, as the privacy plugin names a script in a script, on the
    # server of the website, which the plugin then leaves alone.
    copy = Path(bundle.abs_src_path or "")
    served = served_mermaid(module)
    assert copy.read_text(encoding="utf-8") == f'let m="{SITE_URL}{served}";'
    # Nothing is downloaded before a page has a ```mermaid block.
    assert module.BUILT.mermaid is False
    assert not (tmp_path / ".cache/plugin/privacy").exists()


def test_a_website_without_an_address_loads_mermaid_on_every_page(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = hooks()
    privacy = privacy_plugin(monkeypatch, tmp_path, Network())
    scripts = ["assets/javascripts/blueprint.js"]
    more = {"plugins": {"material/privacy": privacy}, "extra_javascript": scripts}

    build(tmp_path, theme(tmp_path, LOADER), module=module, **more)
    build(tmp_path, theme(tmp_path, LOADER), module=module, **more)

    assert scripts == ["assets/javascripts/blueprint.js", served_mermaid(module)]
    assert module.BUILT.mermaid is True


@pytest.mark.parametrize(
    "options", [{"enabled": False}, {"assets": False}, {"assets_fetch": False}]
)
def test_without_the_downloads_of_the_privacy_plugin_pages_load_the_pinned_mermaid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, options: dict[str, bool]
) -> None:
    module = hooks()
    privacy = privacy_plugin(monkeypatch, tmp_path, Network(), **options)
    bundle = theme(tmp_path, LOADER)

    build(tmp_path, bundle, module=module, plugins={"material/privacy": privacy})

    copy = Path(bundle.abs_src_path or "")
    assert copy.read_text(encoding="utf-8") == f'let m="{module.MERMAID}";'


def test_a_page_with_a_mermaid_block_has_the_website_serve_mermaid(
    tmp_path: Path,
) -> None:
    module = hooks()
    page = File("guide.md", str(tmp_path / "docs"), "site", False)
    page.dest_uri = "guide.html"

    def content(html: str) -> None:
        module.on_page_content(
            html,
            page=SimpleNamespace(file=page, meta={}),
            config=SimpleNamespace(
                repo_url=None,
                config_file_path="mkdocs.yml",
                docs_dir=str(tmp_path / "docs"),
                plugins={},
            ),
            files=[page],
        )

    content("<h1>Steps</h1>\n<p>A diagram as its picture.</p>")
    assert module.BUILT.mermaid is False
    content('<pre class="mermaid"><code>flowchart TB\n</code></pre>')
    assert module.BUILT.mermaid is True
    # A later page without one doesn't take it back.
    content("<h1>Other</h1>")
    assert module.BUILT.mermaid is True


MERMAID_SCRIPT = b"globalThis.mermaid = {};"


def serving(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    network: Network,
    *locales: tuple[str, bool, bool],
    building: str = "",
    mermaid: bool = True,
) -> tuple[ModuleType, Path]:
    """The hooks after on_post_build of a website whose pages have a ```mermaid block
    when mermaid is true, with MERMAID_SCRIPT as the pinned Mermaid, and the path in
    the folder of the website where it serves Mermaid."""
    module = hooks()
    digest = hashlib.sha256(MERMAID_SCRIPT).hexdigest()
    monkeypatch.setitem(module.SHA256, module.MERMAID, digest)
    privacy = privacy_plugin(monkeypatch, tmp_path, network)
    settings = config(tmp_path / "site", *locales, building=building)
    settings.plugins["material/privacy"] = privacy
    module.on_config(mkdocs_config(plugins={"material/privacy": privacy}))
    module.BUILT.mermaid = mermaid
    (tmp_path / "site").mkdir(exist_ok=True)
    module.on_post_build(settings)
    return module, tmp_path / "site" / served_mermaid(module)


def test_mermaid_is_downloaded_checked_and_served_once_a_page_draws_a_diagram(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, waits: list[float]
) -> None:
    network = Network(503, MERMAID_SCRIPT, timeout=hooks().TIMEOUT)

    module, served = serving(monkeypatch, tmp_path, network)

    assert network.downloads == [module.MERMAID, module.MERMAID]
    assert waits == [1]
    assert served.read_bytes() == MERMAID_SCRIPT
    cached = tmp_path / ".cache/plugin/privacy" / served_mermaid(module)
    assert cached.read_bytes() == MERMAID_SCRIPT
    # The next build takes it from the cache.
    again = Network()
    shutil.rmtree(tmp_path / "site")
    module, served = serving(monkeypatch, tmp_path, again)
    assert again.downloads == []
    assert served.read_bytes() == MERMAID_SCRIPT


def test_a_website_without_a_mermaid_block_downloads_no_mermaid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    network = Network()

    _, served = serving(monkeypatch, tmp_path, network, mermaid=False)

    assert network.downloads == []
    assert not served.exists()


def test_the_build_of_a_further_language_serves_mermaid_for_the_whole_website(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The i18n plugin builds the further languages within the build of the default
    # one, into the folder of the whole website, and the default one ends with the
    # last further language as its current one.
    network = Network(MERMAID_SCRIPT, timeout=hooks().TIMEOUT)
    locales = (("en", True, True), ("de", False, True))

    module, served = serving(monkeypatch, tmp_path, network, *locales, building="de")

    assert served.read_bytes() == MERMAID_SCRIPT
    assert served == tmp_path / "site" / served_mermaid(module)


def test_a_website_without_the_downloads_of_the_privacy_plugin_serves_no_mermaid(
    tmp_path: Path,
) -> None:
    module = hooks()
    module.BUILT.mermaid = True

    module.on_post_build(config(tmp_path))

    assert not (tmp_path / "assets").exists()


@pytest.mark.parametrize(
    ("outcome", "said"),
    [
        (b"alert(1);", "has the sha256"),
        (404, "the server answered 404"),
        (OSError("Network is unreachable"), "Network is unreachable"),
    ],
)
def test_a_mermaid_that_differs_or_fails_is_not_served_and_fails_a_strict_build(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    outcome: bytes | int | Exception,
    said: str,
) -> None:
    network = Network(outcome, timeout=hooks().TIMEOUT)

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        module, served = serving(monkeypatch, tmp_path, network)

    assert not served.exists()
    assert not (tmp_path / ".cache/plugin/privacy" / served_mermaid(module)).exists()
    assert caplog.records[-1].levelno == logging.WARNING
    assert f"Couldn't retrieve {module.MERMAID}" in caplog.records[-1].message
    assert said in caplog.text
    # A strict build of MkDocs fails on every warning of a logger below mkdocs.
    assert caplog.records[-1].name.startswith("mkdocs.")


FONT = "https://fonts.gstatic.com/s/roboto/v51/KFO7CnqEu92Fr1ME7kSn66aGLdTylUAMa3yUBA.woff2"


def test_the_privacy_plugin_gets_a_pinned_file_only_with_its_sha256(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    module = hooks()
    good, bad = b"font", b"other"
    monkeypatch.setitem(module.SHA256, FONT, hashlib.sha256(good).hexdigest())
    network = Network(good, bad, b"anything", 404)
    privacy = plugin(monkeypatch, "privacy", network)
    social = plugin(monkeypatch, "social", Network(bad, timeout=module.TIMEOUT))
    plugins = {"material/privacy": privacy, "material/social": social}
    module.on_config(mkdocs_config(plugins=plugins))
    requests = requests_of(privacy)

    assert requests.get(FONT, timeout=5).content == good
    with (
        caplog.at_level(logging.ERROR, logger="mkdocs.hooks.blueprint"),
        pytest.raises(module.Mismatch, match="pins"),
    ):
        requests.get(FONT, timeout=5)
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
    assert hashlib.sha256(bad).hexdigest() in caplog.text
    # A file that PINNED doesn't name, such as a picture of a page, as it is, and
    # an answer without a file goes to the plugin, which reports it.
    assert requests.get(URL, timeout=5).content == b"anything"
    assert requests.get(FONT, timeout=5).status_code == 404
    # The social plugin draws its cards with the fonts it downloads, which the
    # website doesn't serve.
    assert requests_of(social).get(FONT).content == bad


def test_a_copy_in_the_cache_that_differs_from_its_pin_is_downloaded_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = hooks()
    good = b"font"
    monkeypatch.setitem(module.SHA256, FONT, hashlib.sha256(good).hexdigest())
    privacy = privacy_plugin(monkeypatch, tmp_path, Network())
    cache = tmp_path / ".cache/plugin/privacy/assets/external"
    font = cache / FONT.removeprefix("https://")
    other = font.with_name("other.woff2")
    picture = cache / "example.org/picture.png"
    for path, data in ((font, b"tampered"), (other, b"x"), (picture, b"png")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    settings = mkdocs_config(plugins={"material/privacy": privacy})

    module.on_config(settings)

    assert not font.exists()
    assert other.read_bytes() == b"x"
    assert picture.read_bytes() == b"png"
    font.write_bytes(good)
    module.on_config(settings)
    assert font.read_bytes() == good


def test_the_website_serves_the_pinned_fonts_before_the_stylesheet(
    tmp_path: Path,
) -> None:
    module = hooks()
    settings = mkdocs_config(
        theme={"language": "en", "font": False}, extra_css=["extra.css"]
    )

    module.on_config(settings)
    module.on_config(settings)

    assert settings.extra_css == [module.FONTS, module.STYLESHEET, "extra.css"]
    page = File("index.md", str(tmp_path / "docs"), str(tmp_path / "site"), False)
    files = build(tmp_path, page, module=module, extra_css=settings.extra_css)
    fonts = {file.dest_uri: file for file in files}[module.FONTS]
    assert fonts.abs_src_path == str(ROOT / ".github/mkdocs-blueprint-fonts.css")
    assert module.FONTS == "assets/stylesheets/blueprint-fonts.css"


def test_a_project_with_fonts_of_its_own_gets_them_from_material(
    tmp_path: Path,
) -> None:
    module = hooks()
    own = {"text": "Inter", "code": "JetBrains Mono"}
    settings = mkdocs_config(theme={"language": "en", "font": own})

    module.on_config(settings)

    assert settings.extra_css == [module.STYLESHEET]
    page = File("index.md", str(tmp_path / "docs"), str(tmp_path / "site"), False)
    files = build(tmp_path, page, module=module, extra_css=settings.extra_css)
    assert module.FONTS not in {file.dest_uri for file in files}


def test_every_font_of_the_stylesheet_is_pinned_and_nothing_else() -> None:
    settings = (ROOT / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")
    assert "\ntheme:\n  name: material\n" in settings
    assert "\n  font: false\n" in settings
    css = (ROOT / ".github/mkdocs-blueprint-fonts.css").read_text(encoding="utf-8")
    addresses = re.findall(r"url\(([^)]+)\)", css)
    pinned = hooks().PINNED
    assert set(addresses) == set(pinned["fonts"])
    # Each font by an address that names its version, and so never changes.
    for address in addresses:
        assert re.fullmatch(
            r"https://fonts\.gstatic\.com/s/roboto(?:mono)?/v\d+/[\w-]+\.woff2",
            address,
        ), address
    for sha256 in pinned["fonts"].values():
        assert re.fullmatch(r"[0-9a-f]{64}", sha256)
    assert set(pinned) == {"mermaid", "fonts"}
    assert re.fullmatch(r"[0-9a-f]{64}", pinned["mermaid"]["sha256"])
    # The text and the code, as Material names them with fonts of Google Fonts.
    assert (
        ':root {\n  --md-text-font: "Roboto", "Roboto Fallback";\n'
        '  --md-code-font: "Roboto Mono", "Roboto Mono Fallback";\n}'
    ) in css


def test_the_fonts_move_no_text_and_load_for_no_single_sign() -> None:
    css = (ROOT / ".github/mkdocs-blueprint-fonts.css").read_text(encoding="utf-8")
    faces = [
        dict(re.findall(r"^  ([\w-]+): (.+);$", face, re.M))
        for face in re.findall(r"@font-face \{(.*?)\}", css, re.S)
    ]
    loaded = [face for face in faces if "url(" in face["src"]]
    instead = [face for face in faces if "url(" not in face["src"]]
    # One rule for each file, which holds every weight.
    assert len({face["src"] for face in loaded}) == len(loaded) > 0
    weights = {(face["font-family"], face["font-weight"]) for face in loaded}
    assert weights == {("'Roboto'", "300 700"), ("'Roboto Mono'", "400 700")}
    # Until Roboto is there, a font of the system has its width and its height, so that
    # the lines break where they will.
    heights = {
        "'Roboto Fallback'": (95.02, 25),
        "'Roboto Mono Fallback'": (104.79, 27.1),
    }
    shapes = [
        (face["font-family"], face["font-weight"], face["font-style"])
        for face in instead
    ]
    assert shapes == [
        ("'Roboto Fallback'", "300 500", "normal"),
        ("'Roboto Fallback'", "600 700", "normal"),
        ("'Roboto Fallback'", "300 700", "italic"),
        ("'Roboto Mono Fallback'", "400 500", "normal"),
        ("'Roboto Mono Fallback'", "600 700", "normal"),
    ]
    for face in instead:
        assert re.fullmatch(r"local\('[\w -]+'\)(?:, local\('[\w -]+'\))*", face["src"])
        size = float(face["size-adjust"].rstrip("%")) / 100
        assert 0.9 < size < 1.1
        ascent, descent = heights[face["font-family"]]
        for name, height in (("ascent", ascent), ("descent", descent)):
            shown = float(face[f"{name}-override"].rstrip("%")) * size
            assert shown == pytest.approx(height, abs=0.02)
    # The system has the arrows, the check marks and the like: Google Fonts keeps them in
    # two files of their own, 20 and 41 KB for a single one of them.
    for face in loaded:
        for each in face["unicode-range"].split(", "):
            first, _, last = each.removeprefix("U+").partition("-")
            signs = range(int(first, 16), int(last or first, 16) + 1)
            assert not any(ord(sign) in signs for sign in "→←↔✓⌘₂"), each


def test_the_stylesheet_fixes_what_the_accessibility_check_found() -> None:
    css = (ROOT / ".github/mkdocs-blueprint.css").read_text(encoding="utf-8")
    rules = {
        "link-in-text-block": "text-decoration: underline;",
        "the tabs, 4.3:1": ".md-tabs__link {\n  opacity: 1;\n}",
        "outlined buttons in the dark, 2.3:1": "color: var(--md-typeset-a-color);",
        "links in the dark, 4.2:1 on code": "--md-typeset-a-color: #7aa2f7;",
        "comments of code, 4.5:1": "--md-code-hl-comment-color: rgb(0 0 0 / 60%);",
        "links that the keyboard reaches unseen": 'img[src$="#only-dark"])',
    }
    for problem, rule in rules.items():
        assert rule in css, problem


def test_the_stylesheet_makes_the_heading_of_a_fold_its_title() -> None:
    css = (ROOT / ".github/mkdocs-blueprint.css").read_text(encoding="utf-8")

    assert (
        ".md-typeset details.blueprint-fold > summary > h3 {\n"
        "  font-size: inherit;\n"
        "  font-weight: inherit;\n"
        "  letter-spacing: inherit;\n"
        "  line-height: inherit;\n"
        "  margin: 0;\n"
        "}\n"
    ) in css
    # A link on the same page scrolls to the fold, whose title stays below the header.
    assert (
        ".md-typeset details.blueprint-fold {\n"
        "  font-size: inherit;\n"
        "  margin: 0.4em 0;\n"
        "  scroll-margin-top: 3rem;\n"
        "}\n"
    ) in css


# The pictures of a page


def png(width: int = 4, height: int = 2) -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (width, height), (82, 108, 254)).save(data, "PNG")
    return data.getvalue()


def gif(width: int = 6, height: int = 3) -> bytes:
    data = io.BytesIO()
    Image.new("P", (width, height)).save(data, "GIF")
    return data.getvalue()


def webp(width: int, height: int, **options: Any) -> bytes:
    data = io.BytesIO()
    frames = [Image.new("RGB", (width, height), color) for color in ("red", "blue")]
    frames[0].save(data, "WEBP", **options)
    return data.getvalue()


def pictures(
    tmp_path: Path,
    html: str,
    media: dict[str, bytes],
    page: str = "guide.html",
    source: str = "",
) -> str:
    """The content of a page after the hook, with the files of the website; the
    page comes from source, from the same path as Markdown when it is empty."""
    docs = tmp_path / "docs"
    files = []
    for name, data in media.items():
        (docs / name).parent.mkdir(parents=True, exist_ok=True)
        (docs / name).write_bytes(data)
        files.append(File(name, str(docs), str(tmp_path / "site"), False))
    files.append(File(source or page.replace(".html", ".md"), str(docs), "site", False))
    files[-1].dest_uri = page
    result: str = hooks().on_page_content(
        html,
        page=SimpleNamespace(file=files[-1], meta={}),
        config=SimpleNamespace(
            repo_url=None, config_file_path="mkdocs.yml", docs_dir=str(docs), plugins={}
        ),
        files=files,
    )
    return result


def themed_picture(light: str, dark: str, alt: str = "The settings") -> str:
    return (
        "<picture>\n"
        f'  <source media="(prefers-color-scheme: dark)" srcset="{dark}">\n'
        f'  <img src="{light}" alt="{alt}">\n'
        "</picture>"
    )


def test_the_first_picture_loads_first_and_the_others_as_the_reader_comes(
    tmp_path: Path,
) -> None:
    html = (
        '<p><img alt="Hero" src="images/hero.png"></p>\n'
        '<p><img alt="Elsewhere" src="https://example.org/picture.svg"></p>\n'
        "<p><img src='images/card.png' width=\"40\" alt=Card></p>\n"
        '<p><img src="images/steps.svg" alt="Steps"/></p>\n'
    )

    media = {
        "images/hero.png": png(1280, 640),
        "images/card.png": png(),
        "images/steps.svg": b"<svg/>",
    }
    assert pictures(tmp_path, html, media) == (
        '<p><img alt="Hero" src="images/hero.png" width="1280" height="640"'
        ' fetchpriority="high"></p>\n'
        '<p><img alt="Elsewhere" src="https://example.org/picture.svg"'
        ' loading="lazy" decoding="async"></p>\n'
        # With the width that the page names, the height that belongs to it.
        '<p><img src="images/card.png" width="40" alt="Card" height="20"'
        ' loading="lazy" decoding="async"></p>\n'
        '<p><img src="images/steps.svg" alt="Steps" loading="lazy"'
        ' decoding="async"></p>\n'
    )


def jpeg(width: int, height: int, marker: int = 0xC2, before: bytes = b"") -> bytes:
    """The start of a JPEG of this size, whose frame begins with the marker."""
    exif = b"\xff\xe1" + struct.pack(">H", 3000) + b"\xff\xc0" * 1499
    frame = b"\xff" + bytes([marker]) + struct.pack(">HBHH", 17, 8, height, width)
    return b"\xff\xd8" + exif + before + frame + b"\x03" + bytes(9)


@pytest.mark.parametrize(
    ("name", "data", "wide", "shown"),
    [
        # A JPEG names its size after its other parts, such as a preview of itself.
        ("a.jpg", jpeg(1600, 900), "", ' width="1600" height="900"'),
        ("a.jpg", jpeg(1600, 900, 0xC0), ' width="400"', ' width="400" height="225"'),
        # Its tables are no frame, and one that ends before its frame has no size.
        (
            "a.jpg",
            jpeg(8, 4, before=b"\xff\xc4" + struct.pack(">H", 9) + bytes(7)),
            "",
            ' width="8" height="4"',
        ),
        ("a.jpg", jpeg(8, 4)[:3000], "", ""),
        # A width that is a part of the column, or no width, says nothing of the height.
        ("a.png", png(4, 2), ' width="50%"', ' width="50%"'),
        ("a.png", png(4, 2), ' width="auto"', ' width="auto"'),
        ("a.png", png(4, 2), ' width="20.4px"', ' width="20.4px" height="10"'),
        # A page that names the height keeps it, and a broken picture gets none.
        ("a.png", png(4, 2), ' height="20"', ' height="20"'),
        ("a.gif", b"GIF89a" + bytes(24), "", ""),
    ],
)
def test_a_picture_keeps_its_place_while_it_loads(
    tmp_path: Path, name: str, data: bytes, wide: str, shown: str
) -> None:
    html = f'<img src="{name}"{wide}>'

    assert pictures(tmp_path, html, {name: data}, page="guide.html") == (
        f'<img src="{name}"{shown} fetchpriority="high">'
    )


def test_the_picture_for_a_phone_keeps_its_own_place_while_it_loads(
    tmp_path: Path,
) -> None:
    # The browser took the shape of the wide picture for the tall one of a phone, and
    # everything below it moved once that one was there.
    html = (
        "<picture>"
        '<source media="(max-width: 600px)" srcset="phone.webp">'
        '<source media="(max-width: 900px)" srcset="gone.webp">'
        '<source media="print" srcset="phone.webp" width="1" height="2">'
        '<img src="wide.webp" alt="A">'
        "</picture>"
    )
    media = {"wide.webp": webp(960, 392), "phone.webp": webp(560, 1245)}

    assert pictures(tmp_path, html, media, page="guide.html") == (
        "<picture>"
        '<source media="(max-width: 600px)" srcset="phone.webp" width="560" height="1245">'
        '<source media="(max-width: 900px)" srcset="gone.webp">'
        '<source media="print" srcset="phone.webp" width="1" height="2">'
        '<img src="wide.webp" alt="A" width="960" height="392" fetchpriority="high">'
        "</picture>"
    )


def noisy(mode: str = "RGBA", **options: Any) -> bytes:
    """A PNG that is large enough for a WebP in its place, with colours under pixels
    that are transparent."""
    image = Image.frombytes("RGBA", (64, 64), os.urandom(64 * 64 * 4)).convert(mode)
    data = io.BytesIO()
    image.save(data, "PNG", **options)
    return data.getvalue()


def shown_in(root: Path, module: Any, html: str, names: tuple[str, ...]) -> Any:
    """The content of a page that shows files of docs/ in the repository at root, and
    the files of the website, once the hooks have waited for the pictures."""
    docs = root / "docs"
    files = [File(name, str(docs), str(root / "site"), False) for name in names]
    settings = config(root / "site")
    settings.config_file_path = str(root / "mkdocs.yml")
    settings.docs_dir, settings.use_directory_urls = str(docs), False
    page = SimpleNamespace(
        file=SimpleNamespace(src_uri="guide.md", dest_uri="guide.html"), meta={}
    )
    html = module.on_page_content(html, page, settings, files)
    module.on_env(None, settings, files)
    return html, {file.dest_uri: file.abs_src_path for file in files}


def test_a_page_shows_a_large_png_as_a_webp_with_the_same_pixels(
    tmp_path: Path,
) -> None:
    docs = tmp_path / "docs/images"
    docs.mkdir(parents=True)
    names = ("images/a.png", "images/b.dark.png", "images/small.png", "images/a.webp")
    (docs / "a.png").write_bytes(noisy(icc_profile=b"profile"))
    (docs / "b.dark.png").write_bytes((docs / "a.png").read_bytes())
    (docs / "small.png").write_bytes(png())
    (docs / "a.webp").write_bytes(webp(4, 2))
    html = (
        '<img src="images/a.png" alt="A"><img src="images/b.dark.png#only-dark">'
        '<img src="images/small.png"><img src="images/a.webp"><img src="gone.png">'
        '<img src="images/a.png">'
    )
    module = hooks()

    shown, files = shown_in(tmp_path, module, html, names)

    size = 'width="64" height="64"'
    lazy = 'loading="lazy" decoding="async"'
    assert shown == (
        f'<img src="images/a.png.webp" alt="A" {size} fetchpriority="high">'
        f'<img src="images/b.dark.png.webp#only-dark" {size} {lazy}>'
        f'<img src="images/small.png" width="4" height="2" {lazy}>'
        f'<img src="images/a.webp" width="4" height="2" {lazy}>'
        f'<img src="gone.png" {lazy}>'
        f'<img src="images/a.png.webp" {size} {lazy}>'
    )
    # The PNG stays for the links that lead to it, and two equal ones share one WebP.
    assert files["images/a.png"] == str(docs / "a.png")
    made = Path(files["images/a.png.webp"])
    assert files["images/b.dark.png.webp"] == str(made)
    assert made.parent == tmp_path / ".cache/plugin/blueprint/pictures"
    assert [path.name for path in made.parent.iterdir()] == [made.name]
    with Image.open(docs / "a.png") as before, Image.open(made) as after:
        assert after.format == "WEBP"
        assert after.convert("RGBA").tobytes() == before.convert("RGBA").tobytes()
        assert after.info["icc_profile"] == b"profile"
    # The next build takes it from the cache.
    made.write_bytes(b"kept")
    shown_in(tmp_path, hooks(), html, names)
    assert made.read_bytes() == b"kept"


def test_a_png_that_a_webp_cant_hold_stays_a_png(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    frame = Image.frombytes("RGB", (64, 64), os.urandom(64 * 64 * 3))
    frame.save(docs / "moves.png", save_all=True, append_images=[frame.rotate(90)])
    Image.frombytes("I;16", (99, 99), os.urandom(99 * 99 * 2)).save(docs / "deep.png")
    Image.frombytes("L", (1, 16_384), os.urandom(16_384)).save(docs / "long.png")
    names = ("moves.png", "deep.png", "long.png")
    for name in names:
        assert (docs / name).stat().st_size > steps.HEAVY
        shown, files = shown_in(tmp_path, hooks(), f'<img src="{name}">', names)
        assert f'src="{name}"' in shown
        assert set(files) == set(names)


def test_a_picture_that_makes_no_webp_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "docs").mkdir()
    broken = tmp_path / "docs/a.png"
    broken.write_bytes(noisy()[:-5000])

    shown_in(tmp_path, hooks(), '<img src="a.png">', ("a.png",))

    [record] = caplog.records
    assert record.levelname == "WARNING"
    assert record.getMessage().startswith(f"Couldn't make the WebP of {broken}: ")
    assert not list((tmp_path / ".cache/plugin/blueprint/pictures").glob("*.webp"))


def test_without_pillow_a_page_keeps_its_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/a.png").write_bytes(noisy())
    module = hooks()
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda name: None)

    shown, files = shown_in(tmp_path, module, '<img src="a.png">', ("a.png",))

    assert shown == '<img src="a.png" width="64" height="64" fetchpriority="high">'
    assert set(files) == {"a.png"}


def test_a_picture_that_says_how_it_loads_stays_as_it_is(tmp_path: Path) -> None:
    html = (
        '<img src="images/hero.png" loading="eager" alt="Hero">'
        '<img src="data:image/png;base64,iVBOR" alt="Dot">'
        '<img src="/images/hero.png" alt="Root">'
        '<img alt="Empty">'
    )

    assert pictures(tmp_path, html, {"images/hero.png": png()}) == (
        '<img src="images/hero.png" loading="eager" alt="Hero">'
        '<img src="data:image/png;base64,iVBOR" alt="Dot" loading="lazy"'
        ' decoding="async">'
        '<img src="/images/hero.png" alt="Root" loading="lazy" decoding="async">'
        '<img alt="Empty" loading="lazy" decoding="async">'
    )


def test_a_picture_for_each_scheme_follows_the_switch_of_the_website(
    tmp_path: Path,
) -> None:
    media = {"images/settings.png": png(), "images/settings.dark.png": png()}
    html = f"<p>{themed_picture('../images/settings.png', '../images/settings.dark.png')}</p>"

    assert pictures(tmp_path, html, media, page="de/guide.html") == (
        '<p><img src="../images/settings.png#only-light" alt="The settings"'
        ' width="4" height="2" loading="lazy" decoding="async">'
        '<img src="../images/settings.dark.png#only-dark" alt="The settings"'
        ' width="4" height="2" loading="lazy" decoding="async"></p>'
    )


def test_a_translated_page_leads_its_html_pictures_from_its_source(
    tmp_path: Path,
) -> None:
    media = {
        "images/a.png": png(),
        "images/a.dark.png": png(),
        "images/b.png": png(),
        "images/c.gif": gif(),
        "images/c.mp4": b"",
    }
    # MkDocs leaves the paths of HTML as guide.de.md names them, from docs/.
    html = (
        f"{themed_picture('images/a.png', 'images/a.dark.png', alt='A')}"
        '<img src="images/b.png?v=2#top" alt="B"><img src="images/c.gif" alt="C">'
    )

    assert pictures(tmp_path, html, media, "de/guide.html", "guide.de.md") == (
        '<img src="../images/a.png#only-light" alt="A" width="4" height="2"'
        ' loading="lazy" decoding="async">'
        '<img src="../images/a.dark.png#only-dark" alt="A" width="4" height="2"'
        ' loading="lazy" decoding="async">'
        '<img src="../images/b.png?v=2#top" alt="B" width="4" height="2"'
        ' loading="lazy" decoding="async">'
        '<video class="blueprint-video" src="../images/c.mp4" width="6" height="3"'
        ' controls muted loop playsinline preload="none" loading="lazy" aria-label="C"></video>'
    )


def test_a_readme_names_the_pictures_of_both_schemes_from_the_root(
    tmp_path: Path,
) -> None:
    media = {"images/a.png": png(), "images/a.dark.png": png()}
    # Both sources, as GitHub documents it, and a <picture> without a source.
    html = (
        "<picture>"
        '<source type="image/avif" srcset="docs/images/a.avif">'
        '<source media="(prefers-color-scheme: light)" srcset="docs/images/a.png 1x">'
        '<source media="(prefers-color-scheme:dark)" srcset="docs/images/a.dark.png">'
        '<img src="docs/images/fallback.png" alt="A">'
        "</picture>"
        '<picture><img src="https://example.com/b.png" alt="B"></picture>'
        "<picture></picture>"
    )

    assert pictures(tmp_path, html, media, page="decisions/0001.html") == (
        '<img src="../images/a.png#only-light" alt="A" width="4" height="2"'
        ' loading="lazy" decoding="async">'
        '<img src="../images/a.dark.png#only-dark" alt="A" width="4" height="2"'
        ' loading="lazy" decoding="async">'
        '<picture><img src="https://example.com/b.png" alt="B" loading="lazy"'
        ' decoding="async"></picture><picture></picture>'
    )


def test_a_picture_of_a_scheme_that_the_website_lacks_keeps_its_path(
    tmp_path: Path,
) -> None:
    html = themed_picture(
        "docs/images/gone.png", "https://example.com/dark.png", alt="Gone"
    )

    assert pictures(tmp_path, html, {}) == (
        '<img src="docs/images/gone.png#only-light" alt="Gone" loading="lazy"'
        ' decoding="async">'
        '<img src="https://example.com/dark.png#only-dark" alt="Gone"'
        ' loading="lazy" decoding="async">'
    )


def test_a_gif_with_a_video_beside_it_plays_as_the_video(tmp_path: Path) -> None:
    media = {
        "images/copy.gif": gif(1320, 720),
        "images/copy.mp4": b"\0\0\0\x20ftypisom",
        "images/copy.webp": webp(4, 2),
        "images/copy.png": png(),
    }
    html = '<p><img alt="copier copy in the terminal" title="A copy" src="../images/copy.gif"></p>'

    assert pictures(tmp_path, html, media, page="de/index.html") == (
        '<p><video class="blueprint-video" src="../images/copy.mp4"'
        ' poster="../images/copy.webp" width="1320" height="720" controls muted'
        ' loop playsinline preload="none" loading="lazy" aria-label="copier copy in the terminal"'
        ' title="A copy"></video></p>'
    )


def test_a_video_takes_a_png_until_it_plays_or_shows_nothing(tmp_path: Path) -> None:
    media = {
        "a.gif": b"no GIF after all",
        "a.mp4": b"",
        "a.png": png(),
        "b.gif": gif(),
        "b.mp4": b"",
    }
    html = '<img src="a.gif" alt="A"><img src="b.gif">'

    assert pictures(tmp_path, html, media, page="index.html") == (
        '<video class="blueprint-video" src="a.mp4" poster="a.png" controls muted'
        ' loop playsinline preload="none" loading="lazy" aria-label="A"></video>'
        '<video class="blueprint-video" src="b.mp4" width="6" height="3" controls'
        ' muted loop playsinline preload="none" loading="lazy"></video>'
    )


def test_a_gif_of_each_scheme_plays_as_the_video_of_that_scheme(tmp_path: Path) -> None:
    media = {
        "images/a.gif": gif(),
        "images/a.mp4": b"",
        "images/a.webp": webp(6, 3),
        "images/a.dark.gif": gif(),
        "images/a.dark.mp4": b"",
    }
    html = themed_picture("images/a.gif", "images/a.dark.gif", alt="A")

    assert pictures(tmp_path, html, media) == (
        '<video class="blueprint-video blueprint-only-light" src="images/a.mp4"'
        ' poster="images/a.webp" width="6" height="3" controls muted loop playsinline'
        ' preload="none" loading="lazy" aria-label="A"></video>'
        '<video class="blueprint-video blueprint-only-dark" src="images/a.dark.mp4"'
        ' width="6" height="3" controls muted loop playsinline preload="none" loading="lazy"'
        ' aria-label="A"></video>'
    )


def test_a_scheme_without_a_video_keeps_its_gif_beside_the_video_of_the_other(
    tmp_path: Path,
) -> None:
    media = {"a.gif": gif(), "a.mp4": b"", "a.dark.gif": gif()}
    html = themed_picture("a.gif", "a.dark.gif", alt="A")

    assert pictures(tmp_path, html, media) == (
        '<video class="blueprint-video blueprint-only-light" src="a.mp4" width="6"'
        ' height="3" controls muted loop playsinline preload="none" loading="lazy" aria-label="A">'
        '</video><img src="a.dark.gif#only-dark" alt="A" width="6" height="3"'
        ' loading="lazy" decoding="async">'
    )


@pytest.mark.parametrize(
    ("given", "style"),
    [
        ('width="396"', ' style="width:396px"'),
        ('width="396px"', ' style="width:396px"'),
        ('width=" 39.5"', ' style="width:39.5px"'),
        ('width="50%"', ' style="width:50%"'),
        ('width="auto"', ""),
        ('width=""', ""),
        ('height="200"', ""),
    ],
)
def test_a_video_is_as_wide_as_its_picture_says(
    tmp_path: Path, given: str, style: str
) -> None:
    # The size of the file stays, for the shape of the video before it loads.
    assert pictures(
        tmp_path, f'<img src="a.gif" {given}>', {"a.gif": gif(), "a.mp4": b""}
    ) == (
        f'<video class="blueprint-video" src="a.mp4" width="6" height="3"{style}'
        ' controls muted loop playsinline preload="none" loading="lazy"></video>'
    )


def test_a_video_of_each_scheme_is_as_wide_as_their_picture_says(
    tmp_path: Path,
) -> None:
    media = {"a.gif": gif(), "a.mp4": b"", "a.dark.gif": gif(), "a.dark.mp4": b""}
    html = (
        '<picture><source media="(prefers-color-scheme: dark)" srcset="a.dark.gif">'
        '<img src="a.gif" width="396"></picture>'
    )

    assert pictures(tmp_path, html, media).count(' style="width:396px"') == 2


def test_the_stylesheet_shows_a_video_as_its_gif() -> None:
    css = (ROOT / ".github/mkdocs-blueprint.css").read_text(encoding="utf-8")
    # In the other scheme it hides, as Material hides a picture with #only-dark.
    assert (
        '[data-md-color-scheme="default"] .md-typeset video.blueprint-only-dark,\n'
        '[data-md-color-scheme="slate"] .md-typeset video.blueprint-only-light {\n'
        "  display: none;\n"
        "}"
    ) in css
    # No wider than the GIF, whose size the attributes name, or than the column.
    assert (
        ".md-typeset video.blueprint-video {\n"
        "  display: block;\n"
        "  height: auto;\n"
        "  max-width: 100%;\n"
        "}"
    ) in css
    # The whole column only when the website can't read the size of the GIF.
    assert ".md-typeset video.blueprint-video:not([width]) {\n  width: 100%;\n}" in css


def test_a_gif_without_a_video_stays_a_gif(tmp_path: Path) -> None:
    html = '<img src="images/a.gif" alt="A"><img src="images/b.png" alt="B">'
    media = {"images/a.gif": gif(), "images/b.png": png(), "images/b.mp4": b""}

    assert pictures(tmp_path, html, media) == (
        '<img src="images/a.gif" alt="A" width="6" height="3" fetchpriority="high">'
        '<img src="images/b.png" alt="B" width="4" height="2" loading="lazy"'
        ' decoding="async">'
    )


# A file of the repository on main, as a README names a picture so that it shows
# wherever the README does, such as on PyPI or in the store of an app.
MAIN = "https://github.com/Owner/demo/raw/main"
REPOSITORY = "https://github.com/Owner/demo"
CHECKOUT = "assets/images/repository"


def checkout(
    root: Path, tracked: dict[str, bytes], untracked: dict[str, bytes] | None = None
) -> Path:
    """A repository in root with the tracked files, which git adds, and the
    untracked ones beside them."""
    for name, data in {**tracked, **(untracked or {})}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    for arguments in (["init", "--quiet"], ["add", "--", *tracked]):
        subprocess.run(["git", *arguments], cwd=root, check=True, capture_output=True)
    return root


def from_main(
    root: Path,
    html: str,
    page: str = "index.html",
    *,
    files: list[File] | None = None,
    repo_url: str | None = REPOSITORY,
) -> tuple[str, list[File]]:
    """The content of a page of the website of the repository in root after the
    hook, and the files of the website then: the files of docs/ and the page, from
    the same path as Markdown, unless files are given."""
    docs = root / "docs"
    docs.mkdir(exist_ok=True)
    if files is None:
        files = [
            File(
                path.relative_to(docs).as_posix(), str(docs), str(root / "site"), False
            )
            for path in sorted(docs.rglob("*"))
            if path.is_file()
        ]
    shown = File(page.replace(".html", ".md"), str(docs), str(root / "site"), False)
    shown.dest_uri = page
    files.append(shown)
    config = SimpleNamespace(
        config_file_path=str(root / "mkdocs.yml"),
        docs_dir=str(docs),
        site_dir=str(root / "site"),
        use_directory_urls=False,
        repo_url=repo_url,
        plugins={},
    )
    result: str = hooks().on_page_content(
        html, page=SimpleNamespace(file=shown, meta={}), config=config, files=files
    )
    return result, files


def served(files: list[File]) -> dict[str, str | None]:
    """The files of the checkout that the website serves, by their paths there."""
    return {
        file.dest_uri: file.abs_src_path
        for file in files
        if file.dest_uri.startswith(f"{CHECKOUT}/")
    }


def test_a_picture_that_a_readme_shows_from_main_comes_from_the_checkout(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A pull request that adds a screenshot shows it on the website too: the privacy
    # plugin would download it from main, which doesn't have it yet, and fail the
    # strict build. A picture of docs/ is the one that the website has already.
    root = checkout(
        tmp_path,
        {
            "screenshots/new.png": png(8, 4),
            "screenshots/new-dark.png": png(8, 4),
            "docs/images/a.png": png(),
        },
    )
    html = (
        f'<p><img alt="New" src="{MAIN}/screenshots/new.png"></p>\n'
        + themed_picture(
            f"{MAIN}/screenshots/new.png", f"{MAIN}/screenshots/new-dark.png"
        )
        + '\n<p><img alt="Docs" src="https://raw.githubusercontent.com/owner/Demo/'
        'refs/heads/main/docs/images/a.png"></p>'
    )

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        shown, files = from_main(root, html, page="de/index.html")

    folder = f"../{CHECKOUT}/screenshots"
    assert shown == (
        f'<p><img alt="New" src="{folder}/new.png" width="8" height="4"'
        ' fetchpriority="high"></p>\n'
        f'<img src="{folder}/new.png#only-light" alt="The settings" width="8"'
        ' height="4" loading="lazy" decoding="async">'
        f'<img src="{folder}/new-dark.png#only-dark" alt="The settings" width="8"'
        ' height="4" loading="lazy" decoding="async">\n'
        '<p><img alt="Docs" src="../images/a.png" width="4" height="2"'
        ' loading="lazy" decoding="async"></p>'
    )
    # Each picture once, from its file in the checkout, and no file of docs/ in
    # its place, whose path in docs/ may be the same.
    assert served(files) == {
        f"{CHECKOUT}/screenshots/new.png": str(root / "screenshots/new.png"),
        f"{CHECKOUT}/screenshots/new-dark.png": str(root / "screenshots/new-dark.png"),
    }
    assert all(
        file.src_uri == file.dest_uri
        for file in files
        if file.dest_uri.startswith(f"{CHECKOUT}/")
    )
    assert {file.site for file in files} == {(str(root / "site"), False)}
    assert caplog.records == []


@pytest.mark.parametrize(
    "address",
    [
        f"{MAIN}/screenshots/new.png",
        "https://github.com/owner/DEMO/raw/HEAD/screenshots/new.png",
        f"{REPOSITORY}/raw/refs/heads/main/screenshots/new.png",
        f"{REPOSITORY}/blob/main/screenshots/new.png?raw=true",
        "https://raw.githubusercontent.com/Owner/demo/main/screenshots/./new.png",
        "https://raw.githubusercontent.com/Owner/demo/main/screenshots/new.png#top",
    ],
)
def test_every_address_of_a_file_on_main_leads_to_the_checkout(
    tmp_path: Path, address: str
) -> None:
    root = checkout(tmp_path, {"screenshots/new.png": png()})

    shown, _ = from_main(root, f'<img src="{address}" alt="New">')

    ending = "#top" if address.endswith("#top") else ""
    assert shown == (
        f'<img src="{CHECKOUT}/screenshots/new.png{ending}" alt="New" width="4"'
        ' height="2" fetchpriority="high">'
    )


@pytest.mark.parametrize(
    ("address", "repo_url"),
    [
        # Another repository, a release, the page of the file and no file at all.
        ("https://github.com/Owner/other/raw/main/new.png", REPOSITORY),
        (f"{REPOSITORY}/raw/v1.0.0/new.png", REPOSITORY),
        (f"{REPOSITORY}/blob/main/new.png", REPOSITORY),
        (f"{REPOSITORY}/raw/main", REPOSITORY),
        (f"{REPOSITORY}/raw/main/", REPOSITORY),
        ("https://raw.githubusercontent.com/Owner/demo", REPOSITORY),
        # Out of the checkout.
        (f"{REPOSITORY}/raw/main/../other/raw/main/new.png", REPOSITORY),
        (f"{REPOSITORY}/raw/main//etc/new.png", REPOSITORY),
        (f"{REPOSITORY}/raw/main/..", REPOSITORY),
        # Other servers.
        ("http://github.com/Owner/demo/raw/main/new.png", REPOSITORY),
        ("https://example.com/Owner/demo/raw/main/new.png", REPOSITORY),
        # A website of a repository elsewhere, or of no repository.
        (f"{MAIN}/new.png", "https://gitlab.com/Owner/demo"),
        (f"{MAIN}/new.png", "https://github.com/Owner"),
        (f"{MAIN}/new.png", None),
    ],
)
def test_a_picture_from_elsewhere_stays_as_it_is(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    address: str,
    repo_url: str | None,
) -> None:
    root = checkout(tmp_path, {"new.png": png()})
    html = f'<img src="{address}" alt="New" loading="lazy">'

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        shown, files = from_main(root, html, repo_url=repo_url)

    assert (shown, served(files), caplog.records) == (html, {}, [])


def test_the_repository_of_the_website_is_found_by_its_address(tmp_path: Path) -> None:
    root = checkout(tmp_path, {"new.png": png()})
    html = f'<img src="{MAIN}/new.png" alt="New">'

    for repo_url in (f"{REPOSITORY}/", "https://GitHub.com/Owner/demo.git"):
        shown, _ = from_main(root, html, repo_url=repo_url)
        assert f'src="{CHECKOUT}/new.png"' in shown


def test_a_source_of_a_picture_comes_from_the_checkout_too(tmp_path: Path) -> None:
    # A <picture> with a source for another format and its densities, and no
    # source for a scheme, stays a <picture>.
    root = checkout(tmp_path, {"a.webp": webp(4, 2), "a@2x & 1.webp": webp(8, 4)})
    html = (
        "<picture>"
        f'<source type="image/webp" srcset="{MAIN}/a.webp 1x, {MAIN}/a@2x%20&amp;%201.webp 2x,">'
        '<source srcset="">'
        '<img src="https://example.com/a.png" alt="A">'
        "</picture>"
    )

    shown, files = from_main(root, html)

    assert shown == (
        "<picture>"
        f'<source type="image/webp" srcset="{CHECKOUT}/a.webp 1x,'
        f' {CHECKOUT}/a@2x%20%26%201.webp 2x, " width="4" height="2">'
        '<source srcset="">'
        '<img src="https://example.com/a.png" alt="A" fetchpriority="high">'
        "</picture>"
    )
    assert list(served(files)) == [f"{CHECKOUT}/a.webp", f"{CHECKOUT}/a@2x & 1.webp"]


def test_a_picture_of_two_pages_comes_from_the_checkout_once(tmp_path: Path) -> None:
    root = checkout(tmp_path, {"screenshots/new.png": png()})
    html = f'<img src="{MAIN}/screenshots/new.png" alt="New">'

    _, files = from_main(root, html, page="guide.html")
    shown, files = from_main(root, html, page="de/guide.html", files=files)

    assert f'src="../{CHECKOUT}/screenshots/new.png"' in shown
    assert len(served(files)) == 1


def test_a_gif_from_main_plays_as_the_video_beside_it_in_the_checkout(
    tmp_path: Path,
) -> None:
    root = checkout(
        tmp_path,
        {"demo.gif": gif(), "demo.mp4": b"\0", "demo.png": png()},
        {"demo.webp": webp(4, 2)},
    )

    shown, files = from_main(root, f'<p><img alt="Demo" src="{MAIN}/demo.gif"></p>')

    assert shown == (
        f'<p><video class="blueprint-video" src="{CHECKOUT}/demo.mp4"'
        f' poster="{CHECKOUT}/demo.png" width="6" height="3" controls muted loop'
        ' playsinline preload="none" loading="lazy" aria-label="Demo"></video></p>'
    )
    # The poster that git doesn't track stays out, as main won't have it.
    assert sorted(served(files)) == [
        f"{CHECKOUT}/demo.gif",
        f"{CHECKOUT}/demo.mp4",
        f"{CHECKOUT}/demo.png",
    ]


def test_a_picture_that_main_would_lack_fails_a_strict_build(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A screenshot that git doesn't track, one that is gone and a folder: on main,
    # each would be missing, which the privacy plugin, downloading them from main,
    # found only once main had lost them.
    root = checkout(tmp_path, {"screenshots/old.png": png()}, {"local.png": png()})
    paths = ("local.png", "gone.png", "screenshots")
    html = "".join(f'<img src="{MAIN}/{path}" alt="Missing">' for path in paths)

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        shown, files = from_main(root, html)

    assert all(f'src="{MAIN}/{path}"' in shown for path in paths)
    assert served(files) == {}
    assert [record.getMessage() for record in caplog.records] == [
        f"index.md shows {MAIN}/{path}, a file that git doesn't track in the "
        "repository, so that the picture would be missing on main: add it with "
        "git add, or correct its address."
        for path in paths
    ]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows makes no symbolic link")
def test_a_link_out_of_the_checkout_is_not_served(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A symbolic link that git tracks, to a file outside the repository, which
    # the website would publish.
    (tmp_path / "secret.png").write_bytes(png())
    root = tmp_path / "repository"
    root.mkdir()
    (root / "new.png").symlink_to(tmp_path / "secret.png")
    checkout(root, {})
    subprocess.run(["git", "add", "new.png"], cwd=root, check=True)

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        _, files = from_main(root, f'<img src="{MAIN}/new.png" alt="New">')

    assert served(files) == {}
    assert "a file that git doesn't track" in caplog.text


@pytest.mark.skipif(sys.platform == "win32", reason="Windows makes no symbolic link")
def test_a_video_beside_a_gif_that_links_out_of_the_checkout_is_not_served(
    tmp_path: Path,
) -> None:
    # The video beside a GIF that git tracks is a symbolic link to a file outside
    # the repository, which the website would publish with the GIF.
    (tmp_path / "secret.mp4").write_bytes(b"video")
    root = tmp_path / "repository"
    root.mkdir()
    (root / "demo.mp4").symlink_to(tmp_path / "secret.mp4")
    checkout(root, {"demo.gif": gif()})
    subprocess.run(["git", "add", "demo.mp4"], cwd=root, check=True)

    shown, files = from_main(root, f'<img src="{MAIN}/demo.gif" alt="Demo">')

    assert f'src="{CHECKOUT}/demo.gif"' in shown
    assert "<video" not in shown
    assert sorted(served(files)) == [f"{CHECKOUT}/demo.gif"]


def test_a_folder_beside_a_gif_is_not_served_as_its_video(tmp_path: Path) -> None:
    # git tracks a file in a folder named like the video beside the GIF, which
    # the website can't serve as a file.
    root = checkout(tmp_path, {"demo.gif": gif(), "demo.mp4/notes.txt": b"notes"})

    shown, files = from_main(root, f'<img src="{MAIN}/demo.gif" alt="Demo">')

    assert "<video" not in shown
    assert sorted(served(files)) == [f"{CHECKOUT}/demo.gif"]


@pytest.mark.parametrize("command", [("no-such-git-of-the-test",), ("git", "--no")])
def test_without_git_a_picture_from_main_stays_a_download(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    command: tuple[str, ...],
) -> None:
    # Without git, or outside a repository, the website can't tell what main will
    # have, and the privacy plugin downloads the picture from there, as before.
    module = hooks()
    monkeypatch.setattr(module.website, "TRACKED", command)
    root = checkout(tmp_path, {"new.png": png()})
    html = f'<img src="{MAIN}/new.png" alt="New" loading="lazy">'
    page = File("index.md", str(root / "docs"), str(root / "site"), False)
    config = SimpleNamespace(
        config_file_path=str(root / "mkdocs.yml"),
        docs_dir=str(root / "docs"),
        site_dir=str(root / "site"),
        use_directory_urls=False,
        repo_url=REPOSITORY,
        plugins={},
    )

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        shown = module.on_page_content(
            html, page=SimpleNamespace(file=page, meta={}), config=config, files=[page]
        )

    assert (shown, caplog.records) == (html, [])


def test_the_size_of_a_picture_comes_from_its_first_bytes(tmp_path: Path) -> None:
    hooks()
    kinds = {
        "a.png": png(7, 3),
        "a.gif": gif(5, 9),
        "lossy.webp": webp(33, 17, quality=50),
        "lossless.webp": webp(31, 19, lossless=True),
        "moving.webp": webp(
            30, 20, save_all=True, append_images=[Image.new("RGB", (30, 20))]
        ),
        "a.svg": b"<svg width='3' height='4'/>",
        "diagram.svg": svg(),
        "prolog.svg": b'<?xml version="1.0"?>\n<svg height = "20px" width="10px">',
        "wide.svg": b'<svg width="100%" height="40">',
        "plain.svg": b'<svg viewBox="0 0 3 4">',
        "short.webp": b"RIFF\0\0\0\0WEBPVP8 ",
        "sound.wav": b"RIFF\0\0\0\0WAVEfmt " + bytes(20),
        "other.webp": b"RIFF\0\0\0\0WEBPALPH" + bytes(20),
    }
    for name, data in kinds.items():
        (tmp_path / name).write_bytes(data)

    found = {name: steps.size(str(tmp_path / name)) for name in kinds}

    assert found == {
        "a.png": (7, 3),
        "a.gif": (5, 9),
        "lossy.webp": (33, 17),
        "lossless.webp": (31, 19),
        "moving.webp": (30, 20),
        "a.svg": (3, 4),
        "diagram.svg": (651, 1015),
        "prolog.svg": (10, 20),
        "wide.svg": None,
        "plain.svg": None,
        "short.webp": None,
        "sound.wav": None,
        "other.webp": None,
    }


def test_a_strict_build_fails_when_a_plugin_takes_pictures_out_of_a_page(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # The lightbox wrapped each picture in its link with selectolax 1.0.0 and 1.0.1
    # and took both out of the page.
    module = hooks()
    html = '<p><img src="images/a.png" alt="A"><img src="images/b.png" alt="B"></p>'
    page = SimpleNamespace(
        file=File("guide.md", str(tmp_path / "docs"), "site", False), meta={}
    )
    page.file.dest_uri = "guide.html"
    config = SimpleNamespace(
        repo_url=None,
        config_file_path="mkdocs.yml",
        docs_dir=str(tmp_path / "docs"),
        plugins={},
        site_url="",
    )
    module.on_page_content(html, page=page, config=config, files=[page.file])
    wrapped = '<p><a class="glightbox" href="images/a.png"><img src="images/a.png"></a>'
    assert module.BUILT.images == {"guide.html": ["a.png", "b.png"]}

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        module.on_post_page(f"<html><body>{wrapped}</p></body></html>", page, config)

    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    # It names the picture that is gone.
    assert (
        "guide.md: a plugin took 1 of its 2 picture(s) out of the page (b.png), such "
        "as mkdocs-glightbox" in caplog.text
    )
    assert module.BUILT.images == {}
    # A page that keeps them, and one that the hook saw no content of.
    caplog.clear()
    module.on_page_content(html, page=page, config=config, files=[page.file])
    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        module.on_post_page(f"<html><body>{html}</body></html>", page, config)
        module.on_post_page("<html><body></body></html>", page, config)
    assert caplog.records == []
    # The logo of the theme in the header makes up for no picture of the content.
    logo = '<img src="assets/logo.png" alt="Logo">'
    themed = (
        f"<html><body><header>{logo}</header>"
        f'<article class="md-content__inner md-typeset">{wrapped}</p></article>'
        f"<nav>{logo}</nav></body></html>"
    )
    module.on_page_content(html, page=page, config=config, files=[page.file])
    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        module.on_post_page(themed, page, config)
    assert "a plugin took 1 of its 2 picture(s) out of the page (b.png)" in caplog.text
    # A picture that a plugin renamed, as the privacy plugin downloads one of another
    # server, is one of those that may be gone.
    caplog.clear()
    external = (
        '<p><img src="https://example.org/a.png?v=1" alt="A">'
        '<img src="https://example.org/b.png" alt="B"></p>'
    )
    downloaded = '<p><img src="assets/external/example.org/a.1a2b3c4d.png" alt="A">'
    module.on_page_content(external, page=page, config=config, files=[page.file])
    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        module.on_post_page(f"<html><body>{downloaded}</p></body></html>", page, config)
    assert (
        "a plugin took 1 of its 2 picture(s) out of the page (among a.png, b.png), "
        "such as" in caplog.text
    )


def test_the_lightbox_wraps_each_picture_and_keeps_it() -> None:
    # The lock of the tools of the website takes a selectolax with which the
    # lightbox keeps every picture: 1.0.0 and 1.0.1 took them out of the page.
    lock = (ROOT / "stacks/docs/requirements-docs.txt").read_text(encoding="utf-8")
    pinned = re.search(r"^selectolax==(\S+) ", lock, re.M)
    assert pinned is not None
    assert pinned[1] not in ("1.0.0", "1.0.1")


def test_the_lightbox_shows_the_pictures_of_the_reader_s_scheme() -> None:
    settings = (ROOT / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")
    assert "\n  glightbox:\n    auto_themed: true\n" in settings
    # The scheme of the system first, so that a change of it shows on the next page.
    palette = settings.split("\n  palette:\n", 1)[1]
    assert palette.startswith('    - media: "(prefers-color-scheme)"\n')


# The search, the metadata and the dates of a page in its language

SITE = "https://example.org/demo/"


def bilingual(current: str = "en", *, search: bool = True, **more: Any) -> Any:
    """The parts of the configuration of a website in English and German that the
    hooks read, while the i18n plugin builds the language current."""
    languages = [
        SimpleNamespace(locale="en", default=True, build=True),
        SimpleNamespace(locale="de", default=False, build=True),
    ]
    plugins: dict[str, Any] = {
        "i18n": SimpleNamespace(
            config=SimpleNamespace(languages=languages), current_language=current
        )
    }
    if search:
        plugins["material/search"] = object()
    found = {"repo_url": None, "config_file_path": "mkdocs.yml", **more}
    return SimpleNamespace(site_url=SITE, plugins=plugins, **found)


def version(locale: str, url: str) -> Any:
    """A file of a version of a page, as the i18n plugin lists it."""
    return SimpleNamespace(locale=locale, url=url)


def page_of(
    url: str,
    *,
    locale: str = "en",
    meta: dict[str, Any] | None = None,
    **alternates: Any,
) -> Any:
    """A page of MkDocs at url, from a file in locale, with its versions."""
    src_uri = re.sub(r"^de/", "", url).replace(".html", ".md")
    file = SimpleNamespace(
        src_uri=src_uri,
        dest_uri=url,
        url=url,
        locale=locale,
        alternates=alternates,
        abs_src_path=f"docs/{src_uri}",
    )
    return SimpleNamespace(
        file=file,
        url=url,
        canonical_url=SITE + url,
        meta={} if meta is None else meta,
        update_date="2026-10-18",
    )


def test_the_search_leaves_out_the_sources_of_diagrams(tmp_path: Path) -> None:
    # A ```mermaid block of a project, which the website still draws live.
    html = (
        '<h1>Steps</h1>\n<pre class="mermaid"><code>flowchart TB\n'
        "    a --&gt; b\n</code></pre>"
    )

    assert pictures(tmp_path, html, {}) == html.replace(
        '<pre class="mermaid">', '<pre class="mermaid" data-search-exclude>'
    )


def test_the_website_shows_no_badges() -> None:
    html = (
        "<h1>Demo</h1>\n"
        '<p><a href="https://github.com/o/r/actions">'
        '<img alt="CI" src="https://github.com/o/r/actions/workflows/ci.yml/badge.svg">'
        "</a>\n"
        '<a href="https://scorecard.dev/viewer/">'
        '<img alt="Scorecard" src="https://api.scorecard.dev/projects/o/r/badge"></a>'
        "</p>\n"
        '<p>Text with <img alt="Shield" src="https://img.shields.io/badge/a-b"> in it.'
        "</p>\n"
        '<p><a href="https://example.org/"><img alt="Logo" src="https://example.org/'
        'logo.png"></a> <img alt="Card" src="images/card.png"></p>\n'
        '<p><img alt="REUSE" src="https://api.reuse.software/badge/github.com/o/r">'
        '<img alt="Coverage" src="https://codecov.io/gh/o/r/graph/badge.svg?t=1">'
        "</p>\n"
        # A row of badges in a block of HTML, as many READMEs on GitHub center them.
        '<p align="center">\n  <a href="https://github.com/o/r/actions"><img alt="CI" '
        'src="https://github.com/o/r/actions/workflows/ci.yml/badge.svg"></a>\n  '
        '<img alt="License" src="https://img.shields.io/badge/license-MIT-blue">\n'
        "</p>\n"
        '<p align="center"><img alt="Hero" src="images/hero.png"></p>\n'
    )
    # A button of My Home Assistant shows no status: it stays, with its link.
    button = (
        '<p><a href="https://my.home-assistant.io/redirect/hacs_repository/">'
        '<img alt="Open in HACS" '
        'src="https://my.home-assistant.io/badges/hacs_repository.svg"></a></p>\n'
    )

    assert steps.without_badges(html + button) == (
        "<h1>Demo</h1>\n"
        "<p>Text with  in it.</p>\n"
        '<p><a href="https://example.org/"><img alt="Logo" src="https://example.org/'
        'logo.png"></a> <img alt="Card" src="images/card.png"></p>\n'
        '<p align="center"><img alt="Hero" src="images/hero.png"></p>\n' + button
    )


def test_a_page_describes_itself_with_its_first_paragraph() -> None:
    module = hooks()
    html = (
        '<div class="admonition"><p class="admonition-title">Note</p></div>\n'
        '<p><a href="ci.html"><img alt="CI" src="ci.png"></a></p>\n'
        "<p>The <strong>guide</strong> says &quot;why&quot; &amp;\n how.</p>\n"
        "<p>More.</p>"
    )
    guide = page_of("guide.html")
    own = page_of("security.html", meta={"description": "Its own."})
    homes = [page_of("index.html"), page_of("de/index.html", locale="de")]
    empty = page_of("empty.html")

    for page in (guide, own, homes[0]):
        module.describe(page, html, SimpleNamespace(plugins={}))
    module.describe(homes[1], html, bilingual("de"))
    module.describe(empty, "<p><img alt='Only' src='a.png'></p>", bilingual())

    assert guide.meta == {"description": "The guide says 'why' & how."}
    # The line that leads to the version in another language describes nothing.
    switch = page_of("de/guide.html", locale="de")
    module.describe(
        switch,
        '<p><a href="README.md">English version</a> · <a href="x">Demo</a></p>\n'
        "<p>Die <a href='guide.html'>Anleitung</a>.</p>",
        bilingual("de"),
    )
    assert switch.meta == {"description": "Die Anleitung."}
    assert own.meta == {"description": "Its own."}
    assert [home.meta for home in homes] == [{}, {}]
    assert empty.meta == {}


def test_a_long_description_ends_after_a_word() -> None:
    hooks()
    text = "word " * 40

    assert steps.shorten("one two", 7) == "one two"
    assert steps.shorten("one two three", 9) == "one two…"
    assert steps.shorten("one, two three", 6) == "one…"
    assert len(steps.shorten(text, steps.DESCRIPTION)) <= steps.DESCRIPTION
    assert steps.DESCRIPTION == 160


def test_the_language_of_a_page_comes_from_its_path() -> None:
    found = hooks().Languages("en", ("de",), "en")

    assert [
        found.of(location)
        for location in (
            "guide.html",
            "de/guide.html",
            "de/",
            "de.html",
            # The pages of a project website in the search of its owner's website.
            "homedarts-for-autodarts/games.html",
            "homedarts-for-autodarts/de/games.html",
            "homedarts-for-autodarts/de.html",
        )
    ] == ["en", "de", "de", "en", "en", "de", "en"]
    assert found.versions("guide.html", "de") == ("de/guide.html",)
    assert found.versions("homedarts-for-autodarts/games.html", "de") == (
        "de/homedarts-for-autodarts/games.html",
        "homedarts-for-autodarts/de/games.html",
    )


def test_the_languages_of_a_website(tmp_path: Path) -> None:
    module = hooks()
    one = config(tmp_path, ("en", True, True), ("de", False, False))
    first = bilingual()
    first.plugins["i18n"].current_language = None

    assert module.languages(SimpleNamespace(plugins={})) is None
    assert module.languages(one) is None
    assert module.languages(bilingual("de")) == module.Languages("en", ("de",), "de")
    # The plugin names the language only once its on_config ran, after this hook's.
    assert module.languages(first) == module.Languages("en", ("de",), "en")


def test_the_switch_of_the_scheme_speaks_the_language_of_the_page() -> None:
    module = hooks()
    palette: list[dict[str, Any]] = [
        {"media": "(prefers-color-scheme)", "toggle": {"name": "Switch to light mode"}},
        {"scheme": "default", "toggle": {"name": "Switch to dark mode"}},
        {"scheme": "slate", "toggle": {"name": "Switch to the scheme of the system"}},
        {"scheme": "own", "toggle": {"name": "A name of the project", "icon": "x"}},
        {"scheme": "bare", "toggle": {"icon": "x"}},
        {"scheme": "none"},
    ]

    def names() -> list[str | None]:
        return [option.get("toggle", {}).get("name") for option in palette]

    def build(language: str, theme: dict[str, Any]) -> None:
        module.on_config(
            mkdocs_config(theme=theme, plugins=bilingual(language).plugins)
        )

    build("de", {"palette": palette})
    assert names() == [
        "Zum hellen Farbschema wechseln",
        "Zum dunklen Farbschema wechseln",
        "Zum Farbschema des Systems wechseln",
        "A name of the project",
        None,
        None,
    ]
    build("en", {"palette": palette})
    assert names() == [
        "Switch to light mode",
        "Switch to dark mode",
        "Switch to the scheme of the system",
        "A name of the project",
        None,
        None,
    ]
    # A palette of a single scheme names no switch.
    single = {"palette": {"scheme": "slate"}}
    build("de", single)
    assert single == {"palette": {"scheme": "slate"}}


# ------------------------------------------------- the header and the footer of a page


def owner_website(root: Path, funding: str | None = None, **more: Any) -> Any:
    """The configuration of the website of Owner/demo, whose mkdocs.yml is in root,
    with .github/FUNDING.yml when funding is given."""
    if funding is not None:
        (root / ".github").mkdir(parents=True, exist_ok=True)
        (root / ".github/FUNDING.yml").write_text(funding, encoding="utf-8")
    settings: dict[str, Any] = {
        "site_url": "https://owner.github.io/demo/",
        "repo_url": "https://github.com/Owner/demo",
        **more,
    }
    return mkdocs_config(root, **settings)


def footer(config: Any) -> Any:
    """The links in the footer that the hooks give the website of config."""
    hooks().on_config(config)
    return config.extra.get("social")


PROFILE = {
    "icon": "fontawesome/brands/github",
    "link": "https://github.com/Owner",
    "name": "Owner on GitHub",
}
PROJECTS = {
    "icon": "material/view-grid-outline",
    "link": "https://owner.github.io/",
    "name": "All projects of Owner",
}


def sponsor(account: str = "Owner") -> dict[str, str]:
    return {
        "icon": "octicons/heart-16",
        "link": f"https://github.com/sponsors/{account}",
        "name": f"Sponsor {account}",
    }


def test_the_footer_leads_to_the_owner_their_projects_and_sponsors(
    tmp_path: Path,
) -> None:
    funding = "# The sponsor button\ngithub: [Owner]\n"

    assert footer(owner_website(tmp_path, funding)) == [PROFILE, PROJECTS, sponsor()]


def test_the_website_of_the_owner_leads_to_no_website_of_itself(
    tmp_path: Path,
) -> None:
    hub = owner_website(
        tmp_path,
        "github: Owner\n",
        site_url="https://Owner.github.io",
        repo_url="https://github.com/Owner",
        edit_uri="https://github.com/Owner/owner.github.io/edit/main/docs/",
    )
    elsewhere = owner_website(tmp_path, site_url="https://docs.example.org/demo/")
    without_address = owner_website(tmp_path, site_url=None)

    assert footer(hub) == [PROFILE, sponsor()]
    # A website on a domain of its own or without an address may not be under the
    # website of the owner, so it leads to their profile only.
    assert footer(elsewhere) == [PROFILE, sponsor()]
    assert footer(without_address) == [PROFILE, sponsor()]


@pytest.mark.parametrize(
    ("funding", "links"),
    [
        (None, [PROFILE, PROJECTS]),
        ("github: [Maintainer, Owner]\n", [PROFILE, PROJECTS, sponsor("Maintainer")]),
        ("patreon: owner\n", [PROFILE, PROJECTS]),
        ("github: []\n", [PROFILE, PROJECTS]),
        ("github: [not an account]\n", [PROFILE, PROJECTS]),
        ("github: [42]\n", [PROFILE, PROJECTS]),
        ("- github\n", [PROFILE, PROJECTS]),
        ("github: [Owner\n", [PROFILE, PROJECTS]),
    ],
    ids=[
        "none",
        "first",
        "elsewhere",
        "empty",
        "no-account",
        "number",
        "list",
        "broken",
    ],
)
def test_the_sponsor_link_follows_the_sponsor_button(
    tmp_path: Path, funding: str | None, links: list[dict[str, str]]
) -> None:
    assert footer(owner_website(tmp_path, funding)) == links


@pytest.mark.parametrize(
    "address",
    [None, "https://gitlab.com/owner/demo", "https://github.com/", "ftp://github.com"],
)
def test_a_website_without_a_repository_on_github_has_no_links_of_its_own(
    tmp_path: Path, address: str | None
) -> None:
    config = owner_website(tmp_path, "github: [Owner]\n", repo_url=address)

    assert footer(config) is None
    assert config.extra == {}


@pytest.mark.parametrize("own", [[{"icon": "x", "link": "https://x.example"}], []])
def test_links_of_the_project_take_the_place_of_the_owner_s(
    tmp_path: Path, own: list[dict[str, str]]
) -> None:
    config = owner_website(tmp_path, "github: [Owner]\n", extra={"social": own})
    before = [dict(link) for link in own]

    assert footer(config) is own
    assert own == before


def test_the_footer_speaks_the_language_of_the_page(tmp_path: Path) -> None:
    module = hooks()
    config = owner_website(tmp_path, "github: [Owner]\n")

    def build(language: str) -> list[str]:
        config.plugins = bilingual(language).plugins
        module.on_config(config)
        return [link["name"] for link in config.extra["social"]]

    # The i18n plugin builds every further language after the default one, with
    # the configuration of the build before.
    assert build("en") == ["Owner on GitHub", "All projects of Owner", "Sponsor Owner"]
    assert build("de") == [
        "Owner auf GitHub",
        "Alle Projekte von Owner",
        "Owner sponsern",
    ]
    assert build("en")[0] == "Owner on GitHub"
    # A language without words of its own takes the English ones, and a website in
    # one language that of its theme.
    assert build("fr")[0] == "Owner sur GitHub"
    # A language without words here takes the English ones.
    assert build("it")[0] == "Owner on GitHub"
    german = owner_website(tmp_path, theme={"language": "de"})
    assert footer(german)[0]["name"] == "Owner auf GitHub"


def repository_link(facts: str = "", *, component: bool = False) -> str:
    """The link to the repository in the header and in the menu of a phone, as
    Material writes it, with the attribute that its script looks for, or as the
    hooks leave it, with the facts that they write."""
    attribute = ' data-md-component="source"' if component else ""
    return (
        '<a href="https://github.com/Owner/demo" title="Go to repository" '
        f'class="md-source"{attribute}>\n'
        '  <div class="md-source__icon md-icon">\n'
        '    <svg viewBox="0 0 496 512"><path d="M165.9 397.4"/></svg>\n'
        "  </div>\n"
        '  <div class="md-source__repository">\n'
        f"    Owner/demo{facts}\n"
        "  </div>\n"
        "</a>"
    )


def chrome(link: str) -> str:
    """A page with link in its header and in the menu of a phone."""
    return (
        "<html><head></head><body>"
        f'<header class="md-header"><div class="md-header__source">{link}</div>'
        "</header>"
        f'<nav class="md-nav"><div class="md-nav__source">{link}</div></nav>'
        "</body></html>"
    )


def facts(version: str) -> str:
    return (
        '<ul class="md-source__facts">'
        f'<li class="md-source__fact md-source__fact--version">{version}</li></ul>'
    )


def test_the_header_shows_the_version_and_asks_github_for_nothing() -> None:
    module = hooks()
    written = chrome(repository_link(component=True))
    one = SimpleNamespace(site_url=SITE, plugins={})

    module.BUILT.version = "v1.2.3"
    assert module.on_post_page(written, page_of("guide.html"), one) == chrome(
        repository_link(facts("v1.2.3"))
    )
    # Without a release, the link names only the repository.
    module.BUILT.version = ""
    assert module.on_post_page(written, page_of("guide.html"), one) == chrome(
        repository_link()
    )
    # The 404 page is a template of the theme, with the same header.
    assert module.on_post_template(written, "404.html", one) == chrome(
        repository_link()
    )
    assert module.on_post_template("<urlset/>", "sitemap.xml", one) == "<urlset/>"


def test_the_version_is_written_as_text() -> None:
    module = hooks()
    module.BUILT.version = "v1.0.0<b>"
    output = module.on_post_page(
        chrome(repository_link(component=True)),
        page_of("guide.html"),
        SimpleNamespace(site_url=SITE, plugins={}),
    )

    assert facts("v1.0.0&lt;b&gt;") in output


def tagged(root: Path, *tags: str) -> Path:
    """A repository in root with a commit for each tag, tagged with it, in order."""
    roles = ("AUTHOR", "COMMITTER")
    environment = {
        **os.environ,
        **{f"GIT_{role}_NAME": "Test" for role in roles},
        **{f"GIT_{role}_EMAIL": "test@example.com" for role in roles},
    }

    def git(*arguments: str) -> None:
        # The repository of the test signs nothing, whatever the configuration of
        # the machine asks for.
        subprocess.run(
            [
                "git",
                "-c",
                "commit.gpgSign=false",
                "-c",
                "tag.gpgSign=false",
                *arguments,
            ],
            cwd=root,
            check=True,
            capture_output=True,
            env=environment,
        )

    root.mkdir(parents=True, exist_ok=True)
    git("init", "--quiet")
    for tag in tags:
        git("commit", "--quiet", "--allow-empty", "--message", f"Release {tag}")
        git("tag", tag)
    git("commit", "--quiet", "--allow-empty", "--message", "After the release")
    return root


@pytest.mark.parametrize(
    ("tags", "version"),
    [
        (("v1.0.0", "v1.2.3", "v1.3.0-beta.1", "release-2"), "v1.2.3"),
        (("v0.1.0-beta.1",), ""),
        ((), ""),
    ],
    ids=["stable", "only-betas", "no-tags"],
)
def test_the_version_is_the_newest_stable_release_before_the_build(
    tmp_path: Path, tags: tuple[str, ...], version: str
) -> None:
    module = hooks()
    root = tagged(tmp_path / "demo", *tags)

    module.on_config(owner_website(root))

    assert module.BUILT.version == version


@pytest.mark.parametrize(
    ("manifest", "version"),
    [
        ('{".": "1.3.0"}', "v1.3.0"),
        ('{".": "0.0.0"}', "v1.2.3"),
        ('{".": "1.3.0-beta.1"}', "v1.2.3"),
        ('{".": 1}', "v1.2.3"),
        ('["1.3.0"]', "v1.2.3"),
        ("{", "v1.2.3"),
    ],
    ids=["released", "first", "beta", "number", "list", "broken"],
)
def test_the_commit_of_a_release_shows_its_version_before_its_tag_exists(
    tmp_path: Path, manifest: str, version: str
) -> None:
    # The Docs workflow builds the commit of a release while the release workflow
    # still signs its tag: the manifest of release-please already names it.
    module = hooks()
    root = tagged(tmp_path / "demo", "v1.2.3")
    (root / ".release-please-manifest.json").write_text(manifest, encoding="utf-8")

    module.on_config(owner_website(root))

    assert module.BUILT.version == version


def test_without_git_or_its_history_the_header_shows_no_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = hooks()
    # No folder above the website is a repository either.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    (tmp_path / "plain").mkdir()
    module.on_config(owner_website(tmp_path / "plain"))
    assert module.BUILT.version == ""

    tagged(tmp_path / "demo", "v1.2.3")
    monkeypatch.setenv("PATH", str(tmp_path / "plain"))
    module.on_config(owner_website(tmp_path / "demo"))
    assert module.BUILT.version == ""
    # A website without a repository has no link to one and no version, and one
    # whose link leads to the profile of its owner none of the website's own.
    monkeypatch.undo()
    for address in (None, "https://github.com/Owner/"):
        module.on_config(owner_website(tmp_path / "demo", repo_url=address))
        assert module.BUILT.version == ""
    module.on_config(owner_website(tmp_path / "demo"))
    assert module.BUILT.version == "v1.2.3"


def test_the_settings_of_every_website_promise_only_what_is_true() -> None:
    settings = (ROOT / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")

    assert "come\n  # from the API of GitHub" not in settings
    assert "the API of GitHub" in settings
    assert "extra.social" in settings


def test_the_search_and_search_engines_leave_out_copies_and_templates() -> None:
    module = hooks()
    one = SimpleNamespace(plugins={})
    template = page_of("decisions/0000-template.html", meta={"search": {"boost": 2}})
    hidden = page_of("draft.html", meta={"robots": "NOINDEX, follow"})
    copy = page_of("de/roadmap.html")
    translated = page_of("de/guide.html", locale="de")

    for page, settings in (
        (template, one),
        (hidden, one),
        (copy, bilingual("de")),
        (translated, bilingual("de")),
    ):
        assert module.on_page_markdown("# Page", page, settings, []) == "# Page"

    assert template.meta["search"] == {"boost": 2, "exclude": True}
    assert hidden.meta["search"] == {"exclude": True}
    assert copy.meta["search"] == {"exclude": True}
    assert translated.meta["search"] == {"boost": 2}
    assert module.BUILT.unlisted == {
        SITE + "decisions/0000-template.html",
        SITE + "draft.html",
        SITE + "de/roadmap.html",
    }
    assert module.BUILT.untranslated == {"de/roadmap.html"}
    # After the plugin of the dates, before the search plugin.
    assert module.on_page_markdown.mkdocs_priority == -10


@pytest.mark.parametrize(
    "markdown",
    [
        "---\ndescription: Why: the reason\n---\n\n# Page\n",
        "---  \nJust a sentence.\n...\n# Page\n",
    ],
)
def test_front_matter_that_mkdocs_cant_read_stops_the_build(
    markdown: str, caplog: pytest.LogCaptureFixture
) -> None:
    module = hooks()
    page = page_of("reference/variables.html")

    # MkDocs keeps front matter that is no mapping of YAML in the Markdown of the
    # page, where its dashes make a heading of it, and Zensical refuses the page.
    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        shown = module.on_page_markdown(markdown, page, SimpleNamespace(plugins={}), [])

    assert shown == markdown
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "reference/variables.md" in caplog.text
    assert "decision 0160" in caplog.text
    assert "in quotes" in caplog.text


@pytest.mark.parametrize(
    "markdown",
    [
        pytest.param("# Page\n\n---\n\nAfter a rule.\n\n---\n", id="rules-below"),
        # Two rules at the top, which neither MkDocs nor the hook takes as front
        # matter: an empty body is no mapping, so MkDocs keeps them as rules.
        pytest.param("---\n---\n# Page\n", id="two-rules-at-the-top"),
        pytest.param("", id="empty"),
    ],
)
def test_a_page_that_starts_without_unread_front_matter_builds_quietly(
    markdown: str, caplog: pytest.LogCaptureFixture
) -> None:
    module = hooks()

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        module.on_page_markdown(
            markdown, page_of("guide.html"), SimpleNamespace(plugins={}), []
        )

    assert caplog.records == []


def test_the_sitemap_dates_a_page_by_its_last_change() -> None:
    module = hooks()
    changed = page_of("guide.html")
    changed.meta["git_revision_date_localized_raw_iso_date"] = "2026-10-12"
    new = page_of("new.html")

    for page in (changed, new):
        module.on_page_markdown("", page, SimpleNamespace(plugins={}), [])

    assert changed.update_date == "2026-10-12"
    # Without the history of git, the date of the build stays.
    assert new.update_date == "2026-10-18"


class Dates:
    """The plugin git-revision-date-localized, with a time for each file."""

    def __init__(self, times: dict[str, int]) -> None:
        self.times = times
        self.util = SimpleNamespace(get_git_commit_timestamp=self.commit)
        self.rendered: list[tuple[Any, ...]] = []

    def commit(self, path: str, is_first_commit: bool) -> tuple[str, int]:
        assert not is_first_commit
        name = Path(path).name
        return f"hash of {name}", self.times[name]

    def _get_locale(self, page: Any) -> str:
        return str(page.file.locale)

    def _render_date(
        self, markdown: str, page: Any, locale: str, variable: str, *commit: Any
    ) -> str:
        self.rendered.append((locale, variable, *commit))
        return markdown


def dated(
    tmp_path: Path,
    markdown: str,
    page: Any,
    language: str = "en",
    **snippets: Any,
) -> list[tuple[Any, ...]]:
    """The dates that the hook renders for page, with the files of a repository."""
    files = {
        "README.md": 'Intro\n--8<-- "NESTED.md"\n--8<-- "README.md"\n',
        "NESTED.md": "Nested\n",
        "CHANGELOG.md": "# Changelog\n",
        "includes/PART.md": "Part\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    plugin = Dates(
        {"guide.md": 100, "README.md": 300, "CHANGELOG.md": 200, "PART.md": 500}
        | {"NESTED.md": 400, "roadmap.md": 50}
    )
    settings = bilingual(
        language,
        config_file_path=str(tmp_path / "mkdocs.yml"),
        mdx_configs={"pymdownx.snippets": snippets} if snippets else {},
    )
    settings.plugins["git-revision-date-localized"] = plugin
    page.meta["git_revision_date_localized"] = "a date"
    hooks().redate(markdown, page, settings)
    return plugin.rendered


def test_a_page_that_includes_files_takes_the_date_of_the_newest(
    tmp_path: Path,
) -> None:
    markdown = (
        '--8<-- "README.md:loop"\n'
        ';--8<-- "includes/PART.md"\n'
        "--8<-- 'missing.md'\n"
        '--8<-- "https://example.org/remote.md"\n'
        "--8<--\n"
        "CHANGELOG.md\n"
        "; includes/PART.md\n"
        "\n"
        "README.md\n"
        "--8<--\n"
    )

    assert dated(tmp_path, markdown, page_of("guide.html")) == [
        ("en", "git_revision_date_localized", "hash of NESTED.md", 400)
    ]
    # In the folders of base_path, the first that has the file.
    assert dated(
        tmp_path, '--8<-- "PART.md"', page_of("guide.html"), base_path=["includes", "."]
    ) == [("en", "git_revision_date_localized", "hash of PART.md", 500)]
    assert hooks().included(markdown, [tmp_path]) == [
        tmp_path / "README.md",
        tmp_path / "NESTED.md",
        tmp_path / "CHANGELOG.md",
    ]


RELEASED = "# Changelog\n\nBy release.\n\n## Unreleased\n\n## 1.0.0\n\n- First.\n"
DARK_MODE = "### Features\n\n- **Dark mode:** the pages follow the system.\n"
TOKEN = "### Bug fixes\n\n- **Token:** stays secret.\n"


def changelog_repository(root: Path, **fragments: str) -> SimpleNamespace:
    """A repository with CHANGELOG.md, the fragments in changelog.d/ beside it and a
    README.md, and the parts of its configuration that the hooks read."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "CHANGELOG.md").write_text(RELEASED, encoding="utf-8")
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")
    if fragments:
        folder = root / "changelog.d"
        folder.mkdir()
        (folder / ".gitkeep").touch()
        for name, text in fragments.items():
            (folder / name).write_text(text, encoding="utf-8")
    return SimpleNamespace(
        config_file_path=str(root / "mkdocs.yml"), mdx_configs={}, plugins={}
    )


def test_the_changelog_of_the_website_shows_the_fragments_under_unreleased(
    tmp_path: Path,
) -> None:
    module = hooks()
    settings = changelog_repository(
        tmp_path, **{"token.md": TOKEN, "dark-mode.md": DARK_MODE}
    )
    markdown = (
        "# Changes\n\n"
        '--8<-- "CHANGELOG.md"\n\n'
        "- In a list:\n\n"
        "    --8<-- 'CHANGELOG.md'\r\n"
        # A part of the changelog, another file and one that is missing stay lines.
        '--8<-- "CHANGELOG.md:3:5"\n'
        '--8<-- "README.md"\n'
        '--8<-- "missing.md"\n'
        "--8<--\n"
        "CHANGELOG.md\n"
        "--8<--\n"
    )

    shown = module.on_page_markdown(markdown, page_of("changelog.html"), settings, [])

    # The fragments by their names, each kind of change under one heading in the
    # order of a release.
    changelog = (
        "# Changelog\n\nBy release.\n\n## Unreleased\n\n"
        f"{DARK_MODE}\n{TOKEN}\n## 1.0.0\n\n- First.\n"
    )
    indented = "".join(
        f"    {line}" if line.strip() else line
        for line in changelog.splitlines(keepends=True)
    )
    assert shown == (
        f"# Changes\n\n{changelog}\n- In a list:\n\n{indented}"
        '--8<-- "CHANGELOG.md:3:5"\n--8<-- "README.md"\n--8<-- "missing.md"\n'
        "--8<--\nCHANGELOG.md\n--8<--\n"
    )
    # A page that includes no changelog reads nothing.
    assert module.with_fragments("# Guide\n", SimpleNamespace()) == "# Guide\n"


def test_a_changelog_without_fragments_stays_a_line_that_includes_it(
    tmp_path: Path,
) -> None:
    module = hooks()
    line = '--8<-- "CHANGELOG.md"\n'

    without = changelog_repository(tmp_path / "without")
    empty = changelog_repository(tmp_path / "empty", **{"notes.md": ""})

    assert module.with_fragments(line, without) == line
    assert module.with_fragments(line, empty) == line


# The copy of blueprint/changelog.py in a folder of its own is the code with the
# mutants in the copy of the mutation tests, which finds no configuration of mutmut.
@pytest.mark.mutation_unsafe
def test_the_changelog_code_comes_from_beside_the_hook_or_the_root(
    tmp_path: Path,
) -> None:
    module = hooks()
    settings = changelog_repository(tmp_path / "repo", **{"token.md": TOKEN})
    line = '--8<-- "CHANGELOG.md"\n'
    # In a repository made from the blueprint, the hook and blueprint.py are in its
    # .github/; in the blueprint itself, blueprint.py is at the root.
    made = tmp_path / "made/.github"
    (made / "blueprint").mkdir(parents=True)
    shutil.copy(ROOT / "blueprint/changelog.py", made / "blueprint/changelog.py")
    module.__file__ = str(made / "mkdocs_blueprint.py")
    assert f"## Unreleased\n\n{TOKEN}" in module.with_fragments(line, settings)
    code = module.changelog_code()
    assert Path(code.__file__) == (made / "blueprint/changelog.py").resolve()
    # Without blueprint.py, the page shows the changelog as it is.
    module.__file__ = str(tmp_path / "alone/.github/mkdocs_blueprint.py")
    assert module.changelog_code() is None
    assert module.with_fragments(line, settings) == line


# The index of the records of decisions on main: pull requests added 1040 since the
# last release, and amended 0002, and left the index alone.
DECISIONS_INDEX = (
    "# Decisions\n\n| Record | Decision | Status |\n| --- | --- | --- |\n"
    "| [0001](0001-record-decisions.md) | Record the decisions | accepted |\n"
    "| [0002](0002-a-way.md) | A way | accepted |\n"
)


def a_folder_of_decisions(folder: Path) -> Path:
    """A folder of records whose index lacks a record and a status: its index."""
    records = {
        "README.md": DECISIONS_INDEX,
        "0000-template.md": "# The decision\n",
        "0001-record-decisions.md": "# Record the decisions\n\n- Status: accepted\n",
        "0002-a-way.md": "# A way\n\n- Status: amended by [1040](1040-a-new-way.md)\n",
        "1040-a-new-way.md": "# A new way\n\n- Status: accepted\n",
    }
    folder.mkdir(parents=True)
    (folder / "images").mkdir()
    for name, text in records.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    return folder / "README.md"


def test_the_index_of_the_decisions_shows_the_records_that_wait_for_the_release(
    tmp_path: Path,
) -> None:
    module = hooks()
    index = a_folder_of_decisions(tmp_path / "docs/decisions")
    page = page_of("decisions/README.html")
    page.file.abs_src_path = str(index)

    shown = module.on_page_markdown(
        DECISIONS_INDEX, page, SimpleNamespace(plugins={}), []
    )

    assert shown == (
        "# Decisions\n\n| Record | Decision | Status |\n| --- | --- | --- |\n"
        "| [0001](0001-record-decisions.md) | Record the decisions | accepted |\n"
        "| [0002](0002-a-way.md) | A way | amended by [1040](1040-a-new-way.md) |\n"
        "| [1040](1040-a-new-way.md) | A new way | accepted |\n"
    )
    # The file stays as it is: only the release writes it.
    assert index.read_text(encoding="utf-8") == DECISIONS_INDEX
    # Another page of the folder, or another page that is an index, stays as it is.
    for url in ("decisions/0002-a-way.html", "guide/README.html"):
        other = page_of(url)
        other.file.abs_src_path = str(index)
        assert module.with_decisions(DECISIONS_INDEX, other) == DECISIONS_INDEX


# The copy of blueprint/decisions.py in a folder of its own is the code with the
# mutants in the copy of the mutation tests, which finds no configuration of mutmut.
@pytest.mark.mutation_unsafe
def test_the_decisions_code_comes_from_beside_the_hook_or_the_root(
    tmp_path: Path,
) -> None:
    module = hooks()
    page = page_of("decisions/README.html")
    page.file.abs_src_path = str(a_folder_of_decisions(tmp_path / "docs/decisions"))
    # In a repository made from the blueprint, the hook and blueprint.py are in its
    # .github/; in the blueprint itself, blueprint.py is at the root.
    made = tmp_path / "made/.github"
    (made / "blueprint").mkdir(parents=True)
    shutil.copy(ROOT / "blueprint/decisions.py", made / "blueprint/decisions.py")
    module.__file__ = str(made / "mkdocs_blueprint.py")
    assert "| [1040](1040-a-new-way.md) |" in module.with_decisions(
        DECISIONS_INDEX, page
    )
    code = module.decisions_code()
    assert Path(code.__file__) == (made / "blueprint/decisions.py").resolve()
    # Without blueprint.py, the page shows the index as it is.
    module.__file__ = str(tmp_path / "alone/.github/mkdocs_blueprint.py")
    assert module.decisions_code() is None
    assert module.with_decisions(DECISIONS_INDEX, page) == DECISIONS_INDEX


def test_the_changelog_takes_the_date_of_its_newest_fragment(tmp_path: Path) -> None:
    settings = changelog_repository(
        tmp_path, **{"dark-mode.md": DARK_MODE, "token.md": TOKEN}
    )
    plugin = Dates(
        {"changelog.md": 100, "CHANGELOG.md": 200, "dark-mode.md": 400}
        | {"token.md": 300}
    )
    settings.plugins["git-revision-date-localized"] = plugin
    page = page_of("changelog.html")
    page.meta["git_revision_date_localized"] = "a date"

    hooks().redate('--8<-- "CHANGELOG.md"\n', page, settings)

    assert plugin.rendered == [
        ("en", "git_revision_date_localized", "hash of dark-mode.md", 400)
    ]


def test_an_untranslated_page_is_dated_in_the_language_of_its_menu(
    tmp_path: Path,
) -> None:
    roadmap = page_of("de/roadmap.html")

    assert dated(tmp_path, "# Roadmap", roadmap, "de") == [
        ("de", "git_revision_date_localized", "hash of roadmap.md", 50)
    ]


def test_a_page_of_its_own_keeps_the_date_of_the_plugin(tmp_path: Path) -> None:
    excluded = page_of("guide.html")
    plugin = Dates({})
    settings = bilingual(config_file_path="mkdocs.yml", mdx_configs={})
    settings.plugins["git-revision-date-localized"] = plugin

    assert dated(tmp_path, "# Guide", page_of("guide.html")) == []
    # A page that the plugin leaves out, by its option exclude.
    hooks().redate('--8<-- "README.md"', excluded, settings)
    assert plugin.rendered == []


def test_an_untranslated_page_says_its_language(tmp_path: Path) -> None:
    roadmap = page_of("de/roadmap.html")
    guide = page_of("de/guide.html", locale="de")
    settings = bilingual("de", docs_dir=str(tmp_path / "docs"))

    copy = hooks().on_page_content("<p>Text.</p>", roadmap, settings, [roadmap.file])
    own = hooks().on_page_content("<p>Text.</p>", guide, settings, [guide.file])

    assert copy == '<div lang="en">\n<p>Text.</p>\n</div>'
    assert own == "<p>Text.</p>"


HEAD = (
    "<head>\n"
    '<link rel="canonical" href="{canonical}">\n'
    '<link rel="alternate" href="{en}" hreflang="en">\n'
    '<link rel="alternate" href="{de}" hreflang="de">\n'
    '<link rel="stylesheet" href="assets/main.css">\n'
    "</head><body></body>"
)


def script(every: str, own: str) -> str:
    template: str = steps.SEARCH_SCRIPT
    return template.format(every=json.dumps(every), own=json.dumps(own))


def test_a_page_names_its_versions_with_their_full_addresses() -> None:
    guide = page_of(
        "guide.html",
        en=version("en", "guide.html"),
        de=version("de", "de/guide.html"),
    )
    head = HEAD.format(
        canonical=SITE + "guide.html", en="guide.html", de="de/guide.html"
    )

    output = hooks().on_post_page(head, guide, bilingual())

    assert output == (
        "<head>\n"
        f'<link rel="canonical" href="{SITE}guide.html">\n'
        f'<link rel="alternate" href="{SITE}guide.html" hreflang="en">'
        f'<link rel="alternate" href="{SITE}de/guide.html" hreflang="de">'
        f'<link rel="alternate" href="{SITE}guide.html" hreflang="x-default">\n'
        "\n"
        '<link rel="stylesheet" href="assets/main.css">\n'
        + script("search/search_index.json", "search/search_index.en.json")
        + "</head><body></body>"
    )
    # After the hooks of a project and the privacy plugin.
    assert hooks().on_post_page.mkdocs_priority == -60


def test_an_untranslated_page_is_a_copy_that_search_engines_leave_out() -> None:
    copy = page_of(
        "de/roadmap.html",
        de=version("en", "de/roadmap.html"),
        en=version("en", "roadmap.html"),
    )
    original = page_of(
        "roadmap.html",
        en=version("en", "roadmap.html"),
        de=version("en", "de/roadmap.html"),
    )
    head = HEAD.format(
        canonical=SITE + "de/roadmap.html", en="../roadmap.html", de="roadmap.html"
    )

    output = hooks().on_post_page(head, copy, bilingual("de"))
    english = hooks().on_post_page(
        HEAD.format(canonical=SITE + "roadmap.html", en="roadmap.html", de="de/x"),
        original,
        bilingual(),
    )

    assert output == (
        "<head>\n"
        f'<link rel="canonical" href="{SITE}roadmap.html">\n'
        "\n"
        "\n"
        '<link rel="stylesheet" href="assets/main.css">\n'
        + script("../search/search_index.json", "../search/search_index.de.json")
        + '<meta name="robots" content="noindex, follow"></head><body></body>'
    )
    # The page of the default language names no version either.
    assert 'rel="alternate"' not in english
    assert f'<link rel="canonical" href="{SITE}roadmap.html">' in english
    assert "noindex" not in english


def with_dutch(current: str) -> Any:
    """The configuration of a website in English, German and Dutch, while the i18n
    plugin builds the language current."""
    config = bilingual(current)
    config.plugins["i18n"].config.languages.append(
        SimpleNamespace(locale="nl", default=False, build=True)
    )
    return config


def test_an_untranslated_page_names_no_versions_beside_another_translation() -> None:
    # German has its own version of the page, and Dutch shows the English one.
    versions = {
        "en": version("en", "games.html"),
        "de": version("de", "de/games.html"),
        "nl": version("en", "nl/games.html"),
    }
    head = HEAD.replace(
        '<link rel="stylesheet"',
        '<link rel="alternate" href="{nl}" hreflang="nl">\n<link rel="stylesheet"',
    )
    copy = hooks().on_post_page(
        head.format(
            canonical=SITE + "nl/games.html",
            en="../games.html",
            de="../de/games.html",
            nl="games.html",
        ),
        page_of("nl/games.html", **versions),
        with_dutch("nl"),
    )
    translated = hooks().on_post_page(
        head.format(
            canonical=SITE + "de/games.html",
            en="../games.html",
            de="games.html",
            nl="../nl/games.html",
        ),
        page_of("de/games.html", locale="de", **versions),
        with_dutch("de"),
    )

    assert 'rel="alternate"' not in copy
    assert f'<link rel="canonical" href="{SITE}games.html">' in copy
    assert '<meta name="robots" content="noindex, follow">' in copy
    # The page that German translated still names its real versions, but not Dutch.
    assert (
        f'<link rel="alternate" href="{SITE}games.html" hreflang="en">'
        f'<link rel="alternate" href="{SITE}de/games.html" hreflang="de">'
        f'<link rel="alternate" href="{SITE}games.html" hreflang="x-default">'
    ) in translated
    assert 'hreflang="nl"' not in translated
    assert "noindex" not in translated


def test_an_untranslated_page_keeps_the_canonical_page_of_its_project() -> None:
    # The page moved: a hook of the project names the page that replaced it.
    moved = page_of(
        "de/SETUP.html",
        de=version("en", "de/SETUP.html"),
        en=version("en", "SETUP.html"),
    )
    head = HEAD.format(canonical=SITE + "setup.html", en="../SETUP.html", de="x")

    output = hooks().on_post_page(head, moved, bilingual("de"))

    assert f'<link rel="canonical" href="{SITE}setup.html">' in output
    assert "noindex" in output


CARD = (
    '<meta property="og:title" content="Demo" />\n'
    f'<meta property="og:image" content="{SITE}assets/images/social/index.png" />\n'
    '<meta property="og:image:type" content="image/png" />\n'
    '<meta property="og:image:width" content="1200" />\n'
    '<meta property="og:image:height" content="630" />\n'
    '<meta property="og:image:alt" content="Demo for everyone" />\n'
    '<meta property="twitter:card" content="summary_large_image" />\n'
    '<meta property="twitter:image:alt" content="Demo for everyone" />\n'
    f'<meta property="twitter:image" content="{SITE}assets/images/social/index.png" />'
)


def previewing(tmp_path: Path, preview: bytes | None) -> ModuleType:
    """The hooks after on_files of a website whose repository has preview as its
    .github/social-preview.png, or none, and whether they serve it."""
    module = hooks()
    if preview is not None:
        (tmp_path / ".github").mkdir()
        (tmp_path / ".github/social-preview.png").write_bytes(preview)
    config = SimpleNamespace(
        config_file_path=str(tmp_path / "mkdocs.yml"),
        docs_dir=str(tmp_path / "docs"),
        site_dir=str(tmp_path / "site"),
        use_directory_urls=False,
        site_url=None,
        plugins={},
        extra_css=[],
        extra_javascript=[],
    )
    page = File("index.md", str(tmp_path / "docs"), str(tmp_path / "site"), False)
    served = {file.dest_uri: file for file in module.on_files([page], config)}
    # A file that is no picture has no size for the tags, and isn't served.
    if module.BUILT.preview is not None:
        file = served["assets/images/social-preview.png"]
        assert file.abs_src_path == str(tmp_path / ".github/social-preview.png")
        # MkDocs leaves out a file whose path in its folder starts with a dot.
        assert not any(part.startswith(".") for part in Path(file.src_uri).parts)
    else:
        assert "assets/images/social-preview.png" not in served
    return module


def test_a_home_page_previews_with_the_preview_of_the_repository(
    tmp_path: Path,
) -> None:
    module = previewing(tmp_path, png(1280, 640))
    picture = f"{SITE}assets/images/social-preview.png"
    head = f"<head>{CARD}\n</head><body>og:image</body>"

    plain = bilingual(search=False)
    for url, current in (("index.html", "en"), ("de/index.html", "de")):
        page = page_of(url, locale=current)
        output = module.on_post_page(head, page, bilingual(current, search=False))

        assert 'property="og:title" content="Demo"' in output
        assert "social/index.png" not in output
        assert f'<meta property="og:image" content="{picture}" />' in output
        assert f'<meta property="twitter:image" content="{picture}" />' in output
        assert '<meta property="og:image:width" content="1280" />' in output
        assert '<meta property="og:image:height" content="640" />' in output
        assert output.count('property="twitter:card"') == 1
        assert output.count("og:image:type") == 1
        # The text of the picture stays, which a project's check of the website reads.
        assert '<meta property="og:image:alt" content="Demo for everyone" />' in output
        assert (
            '<meta property="twitter:image:alt" content="Demo for everyone" />'
            in output
        )
        assert output.endswith("</head><body>og:image</body>")

    # An inner page keeps the card that the social plugin drew for it.
    guide = module.on_post_page(head, page_of("guide.html"), plain)
    assert guide == head


def test_a_home_page_without_the_social_plugin_still_previews(
    tmp_path: Path,
) -> None:
    module = previewing(tmp_path, png(1280, 640))

    output = module.on_post_page(
        "<head></head>", page_of("index.html"), bilingual(search=False)
    )

    assert output == (
        f'<head><meta property="og:image" content="{SITE}assets/images/'
        'social-preview.png" />\n'
        '<meta property="og:image:type" content="image/png" />\n'
        '<meta property="og:image:width" content="1280" />\n'
        '<meta property="og:image:height" content="640" />\n'
        f'<meta property="twitter:image" content="{SITE}assets/images/'
        'social-preview.png" />\n'
        '<meta property="twitter:card" content="summary_large_image" />\n'
        "</head>"
    )


def test_a_home_page_keeps_its_card_without_a_preview_to_show(
    tmp_path: Path,
) -> None:
    head = f"<head>{CARD}</head>"
    page = page_of("index.html")

    # A repository without .github/social-preview.png, or with a file that is no
    # picture, and a website without an address, which a link preview can't use.
    plain = bilingual(search=False)
    assert previewing(tmp_path, None).on_post_page(head, page, plain) == head
    unknown = previewing(tmp_path, b"not a picture")
    assert unknown.on_post_page(head, page, plain) == head
    (tmp_path / "again").mkdir()
    module = previewing(tmp_path / "again", png())
    homeless = SimpleNamespace(site_url=None, plugins={})
    assert module.on_post_page(head, page, homeless) == head


def test_the_preview_card_of_a_home_page_names_the_website() -> None:
    module = hooks()
    social = SimpleNamespace(plugins={"material/social": object()}, site_name="Demo")
    german = bilingual("de", site_name="Demo")
    german.plugins["material/social"] = object()
    home = page_of("index.html")
    own = page_of("index.html", meta={"social": {"cards_layout_options": {}}})
    own.meta["social"]["cards_layout_options"]["title"] = "Own"
    de_home = page_of("de/index.html", locale="de")
    guide = page_of("guide.html")
    without = page_of("index.html")

    for page in (home, own, guide):
        module.on_page_markdown("", page, social, [])
    module.on_page_markdown("", de_home, german, [])
    module.on_page_markdown("", without, SimpleNamespace(plugins={}), [])

    card = {"social": {"cards_layout_options": {"title": "Demo"}}}
    assert home.meta == card
    assert de_home.meta == card
    assert own.meta["social"]["cards_layout_options"] == {"title": "Own"}
    assert guide.meta == {"search": {"boost": 2}}
    # Without the social plugin, no page has a card.
    assert without.meta == {}


@pytest.mark.parametrize(
    ("path", "search", "meta"),
    [
        # What a reader needs first comes first, also in a folder.
        ("installation.md", None, {"boost": 2}),
        ("help/faq.md", None, {"boost": 2}),
        # What is for the maintainers comes last, its titles too, which count a
        # thousand times a text.
        ("decisions/0005-install-from-the-store.md", None, {"boost": 0.0003}),
        ("security/decisions/README.md", {}, {"boost": 0.0003}),
        ("changelog.md", None, {"boost": 0.0003}),
        ("automation.md", {"exclude": False}, {"boost": 0.0003, "exclude": False}),
        # The front matter of the page wins, and any other page counts as it is.
        ("changelog.md", {"boost": 1}, {"boost": 1}),
        ("decisions.md", None, None),
        ("index.md", None, None),
    ],
)
def test_the_search_finds_the_guide_before_the_records(
    path: str, search: dict[str, Any] | None, meta: dict[str, Any] | None
) -> None:
    page = page_of(
        path.replace(".md", ".html"), meta={} if search is None else {"search": search}
    )

    hooks().on_page_markdown("# Page", page, SimpleNamespace(plugins={}), [])

    assert page.file.src_uri == path
    assert page.meta.get("search") == meta


def test_the_index_of_a_folder_is_at_the_address_of_the_folder() -> None:
    module = hooks()
    pages = [page_of(url) for url in ("index.html", "de/index.html", "guide.html")]
    nowhere = SimpleNamespace(canonical_url=None)

    for page in (*pages, nowhere):
        assert module.on_pre_page(page, bilingual(), []) is page

    assert [page.canonical_url for page in pages] == [
        SITE,
        SITE + "de/",
        SITE + "guide.html",
    ]
    assert nowhere.canonical_url is None
    # The addresses of its versions as well, which the i18n plugin leads to the files.
    home = page_of(
        "index.html", en=version("en", "index.html"), de=version("de", "de/index.html")
    )
    head = HEAD.format(canonical=SITE, en="index.html", de="de/index.html")
    output = module.on_post_page(head, home, bilingual())
    assert (
        f'<link rel="canonical" href="{SITE}">\n'
        f'<link rel="alternate" href="{SITE}" hreflang="en">'
        f'<link rel="alternate" href="{SITE}de/" hreflang="de">'
        f'<link rel="alternate" href="{SITE}" hreflang="x-default">\n'
    ) in output
    # And that of the page which an untranslated one shows.
    copy = page_of(
        "de/log/index.html",
        en=version("en", "log/index.html"),
        de=version("en", "de/log/index.html"),
    )
    head = HEAD.format(
        canonical=SITE + "de/log/", en="../../log/index.html", de="index.html"
    )
    output = module.on_post_page(head, copy, bilingual("de"))
    assert f'<link rel="canonical" href="{SITE}log/">' in output


LIGHTBOX = (
    '<link href="assets/stylesheets/glightbox.min.css" rel="stylesheet">'
    '<script src="assets/javascripts/glightbox.min.js"></script>'
    '<style id="glightbox-style">.gslide-desc { color: #666; }</style>'
)
START = '<script id="init-glightbox">const lightbox = GLightbox({});</script>'


def test_the_lightbox_holds_up_no_first_paint() -> None:
    def page(inside: str, start: str = START) -> str:
        return f"<head>{LIGHTBOX}</head><body><article>{inside}</article>{start}</body>"

    one = SimpleNamespace(site_url=SITE, plugins={})
    guide = page_of("guide.html")
    enlarged = '<a class="glightbox" href="a.png"><img src="a.png"></a>'

    # Its script waits at the end of the page, right before the one that starts it, and
    # its stylesheet loads beside the page, in its place before its rules.
    assert hooks().on_post_page(page(enlarged), guide, one) == (
        '<head><link href="assets/stylesheets/glightbox.min.css" rel="stylesheet"'
        ' media="print" onload="this.media=\'all\'">'
        '<style id="glightbox-style">.gslide-desc { color: #666; }</style></head>'
        f"<body><article>{enlarged}</article>"
        f'<script src="assets/javascripts/glightbox.min.js"></script>{START}</body>'
    )
    # A page without a picture to enlarge loads none of it, also one that names it.
    for inside in ("<p>Text.</p>", '<img class="off-glb" src="glightbox.png">'):
        assert hooks().on_post_page(page(inside), guide, one) == (
            f"<head></head><body><article>{inside}</article></body>"
        )
    # A page without the plugin stays as it is, and so does one whose script waits
    # already.
    assert hooks().on_post_page(page(enlarged, ""), guide, one) == page(enlarged, "")
    waits = f"<head></head><article>{enlarged}</article>{START}{LIGHTBOX}"
    assert hooks().on_post_page(waits, guide, one) == waits


LOGO = '<img src="logo.svg" width="96">'
PAIR = '<img src="a.png.webp#only-light" alt="A"><img src="a.dark.png.webp#only-dark">'
FILMS = (
    '<video class="blueprint-video blueprint-only-light" src="a.mp4" poster="a.webp">'
    '</video><video class="blueprint-video blueprint-only-dark" src="a.dark.mp4"'
    ' poster="a.dark.webp"></video>'
)


@pytest.mark.parametrize(
    ("inside", "named"),
    [
        # The pair of pictures below the logo, each for the scheme of the system.
        (LOGO + PAIR, {"light": "a.png.webp", "dark": "a.dark.png.webp"}),
        (FILMS + LOGO, {"light": "a.webp", "dark": "a.dark.webp"}),
        ('<video src="a.mp4" poster="a.webp"></video>', {"": "a.webp"}),
        # A page without one of them near its top, or with half a pair.
        (LOGO * 2 + PAIR, {}),
        ("<p>Text.</p>", {}),
        ('<img src="a.svg#only-light">', {}),
        # A video without a picture, such as one that a script of the project gives it.
        ('<video class="blueprint-only-light" src="a.mp4"></video>' + PAIR, {}),
        # On a phone, a <picture> may show another one, in place of the pair after it.
        (f'<picture><source srcset="p.webp"><img src="w.webp"></picture>{PAIR}', {}),
    ],
)
def test_the_picture_that_shows_first_loads_beside_the_stylesheets(
    inside: str, named: dict[str, str]
) -> None:
    one = SimpleNamespace(site_url=SITE, plugins={})
    page = f'<head></head><article class="md-content__inner">{inside}</article>'

    output = hooks().on_post_page(page, page_of("guide.html"), one)

    media = {scheme: f' media="(prefers-color-scheme: {scheme})"' for scheme in named}
    media[""] = ""
    links = "".join(
        f'<link rel="preload" as="image" href="{address}"{media[scheme]}>'
        for scheme, address in named.items()
    )
    assert output == page.replace("</head>", f"{links}</head>")


def test_the_dialog_of_the_search_has_the_name_of_its_input() -> None:
    dialog = '<div class="md-search" data-md-component="search" role="dialog"{}>'
    form = (
        '<label class="md-search__overlay" for="__search"></label><form name="search">'
        '<input type="text" class="md-search__input" aria-label="{}"></form></div>'
    )
    one = SimpleNamespace(site_url=SITE, plugins={}, theme={})
    page = dialog.format("") + form.format("Suche")

    named = dialog.format(' aria-label="Suche"') + form.format("Suche")
    assert hooks().on_post_page(page, page_of("guide.html"), one) == named
    # The 404 page too, and a dialog without an input stays as it is.
    assert hooks().on_post_template(page, "404.html", one) == named
    other = dialog.format("") + '<form></form></div><input aria-label="Name">'
    assert hooks().on_post_page(other, page_of("guide.html"), one) == other


@pytest.mark.skipif(shutil.which("node") is None, reason="the script runs in Node")
def test_the_search_index_loads_once_the_reader_goes_to_the_search() -> None:
    def ran(steps_: str, *, query: str = "", features: str = "search.suggest") -> Any:
        source = script("../search/search_index.json", "../search/search_index.de.json")
        source = source.removeprefix("<script>").removesuffix("</script>")
        program = (
            "const sent=[],on={};"
            "globalThis.location={href:'https://a.example/demo/de/guide.html',"
            f"search:{json.dumps(query)}}};"
            "globalThis.XMLHttpRequest=class{"
            "open(m,u,...r){this.url=new URL(u,location.href).pathname;this.rest=r}"
            "send(b){sent.push([this.url,this.rest,b??null]);return 'sent'}};"
            "globalThis.document={"
            "addEventListener:(n,f)=>{(on[n]??=[]).push(f)},"
            "getElementById:()=>({textContent:"
            f"{json.dumps(json.dumps({'features': [features]}))}}})}};"
            f"{source};"
            "const ask=(u,b)=>{const x=new XMLHttpRequest;x.open('GET',u,true);"
            "return x.send(b)};"
            "const go=(n,inside)=>{for(const f of on[n])f({target:{closest:(s)=>"
            "s==='.md-search,[for=__search]'&&inside?{}:null}})};"
            "const every='https://a.example/demo/search/search_index.json';"
            f"{steps_};"
            "console.log(JSON.stringify(sent))"
        )
        result = subprocess.run(
            ["node", "-e", program], capture_output=True, text=True, check=True
        )
        return json.loads(result.stdout)

    index = ["/demo/search/search_index.de.json", [True], None]
    # Nobody searches: the index stays where it is, wherever else the reader goes.
    assert ran("ask(every);go('focusin',false);go('pointerdown',false)") == []
    # The keyboard, a finger and the pointer bring it, once, with what asked for it.
    for name in ("focusin", "pointerdown", "pointerover"):
        assert ran(f"ask(every);go('{name}',true);go('{name}',true)") == [index]
    assert ran("go('focusin',true);ask(every)") == [index]
    # A page that a search led to marks its words at once.
    for query in ("?h=kerf", "?a=1&q=kerf"):
        assert ran("ask(every)", query=query) == [index]
    assert ran("ask(every)", query="?hide=1") == []
    # Every other request leaves at once, as it is.
    assert ran("ask('other.json','body')") == [
        ["/demo/de/other.json", [True], "body"],
    ]
    # Nobody needs the sitemap that Material asks for, except with instant loading.
    sitemap = "ask('../sitemap.xml');go('focusin',true)"
    assert ran(sitemap) == []
    assert ran(sitemap, features="navigation.instant.prefetch") == [
        ["/demo/sitemap.xml", [True], None]
    ]


def test_a_website_in_one_language_only_keeps_templates_from_search_engines() -> None:
    template = page_of("decisions/0000-template.html")
    page = page_of("guide.html")
    one = SimpleNamespace(site_url=SITE, plugins={"material/search": object()})
    head = "<head></head>"

    # Its search waits for the reader as well, for the only index that it has.
    waits = script("search/search_index.json", "search/search_index.json")
    above = script("../search/search_index.json", "../search/search_index.json")
    assert hooks().on_post_page(head, template, one) == (
        f'<head>{above}<meta name="robots" content="noindex, follow"></head>'
    )
    assert hooks().on_post_page(head, page, one) == f"<head>{waits}</head>"
    # Without the search, no script asks for an index.
    assert hooks().on_post_page(head, page, bilingual(search=False)) == head


def written(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_search_of_each_language_finds_its_pages(tmp_path: Path) -> None:
    def entry(location: str, title: str = "Title") -> dict[str, str]:
        return {"location": location, "title": title, "text": ""}

    docs = [
        entry("index.html"),
        entry("index.html#start", "Start"),
        entry("de/index.html"),
        entry("de/index.html#start", "Start"),
        entry("roadmap.html"),
        entry("roadmap.html#done", "Done"),
        # A section whose page an older build left out.
        entry("guide.html#install", "Install"),
        entry("homedarts-for-autodarts/games.html"),
        entry("homedarts-for-autodarts/de/games.html"),
        entry("homedarts-for-autodarts/coming-from.html"),
    ]
    index = tmp_path / "search/search_index.json"
    index.parent.mkdir()
    settings = {"lang": ["en", "de"], "separator": "[\\s\\-]+"}
    index.write_text(json.dumps({"config": settings, "docs": docs}), encoding="utf-8")
    module = hooks()
    module.BUILT.untranslated.add("de/roadmap.html")

    module.on_post_build(config(tmp_path, ("en", True, True), ("de", False, True)))

    every = written(index)
    english = written(tmp_path / "search/search_index.en.json")
    german = written(tmp_path / "search/search_index.de.json")
    assert every["config"] == english["config"] == german["config"] == settings
    assert every["docs"] == [*docs[:6], entry("guide.html", "Install"), *docs[6:]]
    assert [doc["location"] for doc in english["docs"]] == [
        "index.html",
        "index.html#start",
        "roadmap.html",
        "roadmap.html#done",
        "guide.html",
        "guide.html#install",
        "homedarts-for-autodarts/games.html",
        "homedarts-for-autodarts/coming-from.html",
    ]
    assert [doc["location"] for doc in german["docs"]] == [
        "de/index.html",
        "de/index.html#start",
        "de/roadmap.html",
        "de/roadmap.html#done",
        "guide.html",
        "guide.html#install",
        "homedarts-for-autodarts/de/games.html",
        "homedarts-for-autodarts/coming-from.html",
    ]
    assert german["docs"][3] == entry("de/roadmap.html#done", "Done")
    # After the i18n plugin and the hooks of a project that add to the index.
    assert module.on_post_build.mkdocs_priority == -120


@pytest.mark.parametrize(
    ("bundle", "warnings"),
    [
        ('var r=new XMLHttpRequest;r.open("GET","search/search_index.json")', 0),
        ('fetch(new URL("search/search_index.json",base))', 1),
    ],
)
def test_a_material_that_asks_for_its_index_otherwise_stops_the_build(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, bundle: str, warnings: int
) -> None:
    index = tmp_path / "search/search_index.json"
    index.parent.mkdir()
    index.write_text(json.dumps({"config": {}, "docs": []}), encoding="utf-8")
    scripts = tmp_path / "assets/javascripts"
    scripts.mkdir(parents=True)
    (scripts / "bundle.d7400e89.min.js").write_text(bundle, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        hooks().on_post_build(config(tmp_path, ("en", True, True), ("de", False, True)))

    assert len(caplog.records) == warnings
    # A warning of a logger of MkDocs stops the strict build.
    assert all(record.name.startswith("mkdocs.") for record in caplog.records)
    assert all("SEARCH_SCRIPT" in record.getMessage() for record in caplog.records)


SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url>
        <loc>{site}roadmap.html</loc>
        <lastmod>2026-10-18</lastmod>
        <xhtml:link rel="alternate" hreflang="en" href="{site}roadmap.html"/>
        <xhtml:link rel="alternate" hreflang="de" href="{site}de/roadmap.html"/>
    </url>
    <url>
        <loc>{site}de/roadmap.html</loc>
        <xhtml:link rel="alternate" hreflang="de" href="{site}de/roadmap.html"/>
    </url>
    <url>
         <loc>{site}decisions/0000-template.html</loc>
    </url>
</urlset>"""
LISTED = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url>
        <loc>{site}roadmap.html</loc>
        <lastmod>2026-10-18</lastmod>
        <xhtml:link rel="alternate" hreflang="en" href="{site}roadmap.html"/>
    </url>
</urlset>"""


def unlisting(tmp_path: Path, *locales: tuple[str, bool, bool]) -> None:
    """Build a website whose sitemaps list two pages that no search engine should."""
    (tmp_path / "sitemap.xml").write_text(SITEMAP.format(site=SITE), encoding="utf-8")
    with gzip.GzipFile(
        tmp_path / "sitemap.xml.gz", "wb", mtime=1_700_000_000
    ) as zipped:
        zipped.write(SITEMAP.format(site=SITE).encode("utf-8"))
    module = hooks()
    module.BUILT.unlisted |= {
        SITE + "de/roadmap.html",
        SITE + "decisions/0000-template.html",
    }
    module.on_post_build(config(tmp_path, *locales))


def test_the_sitemaps_leave_out_what_search_engines_should_not_list(
    tmp_path: Path,
) -> None:
    site(tmp_path, "index.html", "de/index.html")

    unlisting(tmp_path, ("en", True, True), ("de", False, True))

    for path in ("sitemap.xml", "de/sitemap.xml"):
        assert (tmp_path / path).read_text(encoding="utf-8") == LISTED.format(site=SITE)
    with gzip.GzipFile(tmp_path / "sitemap.xml.gz") as zipped:
        assert zipped.read().decode("utf-8") == LISTED.format(site=SITE)
        assert zipped.mtime == 1_700_000_000


def test_a_website_in_one_language_leaves_templates_out_of_its_sitemap(
    tmp_path: Path,
) -> None:
    site(tmp_path, "index.html")

    unlisting(tmp_path)

    sitemap = (tmp_path / "sitemap.xml").read_text(encoding="utf-8")
    assert sitemap == LISTED.format(site=SITE)
    assert not (tmp_path / "search").exists()


def test_the_i18n_plugin_keeps_every_entry_of_the_search() -> None:
    settings = (ROOT / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")
    # Its removal of the entries that look like the default language's took pages
    # out of the index and left their sections under .../undefined.
    assert "\n  i18n:\n    enabled: false\n    docs_structure: suffix\n" in settings
    assert "\n    reconfigure_search: false\n" in settings


# ---------------------------------------------------------- the page of the automation

BLUEPRINT = "https://github.com/Dennis-Otto/repo-blueprint"
WORKFLOWS = {
    "ci.yml": f"""name: CI

# The checks of every change, as scripts/check.sh runs them.
# {BLUEPRINT}

on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

jobs:
  check:
    name: check (python)
    runs-on: ubuntu-24.04
""",
    "release.yml": """# SPDX-FileCopyrightText: 2026 Dennis Otto
# SPDX-License-Identifier: MIT

name: Release

# The release bot: `release-please` keeps a pull request for the next release,
# as the docs say (https://example.org/docs).
#
# ```mermaid at the start of a line, <b>bold</b> & co
# stay text.

on:
  push:
    branches: [main]
    paths: ["src/**"]
  schedule:
    - cron: "25 5 * * *"
  workflow_dispatch:

jobs:
  release-please:
    name: release pull request
    environment:
      name: release
      deployment: false
    steps:
      - env:
          KEY: ${{ secrets.RELEASE_APP_KEY }}
          TOKEN: ${{ secrets.GITHUB_TOKEN }}
  pypi:
    name: deliver to PyPI
    needs: release-please
    environment: pypi
""",
    "after-checks.yml": """name: After the checks

# The bots that act on the end of a run.

on:
  workflow_run:
    workflows: [CI, Release, Gone]
    types: [completed]

jobs:
  rerun:
    runs-on: ubuntu-24.04
""",
    "rollout.yml": """name: Rollout

# Only in the blueprint.

on: workflow_dispatch

jobs:
  plan:
    if: github.repository != 'Owner/Demo'
  rollout:
    needs: [plan]
  report:
    needs: rollout
""",
    "nightly.yaml": """name: Nightly

on:
  schedule:
    - cron: "0 3 * * 1-5"
    - cron: "0 3 * * 1-5"

jobs:
  sweep:
    if: ${{ github.repository != 'Someone/Else' }}
""",
    "greet.yml": """on: [issues, issue_comment, discussion]
jobs:
  hello:
    runs-on: ubuntu-24.04
""",
    "security.yml": """name: Security
on:
  pull_request_target:
  pull_request:
    paths-ignore: ["docs/**"]
jobs: {}
""",
    "broken.yml": "name: [unclosed\n",
}


# The title and the description of each diagram of the page of the automation, by
# its name, in its pictures.
TOLD = {
    "how-a-repository-looks-after-itself": ("Looks after itself", "Bots & you"),
    "how-a-repository-looks-after-itself.de": ("Pflegt sich", "Bots & du"),
    "from-a-change-to-a-release": ("To a release", 'A "fix" ships'),
    "from-a-change-to-a-release.de": ("Zum Release", 'Ein "fix" erscheint'),
}


def draw_diagrams(folder: Path, told: dict[str, tuple[str, str]] = TOLD) -> None:
    """The pictures of the diagrams of the page of the automation in folder, as
    scripts/diagrams.sh draws them, with the title and the description of each."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, (title, description) in told.items():
        inside = f'<title id="t">{title.replace("&", "&amp;")}</title>' + (
            f'<desc id="d">{description.replace("&", "&amp;")}</desc>'
            if description
            else ""
        )
        for scheme in ("", ".dark"):
            (folder / f"{name}{scheme}.svg").write_bytes(svg(inside=inside))


def repository(root: Path, *, settings: bool = True) -> Path:
    """A repository with the workflows of WORKFLOWS and the required checks of its
    settings as code, both files of them."""
    folder = root / ".github/workflows"
    folder.mkdir(parents=True)
    for name, text in WORKFLOWS.items():
        (folder / name).write_text(text, encoding="utf-8")
    (root / "docs").mkdir()
    draw_diagrams(root / "docs/images/diagrams")
    if settings:
        (root / ".github/repository.toml").write_text(
            '[branch]\nrequired_checks = ["check (python)", "conventional title"]\n',
            encoding="utf-8",
        )
        (root / ".github/repository.project.toml").write_text(
            '[branch]\nrequired_checks = ["release pull request", "check (python)"]\n',
            encoding="utf-8",
        )
    return folder


def website(root: Path, *locales: str, **more: Any) -> Any:
    """The parts of the configuration of the website of the repository at root that
    the page of the automation reads, in the languages locales, the first the
    default one, or in one language."""
    plugins: dict[str, Any] = {}
    if locales:
        plugins["i18n"] = SimpleNamespace(
            config=SimpleNamespace(
                languages=[
                    SimpleNamespace(locale=locale, default=not index, build=True)
                    for index, locale in enumerate(locales)
                ]
            ),
            current_language=locales[0],
        )
    return SimpleNamespace(
        **{
            "config_file_path": str(root / "mkdocs.yml"),
            "docs_dir": str(root / "docs"),
            "site_dir": str(root / "site"),
            "use_directory_urls": False,
            "site_name": 'Demo "Project"',
            "site_description": "A project.",
            "repo_url": "https://github.com/owner/demo/",
            "edit_uri": None,
            "site_url": None,
            "extra": {},
            "extra_css": [],
            "extra_javascript": [],
            "theme": {"language": "en"},
            "plugins": plugins,
            **more,
        }
    )


def automation(tmp_path: Path, *locales: str, **more: Any) -> dict[str, str]:
    """The pages of the automation that the hooks write for the repository of
    WORKFLOWS, by their paths in docs/."""
    folder = repository(tmp_path)
    pages: dict[str, str] = hooks().automation_pages(
        folder, website(tmp_path, *locales, **more)
    )
    return pages


def test_the_automation_page_shows_every_workflow_with_its_comment(
    tmp_path: Path,
) -> None:
    page = automation(tmp_path)["automation.md"]

    assert page.startswith(
        "---\n"
        'description: "How Demo \\"Project\\" looks after itself: its 7 workflows'
        " of GitHub Actions, what starts each one, which checks a pull request needs"
        ' and which workflows hold secrets."\n'
        "---\n\n# Automation\n\nHow this repository looks after itself: its 7"
        " workflows of GitHub Actions"
    )
    # Every workflow that runs here, in its group and by the name of its file; the
    # rollout runs elsewhere alone, and its other jobs wait for that one.
    headings = re.findall(r"^#{2,3} .*$", page, re.M)
    assert headings == [
        "## What a pull request needs {#required-checks}",
        '## At a glance {#at-a-glance data-blueprint-automation="true"}',
        "## Checks {#checks}",
        "### CI {#ci}",
        "## Releases {#releases}",
        "### Release {#release}",
        "## Bots {#bots}",
        "### After the checks {#after-checks}",
        "### broken {#broken}",
        "### greet {#greet}",
        "## Security {#security}",
        "### Security {#security-workflow}",
        "## Maintenance {#maintenance}",
        "### Nightly {#nightly}",
    ]
    # The comment at the top, without the lines of the license; code and addresses
    # as such, and nothing of it as Markdown or HTML.
    assert (
        "<p>The release bot: <code>release-please</code> keeps a pull request for the"
        " next release, as the docs say"
        ' (<a href="https://example.org/docs">https://example.org/docs</a>).</p>\n\n'
        "<p>```mermaid at the start of a line, &lt;b&gt;bold&lt;/b&gt; &amp; co stay"
        " text.</p>\n"
    ) in page
    assert "SPDX" not in page
    # The address of the blueprint names where a workflow comes from.
    assert "<p>The checks of every change, as scripts/check.sh runs them.</p>\n" in page
    assert (
        "- **Source:** [`.github/workflows/ci.yml`]"
        "(https://github.com/owner/demo/blob/HEAD/.github/workflows/ci.yml),"
        f" from the [Repo Blueprint]({BLUEPRINT})\n"
    ) in page
    assert (
        "- **Source:** [`.github/workflows/release.yml`]"
        "(https://github.com/owner/demo/blob/HEAD/.github/workflows/release.yml)\n"
    ) in page
    assert "Rollout" not in page


def test_the_automation_page_says_what_starts_each_workflow(tmp_path: Path) -> None:
    page = automation(tmp_path)["automation.md"]

    assert (
        "- **When:** every push to <code>main</code> that changes certain files,"
        " every day at 05:25 UTC, by hand\n"
    ) in page
    assert (
        "- **When:** after a run of [CI](#ci), [Release](#release) or Gone\n"
    ) in page
    # Two schedules alike are one.
    assert (
        "- **When:** every Monday, Tuesday, Wednesday, Thursday and Friday at"
        " 03:00 UTC\n"
    ) in page
    assert "- **When:** new and changed issues, comments, the event" in page
    assert "<code>discussion</code>\n" in page
    # A pull request with the workflow of main is a pull request as well.
    assert "- **When:** every pull request, every pull request that changes" in page
    # The table at a glance counts the workflows after whose run one runs.
    assert "| [After the checks](#after-checks) | after 3 workflows |\n" in page
    assert (
        "| [CI](#ci) | every push to <code>main</code>, every pull request, by hand |\n"
    ) in page
    assert "| [broken](#broken) |  |\n" in page


def test_the_automation_page_names_the_checks_that_main_requires(
    tmp_path: Path,
) -> None:
    page = automation(tmp_path)["automation.md"]

    # Of both files of the settings, each check once.
    assert (
        "\n- <code>check (python)</code> of [CI](#ci)\n"
        "- <code>conventional title</code>\n"
        "- <code>release pull request</code> of [Release](#release)\n\n"
    ) in page
    assert "- **Required checks:** <code>check (python)</code>\n" in page
    assert "- **Required checks:** <code>release pull request</code>\n" in page
    assert "- **Environments:** <code>pypi</code>, <code>release</code>\n" in page
    assert "- **Secrets:** <code>RELEASE_APP_KEY</code>\n" in page
    assert "GITHUB_TOKEN" not in page


def test_the_automation_page_without_settings_or_an_address(tmp_path: Path) -> None:
    folder = repository(tmp_path, settings=False)
    module = hooks()

    page = module.automation_pages(folder, website(tmp_path, repo_url=None))[
        "automation.md"
    ]

    assert "{#required-checks}" not in page
    assert "Required checks" not in page
    assert "- **Source:** `.github/workflows/release.yml`\n" in page
    assert module.BUILT.sources == [folder]


# The heading and the section of a workflow, as the extension toc and the Markdown of
# the page make them.
SECTION = (
    '<h3 id="ci">CI<a class="headerlink" href="#ci" title="Permanent link">&para;</a>'
    "</h3>\n<p>What &lt;h3&gt; does.</p>\n<ul>\n<li><strong>When:</strong> a push</li>\n"
    "</ul>\n"
)


def test_each_workflow_on_the_automation_page_is_a_fold_with_its_heading() -> None:
    other = SECTION.replace("ci", "nightly").replace("CI", "Nightly")
    content = (
        '<h1 id="automation">Automation</h1>\n'
        '<div class="md-typeset__scrollwrap"><table></table></div>\n'
        f'<h2 id="checks">Checks</h2>\n<p>They check.</p>\n{SECTION}'
        f'<h2 id="bots">Bots</h2>\n{other}{SECTION}'
    )

    folded = hooks().folded_workflows(content)

    fold = (
        '<details class="blueprint-fold"><summary><h3 id="ci">CI</h3></summary>\n'
        "<p>What &lt;h3&gt; does.</p>\n<ul>\n<li><strong>When:</strong> a push</li>\n"
        "</ul>\n</details>"
    )
    # Every heading of a workflow keeps its anchor in the title of its fold, without a
    # link, as a control in the title of a fold fails the accessibility check; what
    # comes before the first and every heading of a group stay outside the folds.
    assert folded == (
        '<h1 id="automation">Automation</h1>\n'
        '<div class="md-typeset__scrollwrap"><table></table></div>\n'
        f'<h2 id="checks">Checks</h2>\n<p>They check.</p>\n{fold}'
        f'<h2 id="bots">Bots</h2>\n'
        f"{fold.replace('ci', 'nightly').replace('CI', 'Nightly')}{fold}"
    )


def test_a_fold_of_a_workflow_ends_in_the_element_around_an_untranslated_page() -> None:
    folded = hooks().folded_workflows(f'<div lang="en">\n{SECTION}\n</div>')

    assert folded.endswith("</ul>\n\n</details></div>")


def test_only_the_automation_page_of_the_hooks_is_folded_after_the_search_read_it(
    tmp_path: Path,
) -> None:
    module = hooks()
    written = automation(tmp_path)
    module.BUILT.pages = written

    def shown(source: str) -> str:
        page = SimpleNamespace(file=SimpleNamespace(src_uri=source), content=SECTION)
        context = {"page": page}
        assert module.on_page_context(context, page, "config", "nav") is context
        return str(page.content)

    assert shown("automation.md") == module.folded_workflows(SECTION)
    assert '<details class="blueprint-fold">' in shown("automation.md")
    # Any other page, and a page of the project in its place, stay as they are.
    assert shown("guide.md") == SECTION
    module.BUILT.pages = {}
    assert shown("automation.md") == SECTION
    # The search of Material reads the page in the same event, at the default priority,
    # and would file the text of each workflow under its group in the HTML of a fold.
    assert module.on_page_context.mkdocs_priority < 0


def test_the_automation_page_speaks_the_languages_of_the_website(
    tmp_path: Path,
) -> None:
    pages = automation(tmp_path, "en", "de", "fr")

    # German has words of its own; French shows the English page.
    assert sorted(pages) == ["automation.de.md", "automation.md"]
    german = pages["automation.de.md"]
    assert "\n# Automatisierung\n" in german
    assert "## Was ein Pull Request braucht {#required-checks}" in german
    assert "- <code>check (python)</code> aus [CI](#ci)\n" in german
    assert (
        "- **Wann:** jeder Push auf <code>main</code>, der bestimmte Dateien ändert,"
        " jeden Tag um 05:25 UTC, von Hand\n"
    ) in german
    assert "aus dem [Repo Blueprint]" in german
    # The comments of the workflows are English, and say so to a screen reader.
    assert '<p lang="en">The release bot: ' in german
    assert "## Prüfungen {#checks}" in german


def test_a_page_of_the_project_takes_the_place_of_a_language(tmp_path: Path) -> None:
    folder = repository(tmp_path)
    (tmp_path / "docs/automation.de.md").write_text("# Eigene\n", encoding="utf-8")

    pages = hooks().automation_pages(folder, website(tmp_path, "en", "de"))

    assert sorted(pages) == ["automation.md"]


@pytest.mark.parametrize(
    ("language", "title"), [("de", "Automatisierung"), ("fr", "Automation")]
)
def test_the_page_of_a_website_in_one_language_speaks_it(
    tmp_path: Path, language: str, title: str
) -> None:
    pages = automation(tmp_path, theme={"language": language})

    assert list(pages) == ["automation.md"]
    assert f"\n# {title}\n" in pages["automation.md"]


def test_a_german_website_writes_the_default_page_in_german(tmp_path: Path) -> None:
    pages = automation(tmp_path, "de", "en")

    assert list(pages) == ["automation.md", "automation.en.md"]
    assert "\n# Automatisierung\n" in pages["automation.md"]
    assert "\n# Automation\n" in pages["automation.en.md"]


def test_the_blueprint_s_own_page_names_no_origin(tmp_path: Path) -> None:
    page = automation(tmp_path, repo_url=BLUEPRINT)["automation.md"]

    assert (
        f"- **Source:** [`.github/workflows/ci.yml`]({BLUEPRINT}/blob/HEAD/"
        ".github/workflows/ci.yml)\n"
    ) in page
    assert "from the [Repo Blueprint]" not in page


def test_a_profile_address_takes_the_repository_from_edit_uri(
    tmp_path: Path,
) -> None:
    site = "https://github.com/Dennis-Otto/dennis-otto.github.io"
    page = automation(
        tmp_path,
        repo_url="https://github.com/Dennis-Otto",
        edit_uri=f"{site}/edit/main/docs/",
    )["automation.md"]

    assert (
        f"- **Source:** [`.github/workflows/ci.yml`]({site}/blob/HEAD/"
        ".github/workflows/ci.yml), from the [Repo Blueprint]"
    ) in page
    assert "https://github.com/Dennis-Otto/blob/" not in page


@pytest.mark.parametrize(
    ("repo_url", "edit_uri"),
    [
        ("https://github.com/Dennis-Otto", "edit/main/docs/"),
        ("https://github.com/Dennis-Otto", None),
        ("https://github.com/Dennis-Otto", "https://github.com/Dennis-Otto/"),
        (None, None),
    ],
)
def test_without_the_address_of_a_repository_sources_are_plain(
    tmp_path: Path, repo_url: str | None, edit_uri: str | None
) -> None:
    page = automation(tmp_path, repo_url=repo_url, edit_uri=edit_uri)["automation.md"]

    assert "- **Source:** `.github/workflows/ci.yml`" in page
    assert "/blob/HEAD/" not in page


def test_the_required_checks_name_each_file_of_settings(tmp_path: Path) -> None:
    pages = automation(tmp_path, "en", "de")

    assert (
        "the settings in `.github/repository.toml` and "
        "`.github/repository.project.toml` require:"
    ) in pages["automation.md"]
    assert (
        "die Einstellungen in `.github/repository.toml` und "
        "`.github/repository.project.toml` verlangen:"
    ) in pages["automation.de.md"]


@pytest.mark.parametrize(
    ("expression", "english", "german"),
    [
        ("25 * * * *", "every hour at :25", "jede Stunde um :25"),
        ("5 */2 * * *", "every 2 hours at :05", "alle 2 Stunden um :05"),
        ("40 4 * * *", "every day at 04:40 UTC", "jeden Tag um 04:40 UTC"),
        ("40 4 * * 2", "every Tuesday at 04:40 UTC", "jeden Dienstag um 04:40 UTC"),
        (
            # Both are Sunday.
            "0 6 * * 0,3,7",
            "every Sunday and Wednesday at 06:00 UTC",
            "jeden Sonntag und Mittwoch um 06:00 UTC",
        ),
        (
            "0 6 * * 1,3-4",
            "every Monday, Wednesday and Thursday at 06:00 UTC",
            "jeden Montag, Mittwoch und Donnerstag um 06:00 UTC",
        ),
        (
            "15 1 1 * *",
            "on day 1 of every month at 01:15 UTC",
            "am 1. jedes Monats um 01:15 UTC",
        ),
        # What says more, or otherwise, stays as it is.
        (
            "0 6 * * MON",
            "on the schedule <code>0 6 * * MON</code>",
            "nach dem Zeitplan <code>0 6 * * MON</code>",
        ),
        ("0 6 * * 5-1", "on the schedule <code>0 6 * * 5-1</code>", ""),
        ("0 6 * * 1-2-3", "on the schedule <code>0 6 * * 1-2-3</code>", ""),
        ("0 6 * * 8", "on the schedule <code>0 6 * * 8</code>", ""),
        ("0 6 1 * 1", "on the schedule <code>0 6 1 * 1</code>", ""),
        ("0 6 * 1 *", "on the schedule <code>0 6 * 1 *</code>", ""),
        ("0 6,18 * * *", "on the schedule <code>0 6,18 * * *</code>", ""),
        ("0 */2 1 * *", "on the schedule <code>0 */2 1 * *</code>", ""),
        ("*/5 * * * *", "on the schedule <code>*/5 * * * *</code>", ""),
        ("@daily", "on the schedule <code>@daily</code>", ""),
    ],
)
def test_a_schedule_reads_as_words(expression: str, english: str, german: str) -> None:
    # As a reader sees it: a * of the code is an entity of HTML, which no Markdown
    # reads as the start of an emphasis.
    assert html.unescape(steps.cron(expression, "en")) == english
    if german:
        assert html.unescape(steps.cron(expression, "de")) == german


@pytest.mark.parametrize(
    ("file", "events", "group"),
    [
        ("ci-python.yml", {}, "checks"),
        ("pull-request-title.yml", {}, "checks"),
        ("e2e.yml", {}, "checks"),
        ("build-release.yml", {}, "releases"),
        ("verify-release.yml", {}, "releases"),
        ("dependency-review.yml", {}, "security"),
        # The quick checks of every pull request, which hold no word of a group.
        ("quick-checks.yml", {"pull_request": None}, "checks"),
        ("dependabot-automerge.yml", {}, "bots"),
        ("blueprint-update.yml", {}, "bots"),
        ("docs-pictures.yml", {}, "bots"),
        ("area-labels.yml", {}, "bots"),
        ("labels.yml", {}, "maintenance"),
        ("bot-health.yml", {}, "maintenance"),
        # A workflow of a project, by what starts it.
        ("translate.yml", {"pull_request": None}, "checks"),
        ("nightly.yml", {"schedule": []}, "maintenance"),
        ("greet.yml", {"issues": None}, "bots"),
    ],
)
def test_each_workflow_has_its_group(
    file: str, events: dict[str, Any], group: str
) -> None:
    workflow = steps.Workflow(file, "A workflow", (), events, (), (), ())

    assert workflow.group == group


def test_a_workflow_without_a_name_of_letters_has_an_anchor_still() -> None:
    workflow = steps.Workflow("---.yml", "Dashes", (), {}, (), (), ())

    assert workflow.anchor == "-workflow"


def test_the_events_of_a_workflow_read_as_words() -> None:
    events = {
        "push": {"tags": ["v*"]},
        "schedule": "not a list",
        "workflow_run": {"types": ["completed"]},
        "workflow_call": None,
        "merge_group": None,
        "release": {"types": ["published"]},
        "repository_dispatch": {"types": ["release-published"]},
    }

    workflow = steps.Workflow("x.yml", "X", (), events, (), (), ())

    assert workflow.when("en", {}) == [
        "every new tag",
        "the event <code>workflow_run</code>",
        "when another workflow calls it",
        "the merge queue",
        "a release",
        "an event that another workflow or an app sends",
    ]
    assert steps.Workflow("x.yml", "X", (), {"push": None}, (), (), ()).when(
        "de", {}
    ) == ["jeder Push"]
    after = steps.Workflow(
        "x.yml", "X", (), {"workflow_run": {"workflows": ["CI"]}}, (), (), ()
    )
    assert after.when("en", {}, brief=True) == ["after a run of CI"]


def test_the_menu_gets_the_page_after_the_security_design(tmp_path: Path) -> None:
    repository(tmp_path)
    module = hooks()

    def menu(nav: Any) -> Any:
        config = website(tmp_path, nav=nav, extra_css=[], extra_javascript=[])
        module.on_config(config)
        return config.nav

    assert menu([{"Home": "index.md"}, {"Security design": "security.md"}, "x.md"]) == [
        {"Home": "index.md"},
        {"Security design": "security.md"},
        "automation.md",
        "x.md",
    ]
    assert menu(
        [
            {"Home": "index.md"},
            {"Guide": [{"Overview": "guide.md"}, "faq.md"]},
            {"Project": ["roadmap.md", "security.md", "changelog.md"]},
        ]
    ) == [
        {"Home": "index.md"},
        {"Guide": [{"Overview": "guide.md"}, "faq.md"]},
        {"Project": ["roadmap.md", "security.md", "automation.md", "changelog.md"]},
    ]
    # Without a security design, at the end; a menu that names it keeps it where it
    # is, and a website without a menu lists every page.
    assert menu(["index.md"]) == ["index.md", "automation.md"]
    assert menu([{"Bots": [{"Automation": "automation.md"}]}, "security.md"]) == [
        {"Bots": [{"Automation": "automation.md"}]},
        "security.md",
    ]
    assert menu(None) is None


def test_a_page_of_the_project_or_no_workflows_leave_the_menu_alone(
    tmp_path: Path,
) -> None:
    module = hooks()
    nav = ["index.md", "security.md"]
    config = website(tmp_path, nav=nav, extra_css=[], extra_javascript=[])
    (tmp_path / "docs").mkdir()

    module.on_config(config)
    assert nav == ["index.md", "security.md"]

    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/ci.yml").write_text("name: CI\n", encoding="utf-8")
    (tmp_path / "docs/automation.md").write_text("# Ours\n", encoding="utf-8")
    module.on_config(config)
    assert nav == ["index.md", "security.md"]


class Generated(File):
    """A file of MkDocs, which takes its text in place of the file in docs/, and the
    page that MkDocs makes of it."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.generated_by: str | None = None
        self.page: Any = SimpleNamespace(edit_url="edit/main/docs/" + self.src_uri)

    @property
    def content_string(self) -> str:
        raise AssertionError("read only by MkDocs")

    @content_string.setter
    def content_string(self, text: str) -> None:
        self.text = text
        self.abs_src_path = None


def test_the_website_gets_the_page_of_the_automation_in_each_language(
    tmp_path: Path,
) -> None:
    repository(tmp_path)
    module = hooks()
    config = website(tmp_path, "en", "de")
    stylesheet = Generated("extra.css", str(tmp_path / "docs"), config.site_dir, False)

    files = module.on_files([stylesheet], config)

    # Files of docs/ that the folder lacks, which the i18n plugin takes as pages.
    pages = [file for file in files if file.src_uri.startswith("automation")]
    assert [file.src_uri for file in pages] == ["automation.md", "automation.de.md"]
    assert pages[0].abs_src_path == str(tmp_path / "docs/automation.md")
    # After the i18n plugin, each gets its text, no pencil and no date of its own.
    pages[1].page = None
    assert module.on_nav("the menu", config, files) == "the menu"
    assert pages[0].text == module.BUILT.pages["automation.md"]
    assert "\n# Automatisierung\n" in pages[1].text
    assert pages[0].abs_src_path is None
    assert pages[0].generated_by == module.__name__
    assert pages[0].page.edit_url is None
    assert stylesheet.page.edit_url == "edit/main/docs/extra.css"
    assert stylesheet.generated_by is None


def test_a_website_without_workflows_gets_no_page_of_them(tmp_path: Path) -> None:
    module = hooks()
    module.BUILT.pages = {"automation.md": "# Stale"}
    (tmp_path / "docs").mkdir()
    config = website(tmp_path)
    index = Generated("index.md", config.docs_dir, config.site_dir, False)

    files = module.on_files([index], config)

    assert [file.dest_uri for file in files] == [
        "index.md",
        "assets/stylesheets/blueprint.css",
        "assets/javascripts/blueprint.js",
    ]
    assert module.BUILT.pages == {}


def test_the_page_of_the_automation_is_dated_by_its_workflows(
    tmp_path: Path,
) -> None:
    folder = repository(tmp_path)
    module = hooks()
    plugin = Dates(
        {"workflows": 300, "repository.toml": 400, "repository.project.toml": 200}
    )
    settings = website(tmp_path, "en", "de", mdx_configs={})
    settings.plugins["git-revision-date-localized"] = plugin
    module.BUILT.pages = module.automation_pages(folder, settings)
    page = page_of("automation.html")
    page.file.abs_src_path = None
    page.meta["git_revision_date_localized"] = "the date of the build"

    module.redate("# Automation", page, settings)

    assert plugin.rendered == [
        ("en", "git_revision_date_localized", "hash of repository.toml", 400)
    ]


def test_a_page_of_another_plugin_keeps_the_date_of_the_build(
    tmp_path: Path,
) -> None:
    module = hooks()
    plugin = Dates({})
    settings = bilingual(
        "de", config_file_path=str(tmp_path / "mkdocs.yml"), mdx_configs={}
    )
    settings.plugins["git-revision-date-localized"] = plugin
    # A page that another plugin writes, which German shows untranslated.
    page = page_of("de/generated.html")
    page.file.abs_src_path = None
    page.meta["git_revision_date_localized"] = "the date of the build"

    module.redate("# Generated", page, settings)

    assert plugin.rendered == []


def automation_picture(src: str, dark: str, alt: str) -> str:
    return (
        "<picture>\n"
        f'  <source media="(prefers-color-scheme: dark)" srcset="{dark}">\n'
        f'  <img src="{src}" alt="{alt}">\n'
        "</picture>"
    )


@pytest.mark.parametrize(("language", "suffix"), [("en", ""), ("de", ".de")])
def test_the_automation_page_shows_the_diagrams_of_the_readme(
    language: str, suffix: str
) -> None:
    # The blueprint's README shows the first, its page of the releases the second,
    # drawn from their sources.
    readme = (ROOT / f"README{suffix}.md").read_text(encoding="utf-8")
    releases = (ROOT / f"docs/features/releases{suffix}.md").read_text(encoding="utf-8")
    shown = (readme, releases)
    for name, page in zip(steps.DIAGRAMS, shown, strict=True):
        assert (ROOT / f"docs/diagrams/{name}{suffix}.mmd").is_file(), name
        for scheme in ("", ".dark"):
            picture = f"images/diagrams/{name}{suffix}{scheme}.svg"
            assert (ROOT / "docs" / picture).is_file(), picture
            assert f'/{picture}"' in page, picture


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_page_of_the_automation_shows_the_pictures_of_its_diagrams(
    tmp_path: Path, language: str
) -> None:
    # The blueprint itself: the pictures in docs/images/diagrams/, which the website
    # serves as its files already. The text of each is its title and description.
    module = hooks()
    folder = repository(tmp_path)
    config = website(tmp_path, *(("en", "de") if language == "de" else ()))
    page = module.automation_pages(folder, config)[
        "automation.md" if language == "en" else "automation.de.md"
    ]

    suffix = "" if language == "en" else ".de"
    overview, release = (
        automation_picture(
            f"images/diagrams/{name}{suffix}.svg",
            f"images/diagrams/{name}{suffix}.dark.svg",
            alt,
        )
        for name, alt in (
            (
                "how-a-repository-looks-after-itself",
                "Looks after itself: Bots &amp; you"
                if language == "en"
                else "Pflegt sich: Bots &amp; du",
            ),
            (
                "from-a-change-to-a-release",
                "To a release: A &quot;fix&quot; ships"
                if language == "en"
                else "Zum Release: Ein &quot;fix&quot; erscheint",
            ),
        )
    )
    assert f"\n\n{overview}\n\n## " in page
    assert f"\n{release}\n\n### Release {{#release}}\n" in page
    assert "\n```mermaid\n" not in page
    assert module.BUILT.pictures == []


def test_every_repository_serves_the_pictures_beside_the_hook(tmp_path: Path) -> None:
    # A repository made from the blueprint has them in .github/, beside the hook,
    # and none in docs/images/diagrams/.
    repository(tmp_path)
    shutil.rmtree(tmp_path / "docs/images")
    beside = tmp_path / ".github/mkdocs-blueprint-diagrams"
    draw_diagrams(beside, {"from-a-change-to-a-release": ("To a release", "")})
    draw_diagrams(
        beside, {"how-a-repository-looks-after-itself": ("Looks after itself", "")}
    )
    module = hooks()
    # The hook as the repository has it, in its .github/.
    module.__file__ = str(tmp_path / ".github/mkdocs_blueprint.py")
    config = website(tmp_path)
    index = File("index.md", config.docs_dir, config.site_dir, False)

    files = module.on_files([index], config)

    page = module.BUILT.pages["automation.md"]
    assert (
        automation_picture(
            "assets/images/automation/from-a-change-to-a-release.svg",
            "assets/images/automation/from-a-change-to-a-release.dark.svg",
            "To a release",
        )
        in page
    )
    served = {
        file.dest_uri: file.abs_src_path
        for file in files
        if file.dest_uri.startswith("assets/images/")
    }
    assert served == {
        f"assets/images/automation/{name}{scheme}.svg": str(
            beside.resolve() / f"{name}{scheme}.svg"
        )
        for name in steps.DIAGRAMS
        for scheme in ("", ".dark")
    }
    assert {file.site for file in files if file.dest_uri in served} == {
        (config.site_dir, False)
    }


def test_a_diagram_without_its_pictures_is_left_out(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    folder = repository(tmp_path)
    (tmp_path / "docs/images/diagrams/from-a-change-to-a-release.dark.svg").unlink()

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.blueprint"):
        page = hooks().automation_pages(folder, website(tmp_path))["automation.md"]

    # A strict build fails on the warning.
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert (
        "The page of the automation lacks the pictures from-a-change-to-a-release.svg,"
        " from-a-change-to-a-release.dark.svg, which copier update brings into"
        " .github/mkdocs-blueprint-diagrams/." in caplog.text
    )
    assert "how-a-repository-looks-after-itself.svg" in page
    assert "from-a-change-to-a-release" not in page
    assert "## Releases {#releases}\n\nThey make a signed release" in page


def test_the_blueprint_and_every_repository_list_the_page_in_the_menu() -> None:
    # The blueprint names it and translates the name; the template lists the page
    # alone, so that each language shows the title of its page.
    for path, entry in (
        ("mkdocs.yml", "Automation: automation.md"),
        ("template/mkdocs.yml.jinja", "automation.md"),
    ):
        config = (ROOT / path).read_text(encoding="utf-8")
        assert f"\n  - Security design: security.md\n  - {entry}\n" in config, path
    assert "\n          Automation: Automatisierung\n" in (
        ROOT / "mkdocs.yml"
    ).read_text(encoding="utf-8")


def test_a_group_without_workflows_has_no_heading(tmp_path: Path) -> None:
    folder = tmp_path / ".github/workflows"
    folder.mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    # A file of comments alone, which is no workflow yet.
    (folder / "draft.yml").write_text("# A draft,\n# of a bot.\n", encoding="utf-8")

    page = hooks().automation_pages(folder, website(tmp_path))["automation.md"]

    assert re.findall(r"^#{2,3} .*$", page, re.M) == [
        '## At a glance {#at-a-glance data-blueprint-automation="true"}',
        "## Bots {#bots}",
        "### draft {#draft}",
    ]
    assert "\n<p>A draft, of a bot.</p>\n" in page


# ------------------------------------------------------------ the map of the website

ADDRESS = "https://owner.github.io/demo/"


def menu_page(title: str, url: str, description: str | None = None) -> SimpleNamespace:
    """A page of a menu, as it is once MkDocs has read it."""
    return SimpleNamespace(
        title=title,
        url=url,
        canonical_url=ADDRESS + url,
        meta={"description": description} if description else {},
        is_page=True,
        is_section=False,
    )


def menu_section(title: str, *children: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        title=title, children=list(children), is_page=False, is_section=True
    )


def menu_link(title: str, url: str) -> SimpleNamespace:
    """A link of a menu to something that is no page of the website."""
    return SimpleNamespace(title=title, url=url, is_page=False, is_section=False)


def built_map(
    site: Path, build: SimpleNamespace, menu: list[SimpleNamespace], module: ModuleType
) -> None:
    """What the build of a language does for the map: on_nav keeps its menu, and
    on_post_build comes at its end."""
    module.on_nav(SimpleNamespace(items=menu), build, [])
    module.on_post_build(build)
    assert site.is_dir()


def map_config(site: Path, *locales: tuple[str, bool, bool], building: str = "") -> Any:
    """The configuration of a website with an address."""
    found = config(site, *locales, building=building)
    found.site_url = ADDRESS
    found.site_name = "Demo [beta]"
    found.site_description = "A\n  project."
    return found


def test_a_website_in_one_language_gets_a_map_of_its_menu(tmp_path: Path) -> None:
    module = hooks()
    build = map_config(tmp_path)
    module.BUILT.unlisted.add(ADDRESS + "hidden.html")

    built_map(
        tmp_path,
        build,
        [
            menu_page("Home", "index.html"),
            menu_page("Guide", "guide.html", "How it\nworks"),
            menu_section(
                "Features",
                menu_page("Checks [all]", "features/checks(new).html", "All of them."),
                menu_section("More", menu_page("Tests", "features/tests.html", "Ok…")),
                menu_link("Elsewhere", "https://example.org/"),
            ),
            # A part with nothing to show has no heading.
            menu_section("Records", menu_page("A record", "decisions/0001-a.html")),
            menu_page("Decisions", "decisions/README.html"),
            menu_page("A nested record", "en/decisions/0001-a.html"),
            menu_page("Hidden", "hidden.html"),
            menu_page("Decisions of a page", "decisions-of-a-page.html"),
            menu_link("Dashboard", ADDRESS + "dashboard/"),
        ],
        module,
    )

    assert (tmp_path / "llms.txt").read_bytes().decode("utf-8") == (
        "# Demo (beta)\n"
        "\n"
        "> A project.\n"
        "\n"
        "The pages of this website, in the order of its menu.\n"
        "\n"
        "## Pages\n"
        "\n"
        f"- [Home]({ADDRESS}index.html)\n"
        f"- [Guide]({ADDRESS}guide.html): How it works.\n"
        f"- [Decisions of a page]({ADDRESS}decisions-of-a-page.html)\n"
        "\n"
        "## Features\n"
        "\n"
        f"- [Checks (all)]({ADDRESS}features/checks%28new%29.html): All of them.\n"
        f"- [Tests]({ADDRESS}features/tests.html): Ok…\n"
    )


def test_a_map_has_no_summary_without_a_description(tmp_path: Path) -> None:
    module = hooks()
    build = map_config(tmp_path)
    build.site_description = None

    built_map(tmp_path, build, [menu_page("Home", "index.html")], module)

    assert (
        (tmp_path / "llms.txt")
        .read_text(encoding="utf-8")
        .startswith("# Demo (beta)\n\nThe pages of this website")
    )


def test_the_map_names_the_page_of_every_further_language(tmp_path: Path) -> None:
    module = hooks()
    locales = (("en", True, True), ("de", False, True), ("fr", False, True))
    default = map_config(tmp_path, *locales)
    german = map_config(tmp_path, *locales, building="de")
    german.site_description = "Ein Projekt."
    french = map_config(tmp_path, *locales, building="fr")
    # A language that shows the page untranslated has no page of its own, and a
    # translation with noindex in its front matter is left out as well.
    module.BUILT.unlisted.add(ADDRESS + "de/roadmap.html")
    module.BUILT.unlisted.add(ADDRESS + "fr/guide.html")
    module.on_nav(
        SimpleNamespace(
            items=[
                menu_page("Home", "index.html", "Welcome."),
                menu_page("Guide", "guide.html", "How it works."),
                menu_page("Roadmap", "roadmap.html"),
            ]
        ),
        default,
        [],
    )
    # In the order of the plugin: every further language, within the default one.
    built_map(
        tmp_path,
        german,
        [
            menu_page("Start", "de/index.html"),
            menu_section("Teil", menu_page("Anleitung", "de/guide.html")),
            menu_page("Roadmap", "de/roadmap.html"),
        ],
        module,
    )
    assert not (tmp_path / "llms.txt").exists()
    built_map(
        tmp_path,
        french,
        [
            menu_page("Accueil", "fr/index.html"),
            menu_page("Guide privé", "fr/guide.html"),
        ],
        module,
    )
    written = (tmp_path / "llms.txt").read_text(encoding="utf-8")
    assert written == (
        "# Demo (beta)\n"
        "\n"
        "> A project.\n"
        "\n"
        "The pages of this website, in the order of its menu, each with its page in "
        "De and Fr where there is one.\n"
        "\n"
        "## Pages\n"
        "\n"
        f"- [Home]({ADDRESS}index.html): Welcome. De: [Start]({ADDRESS}de/index.html). "
        f"Fr: [Accueil]({ADDRESS}fr/index.html)\n"
        f"- [Guide]({ADDRESS}guide.html): How it works. De: "
        f"[Anleitung]({ADDRESS}de/guide.html)\n"
        f"- [Roadmap]({ADDRESS}roadmap.html)\n"
    )
    # The build of the default language ends last and leaves the map as it is.
    (tmp_path / "llms.txt").write_text("written before\n", encoding="utf-8")
    module.on_post_build(default)
    assert (tmp_path / "llms.txt").read_text(encoding="utf-8") == "written before\n"


def test_a_language_that_is_not_built_asks_nothing_of_the_map(tmp_path: Path) -> None:
    module = hooks()
    build = map_config(tmp_path, ("en", True, True), ("de", False, False))

    built_map(tmp_path, build, [menu_page("Home", "index.html")], module)

    written = (tmp_path / "llms.txt").read_text(encoding="utf-8")
    assert "- [Home](https://owner.github.io/demo/index.html)\n" in written
    assert "where there is one" not in written


def test_a_map_of_the_project_stays(tmp_path: Path) -> None:
    # From docs/llms.txt, or a hook of its own, as the website of an address has.
    module = hooks()
    (tmp_path / "llms.txt").write_text("# The project's own\n", encoding="utf-8")

    built_map(tmp_path, map_config(tmp_path), [menu_page("Home", "index.html")], module)

    assert (tmp_path / "llms.txt").read_text(
        encoding="utf-8"
    ) == "# The project's own\n"


def test_a_website_without_an_address_has_no_map(tmp_path: Path) -> None:
    module = hooks()
    build = map_config(tmp_path)
    build.site_url = None

    built_map(tmp_path, build, [menu_page("Home", "index.html")], module)

    assert not (tmp_path / "llms.txt").exists()


def test_the_menu_for_the_map_comes_after_the_plugin_changed_it() -> None:
    # The i18n plugin translates the menu with -100 and can make a new one.
    assert hooks().on_nav.mkdocs_priority == -110
