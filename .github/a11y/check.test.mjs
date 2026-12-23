// The tests of the accessibility check, on a small website that the test writes: a
// palette with and without the media of the system, a toggle that does nothing, a
// website with one scheme, and a page of a further language without a translation; and
// on small repositories around a website, for its command line: the violations that
// fail and those accepted, the line baseline and the digest of the changed pages; on
// pages wider than a phone, and those that only seem to be; and on pages that lead to
// another address. Two tests run at the same time, each in folders of its own, and
// most check in one browser of the four, where what they test shows in any one.
// scripts/check.sh runs them with every line and branch of the check covered.
//
//   npm ci --prefix .github/a11y --ignore-scripts
//   node --test .github/a11y/check.test.mjs
//
// https://github.com/Dennis-Otto/repo-blueprint

import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import process from "node:process";
import { after, before, suite, test as nodeTest } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

import {
  BROWSERS,
  changedPages,
  checkSite,
  digestOf,
  escaped,
  launch,
  main,
  parseAccepted,
  readAccepted,
  readDigest,
  sorted,
  sourceOf,
} from "./check.mjs";

// As Material picks the scheme: the one it saved, else the first option whose media
// the system matches, else the first one; a toggle switches to its option. A page
// with data-stuck has a toggle that does nothing.
const PALETTE = `<script>
const options = [...document.querySelectorAll('input[name="__palette"]')];
const saved = JSON.parse(localStorage.getItem("__palette") || "null");
const index = saved ? saved.index : Math.max(0, options.findIndex(
  (option) => option.dataset.mdColorMedia && matchMedia(option.dataset.mdColorMedia).matches));
function show(chosen) {
  document.body.setAttribute("data-md-color-scheme", options[chosen].dataset.mdColorScheme);
  localStorage.setItem("__palette", JSON.stringify({ index: chosen }));
}
options.forEach((option, chosen) => option.addEventListener("change", () => {
  if (!document.body.hasAttribute("data-stuck")) show(chosen);
}));
show(index);
</script>`;

function option(scheme, media = "") {
  const attribute = media ? ` data-md-color-media="${media}"` : "";
  return `<input type="radio" name="__palette" aria-label="${scheme}" data-md-color-scheme="${scheme}"${attribute}>`;
}

// The text is too faint in the dark scheme alone.
function page(text, options, stuck = false) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Page</title>
<style>[data-md-color-scheme="slate"] { background: #222; } [data-md-color-scheme="slate"] p { color: #444; }</style>
</head><body data-md-color-scheme="default"${stuck ? " data-stuck" : ""}><main>
<form>${options.join("")}</form><article><h1>Page</h1><p>${text}</p></article>
</main>${options.length > 0 ? PALETTE : ""}</body></html>`;
}

const FOLLOWS = [option("default", "(prefers-color-scheme: light)"), option("slate", "(prefers-color-scheme: dark)")];
const TOGGLES = [option("default"), option("slate")];
// The pages of the tests show their scheme as soon as they have loaded, or never: a
// short wait for it, instead of the 3 s of a real website, finds the same.
const QUICK = { schemeTimeout: 200 };
// The browser of the light scheme at the width of a desktop, which a test checks in
// when what it tests shows in any one browser, such as the pages that a run checks.
const ONE = { browsers: BROWSERS.slice(0, 1) };
// The browsers at the width of a phone, where a page may scroll sideways.
const PHONES = { browsers: BROWSERS.filter(({ screen }) => screen.width < 1280) };
// The browser of the dark scheme at the width of a desktop, where the faint text of the
// pages of Material's kind shows.
const DARK = { browsers: BROWSERS.filter(({ scheme, screen }) => scheme === "dark" && screen.width === 1280) };

// Two tests run at the same time, each in folders of its own: test() collects them for
// the suite at the end of this file. A check opens pages at the same time already, one
// for each core, so a second test keeps the cores busy while the first one waits; more
// tests would only slow each other down, and axe-core gives up on a frame of a page
// that takes it more than a second to load into.
const CONCURRENCY = 2;
const tests = [];

function test(name, fn) {
  tests.push({ name, fn });
}

let site;
let browser;

before(async () => {
  site = await mkdtemp(path.join(tmpdir(), "a11y-"));
  await mkdir(path.join(site, "de"));
  const pages = {
    "index.html": page("A palette with the media of each scheme.", FOLLOWS),
    "toggle.html": page("A palette without media.", TOGGLES),
    "stuck.html": page("A toggle that does nothing.", TOGGLES, true),
    "single.html": page("One scheme alone.", []),
    "de/index.html": page("A palette with the media of each scheme.", FOLLOWS),
    "de/toggle.html": page("Eine Palette ohne Medien.", TOGGLES),
  };
  for (const [name, html] of Object.entries(pages)) {
    await writeFile(path.join(site, name), html);
  }
  browser = await launch();
});

after(async () => {
  await browser?.close();
  await rm(site, { recursive: true, force: true });
});

/** The schemes in which a rule fails on a page, at a width of the screen. */
function failing(findings, page, rule, width = 1280) {
  return findings
    .filter((finding) => finding.page === page && finding.rule === rule && finding.width === width)
    .map((finding) => finding.scheme)
    .sort();
}

test("every page is checked in the scheme that the system or the toggle shows", async () => {
  const { pages, same, findings } = await checkSite(browser, site, [], null, QUICK);

  assert.deepEqual(pages, ["de/toggle.html", "index.html", "single.html", "stuck.html", "toggle.html"]);
  assert.deepEqual(same, ["de/index.html"]);
  assert.deepEqual(failing(findings, "index.html", "color-contrast"), ["dark"]);
  assert.deepEqual(failing(findings, "toggle.html", "color-contrast"), ["dark"]);
  assert.deepEqual(failing(findings, "de/toggle.html", "color-contrast"), ["dark"]);
  assert.deepEqual(failing(findings, "single.html", "color-contrast"), []);
  assert.deepEqual(failing(findings, "single.html", "color-scheme"), []);
  assert.deepEqual(failing(findings, "stuck.html", "color-scheme"), ["dark"]);
  assert.deepEqual(failing(findings, "stuck.html", "color-contrast"), []);
  const unshown = findings.find((finding) => finding.rule === "color-scheme");
  assert.equal(unshown.impact, "serious");
  assert.match(unshown.help, /doesn't show the dark scheme/);
  // The same at the width of a phone, in the browser of each scheme there.
  assert.deepEqual(failing(findings, "index.html", "color-contrast", 320), ["dark"]);
  assert.deepEqual(failing(findings, "stuck.html", "color-scheme", 320), ["dark"]);
  assert.deepEqual(failing(findings, "single.html", "color-contrast", 320), []);
});

test("a page that shows its scheme a moment after it loaded is waited for", async (t) => {
  const built = await mkdtemp(path.join(tmpdir(), "a11y-late-"));
  t.after(() => rm(built, { recursive: true, force: true }));
  // Its script shows the scheme a second after the event load, which the check waits for.
  const late = page("Its palette shows a moment later.", FOLLOWS)
    .replace("show(index);", "addEventListener(\"load\", () => setTimeout(() => show(index), 1_000));");
  await writeFile(path.join(built, "late.html"), late);
  const { findings } = await checkSite(browser, built, [], null, DARK);

  assert.deepEqual(failing(findings, "late.html", "color-contrast"), ["dark"]);
  assert.deepEqual(failing(findings, "late.html", "color-scheme"), []);
});

test("the text inside a fold of the page of the automation is checked as well", async (t) => {
  const folded = await mkdtemp(path.join(tmpdir(), "a11y-fold-"));
  t.after(() => rm(folded, { recursive: true, force: true }));
  const fold = '<details class="blueprint-fold"><summary>Title</summary><p>Faint words.</p></details>';
  await writeFile(path.join(folded, "index.html"), page("", FOLLOWS).replace("<p></p>", fold));

  const { findings } = await checkSite(browser, folded, [], null, DARK);

  const faint = findings.find((finding) => finding.rule === "color-contrast");
  assert.equal(faint.scheme, "dark");
  assert.ok(faint.elements.some((element) => /\bp\b/.test(element)), faint.elements.join());
});

test("the text inside every other fold is checked as well, also of folds that close each other", async (t) => {
  const built = await mkdtemp(path.join(tmpdir(), "a11y-folds-"));
  t.after(() => rm(built, { recursive: true, force: true }));
  const folds = '<details name="one"><summary>First</summary><p id="first">Faint words.</p></details>' +
    '<details name="one"><summary>Second</summary><p id="second">More faint words.</p><div style="width: 700px">Wide</div></details>';
  await writeFile(path.join(built, "index.html"), styled(folds, "p { color: #eee; }"));

  const { findings } = await checkSite(browser, built, [], null, { browsers: PHONES.browsers.slice(0, 1) });

  assert.deepEqual(findings.find((finding) => finding.rule === "color-contrast").elements, ["#first", "#second"]);
  assert.deepEqual(findings.find((finding) => finding.rule === "reflow").elements, ['div "Wide"']);
});

test("the pages named are checked alone", async () => {
  const { pages, same } = await checkSite(browser, site, ["single.html"], null, ONE);

  assert.deepEqual(pages, ["single.html"]);
  assert.deepEqual(same, []);
});

test("an annotation names the Markdown of a page, also of a further language", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "a11y-docs-"));
  try {
    await mkdir(path.join(root, "docs", "guide"), { recursive: true });
    for (const name of ["README.md", "guide.de.md", "guide.pt-BR.md", "guide/index.md"]) {
      await writeFile(path.join(root, "docs", name), "# Page\n");
    }
    assert.equal(sourceOf("index.html", root), "docs/README.md");
    assert.equal(sourceOf("de/guide.html", root), "docs/guide.de.md");
    assert.equal(sourceOf("pt-BR/guide.html", root), "docs/guide.pt-BR.md");
    assert.equal(sourceOf("guide.html", root), "docs/guide/index.md");
    assert.equal(sourceOf("gone.html", root), undefined);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("a value of an annotation keeps its lines and its separators", () => {
  assert.equal(escaped("50%\r\na"), "50%25%0D%0Aa");
  assert.equal(escaped("docs/a,b:c.md", true), "docs/a%2Cb%3Ac.md");
});

function clean(text) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Page</title></head><body><main><h1>${text}</h1></main></body></html>`;
}

// Text too faint to read in both schemes, each its own element.
function faint(paragraphs = 1) {
  const text = "<p>Too faint.</p>".repeat(paragraphs);
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Page</title><style>p { color: #eee; }</style></head><body><main><h1>Faint</h1>${text}</main></body></html>`;
}

/** A small repository with a built website: a clean home page, a page with a
 * violation whose Markdown is in docs/, and one with a violation that has none. */
async function repository(t, accepted) {
  const root = await mkdtemp(path.join(tmpdir(), "a11y-repo-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  const built = path.join(root, "site");
  await mkdir(path.join(built, "assets"), { recursive: true });
  await mkdir(path.join(root, ".github"));
  await mkdir(path.join(root, "docs"));
  await writeFile(path.join(root, "docs", "faint.md"), "# Faint\n");
  await writeFile(path.join(root, "mkdocs.yml"), "site_name: Test\n");
  await writeFile(path.join(built, "assets", "theme.css"), "body { margin: 0; }\n");
  await writeFile(path.join(built, "index.html"), clean("Home"));
  await writeFile(path.join(built, "faint.html"), faint());
  await writeFile(path.join(built, "hook.html"), faint());
  if (accepted !== undefined) {
    await writeFile(path.join(root, ".github", "a11y-accepted.toml"), accepted);
  }
  return { root, built };
}

// The variables of a runner, which a run of the command line has only when the test
// says so.
const RUNNER = ["GITHUB_ACTIONS", "REPORT_ONLY", "GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT"];

/** Runs the command line of the check, with what it logged and, on a runner (the
 * option onRunner), its summary and outputs: with variables of its own beside those of
 * this process, and a log of its own, so that it runs at the same time as other tests.
 * It checks in the browser of the tests, or starts a Chrome of its own, as the command
 * line does, when the test asks for one (ownChrome) or names one in CHROME; in the
 * browser ONE, or in each browser with the option every. */
async function run(repo, argv, { onRunner = false, ownChrome = false, every = false, ...vars } = {}) {
  const lines = [];
  const summaryFile = path.join(repo.root, "summary.md");
  const outputFile = path.join(repo.root, "output.txt");
  await writeFile(summaryFile, "");
  await writeFile(outputFile, "");
  const env = Object.fromEntries(Object.entries(process.env).filter(([name]) => !RUNNER.includes(name)));
  Object.assign(env, vars);
  if (onRunner) {
    Object.assign(env, { GITHUB_ACTIONS: "true", GITHUB_STEP_SUMMARY: summaryFile, GITHUB_OUTPUT: outputFile });
  }
  const status = await main(argv, repo.root, {
    env,
    log: (line) => lines.push(line),
    logError: (line) => lines.push(line),
    browser: ownChrome || vars.CHROME ? null : browser,
    browsers: every ? BROWSERS : ONE.browsers,
  });
  return {
    status,
    lines,
    summary: await readFile(summaryFile, "utf-8"),
    output: await readFile(outputFile, "utf-8"),
  };
}

function entry(name, rule = "color-contrast") {
  return `\n[[accepted]]\npage = "${name}"\nrule = "${rule}"\nreason = "Its colors are the demo."\n`;
}

test("a new violation fails, as an annotation at its Markdown or at mkdocs.yml", async (t) => {
  const repo = await repository(t);
  const { status, lines, summary } = await run(repo, [repo.built], { onRunner: true });

  assert.equal(status, 1);
  const annotations = lines.filter((line) => line.startsWith("::error "));
  assert.equal(annotations.length, 2);
  assert.match(annotations[0], /^::error file=docs\/faint\.md,title=Accessibility%3A color-contrast on faint\.html::/);
  assert.match(annotations[1], /^::error file=mkdocs\.yml,title=Accessibility%3A color-contrast on hook\.html::/);
  assert.match(summary, /2 serious or critical violation\(s\)/);
  assert.match(summary, /How to fix it/);
  assert.match(summary, /goes into `\.github\/a11y-accepted\.toml`, with its page, its rule and the reason/);
});

test("without a runner, a violation shows as a line of the log, from a Chrome of its own in each browser", async (t) => {
  const repo = await repository(t);
  const { status, lines } = await run(repo, [repo.built, "faint.html"], { ownChrome: true, every: true });

  assert.equal(status, 1);
  assert.match(lines[0], /^serious color-contrast on faint\.html: .* in light and dark at 1280 px, light and dark at 320 px, /);
  assert.match(lines.at(-1), /on 1 page\(s\) in the light and the dark scheme, at 1280 and 320 px wide\.$/);
});

test("a violation that the file accepts passes with its reason, and only that one", async (t) => {
  const repo = await repository(t, entry("faint.html"));
  const { status, lines, summary } = await run(repo, [repo.built], { onRunner: true });

  assert.equal(status, 1);
  assert.equal(lines.filter((line) => line.startsWith("::error ")).length, 1);
  assert.match(summary, /Accepted in `\.github\/a11y-accepted\.toml`, which fail nothing: 1/);
  assert.match(summary, /`faint\.html`, color-contrast: Its colors are the demo\./);
  await writeFile(path.join(repo.root, ".github", "a11y-accepted.toml"), entry("faint.html") + entry("hook.html"));
  const passed = await run(repo, [repo.built], { onRunner: true });
  assert.equal(passed.status, 0);
  assert.match(passed.lines.at(-1), /No new serious or critical violation .* 2 accepted, 0 lesser/);
});

test("an accepted violation that is gone is named, on a page that was checked or that no longer exists", async (t) => {
  const accepted = entry("index.html") + entry("gone.html") + entry("faint.html") + entry("hook.html");
  const repo = await repository(t, accepted);
  const { status, lines, summary } = await run(repo, [repo.built], { onRunner: true });

  assert.equal(status, 0);
  const warned = lines.filter((line) => line.startsWith("::warning "));
  assert.equal(warned.length, 2);
  assert.match(warned[0], /^::warning file=\.github\/a11y-accepted\.toml,title=Accessibility%3A an accepted violation is gone::.*on index\.html/);
  assert.match(warned[1], /on gone\.html/);
  assert.match(summary, /no longer found/);
  const local = await run(repo, [repo.built]);
  assert.ok(local.lines.some((line) => line.startsWith(".github/a11y-accepted.toml accepts color-contrast on index.html")));
});

test("an entry of a page that this run didn't check says nothing", () => {
  const entries = [{ page: "other.html", rule: "a", reason: "r" }];
  assert.deepEqual(sorted([], entries, ["index.html"], ["index.html", "other.html"]).gone, []);
});

test("the error about a file that isn't TOML keeps the error of the parser as its cause", () => {
  assert.throws(
    () => parseAccepted("[[accepted]\n"),
    (error) => error.cause instanceof Error,
  );
});

test("an entry without its reason, or a file that isn't one, stops the check", async (t) => {
  for (const [text, message] of [
    ['[[accepted]]\npage = "a.html"\nrule = "b"\n', /entry 1 has no reason/],
    ['[[accepted]]\npage = "a.html"\nrule = "b"\nreason = "  "\n', /entry 1 has no reason/],
    ["[[accepted]\n", /isn't valid TOML/],
    ["other = 1\n", /the key other means nothing here/],
    ['baseline = "yes"\n', /baseline is true or false/],
    ['accepted = "all"\n', /accepted is a list of tables/],
  ]) {
    assert.throws(() => parseAccepted(text), message);
    const repo = await repository(t, text);
    const { status, lines } = await run(repo, [repo.built]);
    assert.equal(status, 2);
    assert.match(lines[0], message);
    // On a runner it says so at the file and in the summary, also on a fork.
    const seen = await run(repo, [repo.built], { onRunner: true });
    assert.equal(seen.status, 2);
    assert.ok(seen.lines.some((line) =>
      line.startsWith("::error file=.github/a11y-accepted.toml,title=Accessibility%3A the accepted violations::") &&
      message.test(line)));
    assert.match(seen.summary, message);
    assert.match(seen.summary, /How to fix it/);
  }
});

test("a repository without the file of accepted violations has none, and a file that can't be read stops the check", async (t) => {
  const repo = await repository(t);
  const file = path.join(repo.root, ".github", "a11y-accepted.toml");
  assert.equal(await readAccepted(file), "");
  await writeFile(file, "baseline = true\n");
  assert.equal(await readAccepted(file), "baseline = true\n");
  // A folder at that place is no missing file: it isn't to pass as nothing accepted.
  await rm(file);
  await mkdir(file);
  await assert.rejects(readAccepted(file), { code: "EISDIR" });
});

test("the line baseline accepts what a run of every page finds, once", async (t) => {
  const repo = await repository(t, "# What it accepts.\n\n# The first run writes.\nbaseline = true\n");
  const file = path.join(repo.root, ".github", "a11y-accepted.toml");

  const first = await run(repo, [repo.built], { onRunner: true });
  assert.equal(first.status, 0);
  assert.equal(first.lines.filter((line) => line.startsWith("::warning ")).length, 2);
  assert.equal(first.output, "written=true\n");
  assert.match(first.summary, /still has its line `baseline = true`/);
  const written = await readFile(file, "utf-8");
  assert.ok(written.startsWith("# What it accepts.\n\n[[accepted]]\n"));
  assert.doesNotMatch(written, /baseline|first run/);
  const { baseline, entries } = parseAccepted(written);
  assert.equal(baseline, false);
  assert.deepEqual(entries.map((each) => each.page), ["faint.html", "hook.html"]);
  assert.ok(entries.every((each) => /Fix it, or say here why it stays/.test(each.reason)));

  const second = await run(repo, [repo.built], { onRunner: true });
  assert.equal(second.status, 0);
  assert.equal(second.output, "");
  await writeFile(path.join(repo.built, "new.html"), faint());
  const third = await run(repo, [repo.built], { onRunner: true });
  assert.equal(third.status, 1);
  assert.match(third.lines.find((line) => line.startsWith("::error ")), /on new\.html/);
});

test("the line baseline on a website without a violation goes as well, also outside a runner", async (t) => {
  const repo = await repository(t, "baseline = true\n");
  await writeFile(path.join(repo.built, "faint.html"), clean("Faint"));
  await writeFile(path.join(repo.built, "hook.html"), clean("Hook"));

  const { status, lines } = await run(repo, [repo.built]);
  assert.equal(status, 0);
  assert.ok(lines.some((line) => /now accepts the 0 violation/.test(line)));
  assert.equal(await readFile(path.join(repo.root, ".github", "a11y-accepted.toml"), "utf-8"), "");
});

test("a run of some pages with the line baseline reports, and writes nothing", async (t) => {
  const text = "baseline = true\n";
  const repo = await repository(t, text);
  const file = path.join(repo.root, ".github", "a11y-accepted.toml");
  const digest = path.join(repo.root, "digest.json");
  await writeFile(digest, JSON.stringify(await digestOf(repo.built, repo.root)));
  await writeFile(path.join(repo.built, "faint.html"), faint(2));

  const named = await run(repo, [repo.built, "hook.html"], { onRunner: true });
  assert.equal(named.status, 0);
  assert.equal(await readFile(file, "utf-8"), text);
  const changed = await run(repo, [repo.built, "--changed-since", digest], { onRunner: true });
  assert.equal(changed.status, 0);
  assert.equal(changed.output, "");
  assert.equal(await readFile(file, "utf-8"), text);
  assert.match(changed.lines.find((line) => line.startsWith("::warning ")), /on faint\.html/);
});

test("REPORT_ONLY reports a violation as a warning", async (t) => {
  const repo = await repository(t);
  const { status, lines } = await run(repo, [repo.built, "faint.html"], { onRunner: true, REPORT_ONLY: "true" });

  assert.equal(status, 0);
  assert.match(lines[0], /^::warning file=docs\/faint\.md,/);
});

test("the digest leaves out the date and the version of a page and names what every page shares", async (t) => {
  const repo = await repository(t, "");
  const before = await digestOf(repo.built, repo.root);
  assert.deepEqual(Object.keys(before.pages), ["faint.html", "hook.html", "index.html"]);
  // No page names the stylesheet, so any of them may load it.
  assert.deepEqual(Object.keys(before.shared), ["site/assets/theme.css", "mkdocs.yml"]);
  assert.match(before.pages["index.html"], /^[0-9a-f]{64}$/);

  // As the header shows the version of the latest release: the pull request of a release
  // changes it on every page.
  const dated = (date, version) => clean("Home").replace("</main>", `<ul><li class="md-source__fact md-source__fact--version">${version}</li></ul><aside class="md-source-file">${date}</aside></main>`);
  await writeFile(path.join(repo.built, "index.html"), dated("January", "v1.9.0"));
  const january = await digestOf(repo.built, repo.root);
  await writeFile(path.join(repo.built, "index.html"), dated("March", "v1.10.0"));
  const march = await digestOf(repo.built, repo.root);
  assert.deepEqual(changedPages(march, january), { pages: [], reason: "" });
  await writeFile(path.join(repo.built, "index.html"), clean("Other"));
  const other = await digestOf(repo.built, repo.root);
  assert.deepEqual(changedPages(other, march), { pages: ["index.html"], reason: "" });
});

test("a stylesheet or a script counts for the pages that load it", async (t) => {
  const repo = await repository(t, "");
  const { built } = repo;
  const demo = path.join(built, "demo");
  await mkdir(path.join(demo, "text"), { recursive: true });
  const head = (text) => clean("Page").replace("</head>", `${text}</head>`);
  // The home page has the theme and a script of another website, the demo a script that
  // imports another one, whose languages it names; a page writes about that script, and
  // one shows it in a frame. A browser takes tags in upper case and an end tag with a
  // space as well.
  await writeFile(path.join(built, "index.html"), head('<LINK rel="stylesheet" href="assets/theme.css"><script src="https://example.com/far.js"></script>'));
  await writeFile(path.join(demo, "index.html"), head('<SCRIPT type="module">import "./card.js?v=1";</Script >'));
  await writeFile(path.join(built, "faint.html"), clean("Load <code>&lt;script src=card.js&gt;</code>, which is card.js"));
  await writeFile(path.join(built, "hook.html"), clean('<IFRAME src="demo/" title="The demo"></IFRAME>'));
  await writeFile(path.join(demo, "card.js"), 'import("./text/de.mjs"); import("./card.js");\n');
  await writeFile(path.join(demo, "text", "de.mjs"), "export default {};\n");
  // Built from pieces, a name shows nowhere: the file counts for every page.
  await writeFile(path.join(built, "assets", "lunr.de.js"), "// German\n");
  const before = await digestOf(built, repo.root);
  assert.deepEqual(Object.keys(before.shared), ["site/assets/lunr.de.js", "mkdocs.yml"]);

  const after = async (file, text) => {
    const kept = await readFile(path.join(built, file), "utf-8");
    await writeFile(path.join(built, file), text);
    const found = changedPages(await digestOf(built, repo.root), before);
    await writeFile(path.join(built, file), kept);
    return found;
  };
  assert.deepEqual(await after("demo/card.js", 'import("./text/de.mjs");\n'), { pages: ["demo/index.html", "hook.html"], reason: "" });
  assert.deepEqual(await after("demo/text/de.mjs", "export default 1;\n"), { pages: ["demo/index.html", "hook.html"], reason: "" });
  assert.deepEqual(await after("assets/theme.css", "body { margin: 1px; }\n"), { pages: ["hook.html", "index.html"], reason: "" });
  assert.equal((await after("assets/lunr.de.js", "// Deutsch\n")).reason, "`site/assets/lunr.de.js`, which every page shares, differ from main");
});

test("two scripts of one name both count", async (t) => {
  const repo = await repository(t);
  for (const folder of ["a", "b"]) {
    await mkdir(path.join(repo.built, folder));
    await writeFile(path.join(repo.built, folder, "app.js"), `// ${folder}\n`);
  }
  await writeFile(path.join(repo.built, "index.html"), clean('Home<script src="a/app.js"></script>'));
  const before = await digestOf(repo.built, repo.root);
  await writeFile(path.join(repo.built, "b", "app.js"), "// changed\n");
  assert.deepEqual(changedPages(await digestOf(repo.built, repo.root), before), { pages: ["index.html"], reason: "" });
});

test("a violation that the file accepts counts for its page alone, and its reason for none", async (t) => {
  const repo = await repository(t);
  const accepted = (reason) => [{ page: "faint.html", rule: "color-contrast", reason }];
  const before = await digestOf(repo.built, repo.root, accepted("A demo."));
  assert.deepEqual(changedPages(await digestOf(repo.built, repo.root, accepted("Another.")), before), { pages: [], reason: "" });
  assert.deepEqual(changedPages(await digestOf(repo.built, repo.root), before), { pages: ["faint.html"], reason: "" });
  const both = [{ page: "faint.html", rule: "reflow", reason: "A demo." }, ...accepted("A demo.")];
  assert.deepEqual(changedPages(await digestOf(repo.built, repo.root, both), before), { pages: ["faint.html"], reason: "" });
});

test("only a page that differs, or a new one, needs the check, unless what all share differs", () => {
  const before = { format: 2, shared: { a: "1", b: "2", c: "3", d: "4" }, pages: { "x.html": "1", "y.html": "2", "gone.html": "3" } };
  const same = { ...before, pages: { "x.html": "1", "y.html": "changed", "new.html": "4" } };
  assert.deepEqual(changedPages(same, before), { pages: ["y.html", "new.html"], reason: "" });
  // On main, a page that the digest leaves open as well, while it exists.
  assert.deepEqual(changedPages(same, before, ["x.html", "y.html", "gone.html"]), { pages: ["x.html", "y.html", "new.html"], reason: "" });
  assert.equal(changedPages(same, null).pages, null);
  assert.match(changedPages(same, null).reason, /no digest of main/);
  const one = changedPages({ ...before, shared: { ...before.shared, a: "new" } }, before);
  assert.equal(one.pages, null);
  assert.equal(one.reason, "`a`, which every page shares, differ from main");
  const added = changedPages({ ...before, shared: { ...before.shared, e: "5" } }, before);
  assert.match(added.reason, /^`e`/);
  const all = changedPages({ ...before, shared: { a: "9", b: "9", c: "9", d: "9" } }, before);
  assert.match(all.reason, /^`a`, `b`, `c` and 1 more, which/);
});

test("a digest that is missing, broken or of another format counts as none", async (t) => {
  const repo = await repository(t);
  const file = path.join(repo.root, "digest.json");
  assert.equal(await readDigest(file), null);
  for (const text of ["not json", '{"format":1,"shared":{},"pages":{}}', '{"format":2,"pages":{}}', '{"format":2,"shared":{}}']) {
    await writeFile(file, text);
    assert.equal(await readDigest(file), null);
  }
  await writeFile(file, '{"format":2,"shared":{},"pages":{},"open":[]}');
  assert.deepEqual(await readDigest(file), { format: 2, shared: {}, pages: {}, open: [] });
});

test("a pull request checks the pages that differ from the digest of main alone", async (t) => {
  const repo = await repository(t, entry("faint.html") + entry("hook.html"));
  const digest = path.join(repo.root, "digest.json");
  const base = await run(repo, [repo.built, "--write-digest", digest], { onRunner: true });
  assert.equal(base.status, 0);
  assert.match(base.lines.at(-1), /on 3 page\(s\)/);
  const written = JSON.parse(await readFile(digest, "utf-8"));
  assert.equal(written.format, 2);
  // What the file accepts leaves nothing open.
  assert.deepEqual(written.open, []);

  // Nothing differs: no browser starts, as a Chrome that doesn't exist shows.
  const noChrome = path.join(repo.root, "no-chrome");
  const nothing = await run(repo, [repo.built, "--changed-since", digest], { onRunner: true, CHROME: noChrome });
  assert.equal(nothing.status, 0);
  assert.match(nothing.lines[0], /No page differs from the website of main/);
  assert.match(nothing.summary, /No page differs/);
  const quiet = await run(repo, [repo.built, "--changed-since", digest], { CHROME: noChrome });
  assert.equal(quiet.status, 0);

  // A new page with a violation fails; the other pages stay closed.
  await writeFile(path.join(repo.built, "new.html"), faint());
  const one = await run(repo, [repo.built, "--changed-since", digest], { onRunner: true });
  assert.equal(one.status, 1);
  assert.match(one.lines.at(-1), /on the 1 changed page\(s\) of 4 in the light scheme, at 1280 px wide\.$/);
  assert.match(one.lines.find((line) => line.startsWith("::error ")), /on new\.html/);

  // What every page shares differs: every page again, which says why.
  await writeFile(path.join(repo.root, "mkdocs.yml"), "site_name: Other\n");
  const every = await run(repo, [repo.built, "--changed-since", digest], { onRunner: true });
  assert.match(every.lines.at(-1), /on 4 page\(s\)/);
  assert.ok(every.lines.includes("It checked every page, because `mkdocs.yml`, which every page shares, differ from main."));
  assert.match(every.summary, /It checked every page, because `mkdocs\.yml`/);

  // Without a digest, every page as well; pages named are those pages.
  const none = await run(repo, [repo.built, "--changed-since", path.join(repo.root, "none.json")]);
  assert.ok(none.lines.some((line) => /no digest of main/.test(line)));
  const named = await run(repo, [repo.built, "index.html", "--changed-since", digest]);
  assert.equal(named.status, 0);
  assert.match(named.lines.at(-1), /on 1 page\(s\)/);
});

test("a push to main checks the pages that differ and those that the digest leaves open", async (t) => {
  const repo = await repository(t, entry("faint.html"));
  const digest = path.join(repo.root, "digest.json");
  const opened = async () => JSON.parse(await readFile(digest, "utf-8")).open;
  const push = [repo.built, "--changed-since", digest, "--write-digest", digest];

  // The first run has no digest, opens every page and fails on one of them.
  const first = await run(repo, push, { onRunner: true });
  assert.equal(first.status, 1);
  assert.ok(first.lines.some((line) => /no digest of main/.test(line)));
  assert.deepEqual(await opened(), ["hook.html"]);

  // The next one changes another page: the page that failed stays red.
  await writeFile(path.join(repo.built, "index.html"), clean("Home, again"));
  const second = await run(repo, push, { onRunner: true });
  assert.equal(second.status, 1);
  assert.match(second.lines.at(-1), /on the 2 changed page\(s\) of 3 /);
  assert.match(second.lines.find((line) => line.startsWith("::error ")), /on hook\.html/);
  assert.deepEqual(await opened(), ["hook.html"]);
  // A pull request that changes nothing of it answers for nothing.
  const pull = await run(repo, [repo.built, "--changed-since", digest], { onRunner: true });
  assert.equal(pull.status, 0);
  assert.match(pull.lines[0], /No page differs/);

  // A run that ends before it opened its pages leaves them open.
  await writeFile(path.join(repo.built, "index.html"), clean("Home, once more"));
  const stopped = await run(repo, push, { onRunner: true, CHROME: path.join(repo.root, "no-chrome") });
  assert.equal(stopped.status, 2);
  assert.deepEqual(await opened(), ["hook.html", "index.html"]);
  await writeFile(path.join(repo.built, "hook.html"), clean("Hook"));
  const fixed = await run(repo, push, { onRunner: true });
  assert.equal(fixed.status, 0);
  assert.match(fixed.lines.at(-1), /on the 2 changed page\(s\) of 3 /);
  assert.deepEqual(await opened(), []);
  const quiet = await run(repo, push, { onRunner: true, CHROME: path.join(repo.root, "no-chrome") });
  assert.equal(quiet.status, 0);
  assert.deepEqual(await opened(), []);
});

test("a run on main with the line baseline looks at every page", async (t) => {
  const repo = await repository(t, "baseline = true\n");
  const digest = path.join(repo.root, "digest.json");
  await writeFile(digest, JSON.stringify({ ...await digestOf(repo.built, repo.root), open: [] }));
  const { status, lines, output } = await run(repo, [repo.built, "--changed-since", digest, "--write-digest", digest], { onRunner: true });
  assert.equal(status, 0);
  assert.equal(output, "written=true\n");
  assert.ok(lines.some((line) => /^It checked every page, because `\.github\/a11y-accepted\.toml` has its line `baseline = true`\.$/.test(line)));
});

test("pages named alone leave every page open in the digest that they write", async (t) => {
  const repo = await repository(t);
  const digest = path.join(repo.root, "digest.json");
  const { status } = await run(repo, [repo.built, "index.html", "--write-digest", digest]);
  assert.equal(status, 0);
  assert.deepEqual(JSON.parse(await readFile(digest, "utf-8")).open, ["faint.html", "hook.html", "index.html"]);
});

test("a page without a translation stays out when it differs as well", async (t) => {
  const built = await mkdtemp(path.join(tmpdir(), "a11y-same-"));
  t.after(() => rm(built, { recursive: true, force: true }));
  await mkdir(path.join(built, "de"));
  await writeFile(path.join(built, "guide.html"), clean("Guide"));
  await writeFile(path.join(built, "de", "guide.html"), clean("Guide"));
  const { pages, same } = await checkSite(browser, built, [], ["guide.html", "de/guide.html"], ONE);
  assert.deepEqual(pages, ["guide.html"]);
  assert.deepEqual(same, []);
});

test("what the check can't run with stops it with the status 2", async (t) => {
  const repo = await repository(t);
  const usage = await run(repo, []);
  assert.equal(usage.status, 2);
  assert.match(usage.lines[0], /^Usage: /);
  assert.equal((await run(repo, [path.join(repo.root, "docs")])).status, 2);
  assert.equal((await run(repo, [repo.built, "--unknown"])).status, 2);
  const missing = await run(repo, [repo.built, "gone.html"]);
  assert.equal(missing.status, 2);
  assert.match(missing.lines[0], /has no page gone\.html/);
  const chrome = await run(repo, [repo.built], { CHROME: path.join(repo.root, "no-chrome") });
  assert.equal(chrome.status, 2);
  assert.match(chrome.lines[0], /^Chrome doesn't start/);
  assert.match(chrome.lines[1], /CHROME=/);
});

test("the website answers from its folder, and other servers are refused and named", async (t) => {
  const repo = await repository(t);
  await writeFile(path.join(repo.built, "index.html"), clean("Home").replace(
    "</head>",
    '<link rel="canonical" href="https://example.test/project/"></head>',
  ));
  await writeFile(path.join(repo.built, "assets", "data.bin"), "data");
  await writeFile(path.join(repo.built, "assets", "index.html"), clean("Assets"));
  const pictures = ["https://other.test/a.png", "assets/data.bin", "missing.png", "assets/", "/project/%2e%2e%2foutside.png", "50%.png"];
  await writeFile(path.join(repo.built, "asks.html"), clean("Asks").replace(
    "</main>",
    `${pictures.map((source, index) => `<img alt="${index}" src="${source}">`).join("")}</main>`,
  ));
  const { status, lines, summary } = await run(repo, [repo.built, "asks.html"], { onRunner: true });

  assert.equal(status, 0);
  assert.ok(lines.includes("The pages asked other servers, which the check refused: https://other.test."));
  assert.match(summary, /asked other servers, which the check refused: https:\/\/other\.test/);
});

test("a website without a home page has no address of its own", async (t) => {
  const built = await mkdtemp(path.join(tmpdir(), "a11y-home-"));
  t.after(() => rm(built, { recursive: true, force: true }));
  await writeFile(path.join(built, "only.html"), clean("Only"));
  const { pages, findings } = await checkSite(browser, built, [], null, ONE);
  assert.deepEqual(pages, ["only.html"]);
  assert.deepEqual(findings, []);
});

test("a website with a home page without a canonical address is served as well", async (t) => {
  const repo = await repository(t);
  const { pages } = await checkSite(browser, repo.built, ["index.html"], null, ONE);
  assert.deepEqual(pages, ["index.html"]);
});

test("a lesser violation fails nothing, and the summary counts it", async (t) => {
  const repo = await repository(t);
  await writeFile(path.join(repo.built, "lesser.html"), clean("Lesser").replace('lang="en"', 'lang="en" xml:lang="de"'));
  const { status, summary, lines } = await run(repo, [repo.built, "lesser.html"], { onRunner: true });
  assert.equal(status, 0);
  assert.match(summary, /Moderate or minor, which fail nothing: 1 on the pages, of the rules html-xml-lang-mismatch/);
  assert.match(lines.at(-1), /0 accepted, 1 lesser one/);
});

test("the summary lists three elements of a rule and counts the others", async (t) => {
  const repo = await repository(t);
  await writeFile(path.join(repo.built, "faint.html"), faint(5));
  const { summary } = await run(repo, [repo.built, "faint.html"], { onRunner: true, every: true });
  assert.match(summary, /5 element\(s\) in light and dark at 1280 px, light and dark at 320 px, .* and 2 more/);
});

test("two rules on one page follow each other by name", async (t) => {
  const repo = await repository(t);
  await writeFile(path.join(repo.built, "faint.html"), faint().replace("</main>", '<img src="picture.png"></main>'));
  const { lines } = await run(repo, [repo.built, "faint.html"]);
  assert.match(lines[0], /color-contrast/);
  assert.match(lines[1], /image-alt/);
});

/** A page with what the test puts into it and a style of its own. */
function styled(body, style = "") {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Page</title><style>${style}</style></head><body><main><h1>Page</h1>${body}</main></body></html>`;
}

/** What the check names at the width of a phone, page by page: the widest element that
 * overflows on a page that scrolls sideways, and nothing on one that fits; in the
 * browsers of options, or in each one. */
async function reflowed(t, pages, options = {}) {
  const built = await mkdtemp(path.join(tmpdir(), "a11y-reflow-"));
  t.after(() => rm(built, { recursive: true, force: true }));
  for (const [name, [body, style]] of Object.entries(pages)) {
    await writeFile(path.join(built, `${name}.html`), styled(body, style));
  }
  const { findings } = await checkSite(browser, built, [], null, options);
  const found = {};
  for (const name of Object.keys(pages)) {
    const finding = findings.find((each) => each.page === `${name}.html` && each.rule === "reflow");
    found[name] = finding?.elements;
  }
  return { found, findings };
}

const WORD = "unbreakable".repeat(10);

test("a page that scrolls sideways on a phone fails, and names the widest element that overflows", async (t) => {
  const repo = await repository(t);
  await writeFile(path.join(repo.root, "docs", "wide.md"), "# Wide\n");
  await writeFile(path.join(repo.built, "wide.html"), styled(
    '<table class="data wide" style="width: 700px"><tr><td>Name</td><td>Value</td></tr></table>',
  ));
  const { status, lines, summary } = await run(repo, [repo.built, "wide.html"], { onRunner: true, every: true });

  assert.equal(status, 1);
  assert.match(lines[0], /^::error file=docs\/wide\.md,title=Accessibility%3A reflow on wide\.html::The page is \d+ px wide on a screen of 320 px, /);
  assert.match(lines[0], /in light and dark at 320 px, `table\.data\.wide "Name Value"`\./);
  assert.match(lines[0], /https:\/\/www\.w3\.org\/WAI\/WCAG22\/Understanding\/reflow\.html$/);
  assert.match(summary, /\| `wide\.html` \| \[reflow\]\(https:\/\/www\.w3\.org\/WAI\/WCAG22\/Understanding\/reflow\.html\) \| serious \|/);
  assert.match(summary, /\*\*A page that scrolls sideways:\*\* let what is wide wrap, or put it in a frame that scrolls on its own/);
  assert.match(summary, /tabindex="0"/);
});

test("a violation of another rule leaves out what fixes a page that scrolls sideways", async (t) => {
  const repo = await repository(t);
  const { status, summary } = await run(repo, [repo.built, "faint.html"], { onRunner: true });

  assert.equal(status, 1);
  assert.doesNotMatch(summary, /A page that scrolls sideways/);
});

test("a page that scrolls sideways on a phone passes when the file accepts it", async (t) => {
  const repo = await repository(t, entry("wide.html", "reflow"));
  await writeFile(path.join(repo.built, "wide.html"), styled('<div style="width: 700px">Wide</div>'));
  const { status, summary } = await run(repo, [repo.built, "wide.html"], { onRunner: true, every: true });

  assert.equal(status, 0);
  assert.match(summary, /`wide\.html`, reflow: Its colors are the demo\./);
});

test("what fits on a phone, wraps or scrolls in a frame of its own doesn't scroll the page", async (t) => {
  const { found } = await reflowed(t, {
    fits: ['<div style="width: 300px">Fits</div>'],
    wraps: [`<p style="overflow-wrap: anywhere">${WORD}</p>`],
    frame: ['<div tabindex="0" style="overflow-x: auto"><table><tr><td style="width: 700px">Wide</td></tr></table></div>'],
    fixed: ['<div style="position: fixed; top: 0; left: 0; width: 700px">Stays</div>'],
  }, PHONES);

  assert.deepEqual(found, { fits: undefined, wraps: undefined, frame: undefined, fixed: undefined });
});

test("the element that a page names is the widest of those that overflow", async (t) => {
  const { found, findings } = await reflowed(t, {
    // Of what overflows, the widest and not the one that reaches furthest.
    widest: ['<div class="wide" style="width: 700px">Wide</div><div class="far" style="position: relative; left: 800px; width: 100px">Far</div>'],
    // Of an element and one inside it with the same width, the inner one.
    inner: ['<div style="width: 700px"><section id="inner" style="width: 700px">Inner</section></div>'],
    // A word that doesn't wrap leaves its box as wide as the screen.
    word: [`<p>${WORD}</p>`],
    // What stays in a frame or on the screen makes the page no wider, however wide.
    among: [`<div style="position: fixed; width: 2000px"><span>Stays</span></div>
      <div tabindex="0" style="overflow-x: auto"><div style="width: 1500px">Frame</div></div>
      <pre tabindex="0" style="overflow-x: auto">${WORD.repeat(3)}</pre>
      <section class="culprit" style="width: 500px">Wide</section>`],
    // Nothing of the page has a box that overflows, so the page as a whole is named.
    pseudo: ["", 'body::after { content: ""; position: absolute; top: 0; left: 0; width: 900px; height: 1px; }'],
  }, PHONES);

  assert.deepEqual(found.widest, ['div.wide "Wide"']);
  assert.deepEqual(found.inner, ['#inner "Inner"']);
  assert.deepEqual(found.word, [`p "${WORD.slice(0, 40)}"`]);
  assert.deepEqual(found.among, ['section.culprit "Wide"']);
  assert.deepEqual(found.pseudo, ["html"]);
  // In each scheme; that a page fails at the width of a phone alone, the test of the
  // command line above shows, with the widths where it fails.
  assert.deepEqual(failing(findings, "widest.html", "reflow", 320), ["dark", "light"]);
});

// What scrolls sideways on a phone, as Material builds it: a table in the frame that
// its script puts around it, without a link or anything else that takes the focus.
const FRAME = '<div class="md-typeset__scrollwrap" style="overflow-x: auto"><div class="md-typeset__table"><table style="width: 700px"><tr><th>Name</th></tr><tr><td>Value</td></tr></table></div></div>';
const SCRIPT = fileURLToPath(new URL("../mkdocs-blueprint.js", import.meta.url));

/** A page of Material's kind with a table in a frame, and the script of the website. */
function framed(body, script = '<script src="blueprint.js"></script>') {
  return styled(`<article class="md-typeset">${body}</article>${script}`);
}

test("the script of the website gives the focus to what scrolls sideways on a phone", async (t) => {
  const built = await mkdtemp(path.join(tmpdir(), "a11y-frame-"));
  t.after(() => rm(built, { recursive: true, force: true }));
  await copyFile(SCRIPT, path.join(built, "blueprint.js"));
  await writeFile(path.join(built, "bare.html"), framed(FRAME, ""));
  await writeFile(path.join(built, "table.html"), framed(FRAME));
  await writeFile(path.join(built, "code.html"), framed(`<pre><code style="display: block; overflow-x: auto">${WORD}</code></pre>`));
  // A fold is closed when the page loads, so nothing in it can scroll yet.
  await writeFile(path.join(built, "fold.html"), framed(`<details class="blueprint-fold"><summary>Fold</summary>${FRAME}</details>`));
  // At the width of a phone in each scheme, and of a desktop, where the table fits.
  const { findings } = await checkSite(browser, built, [], null, { browsers: [...ONE.browsers, ...PHONES.browsers] });

  const rule = "scrollable-region-focusable";
  // Without the script, the frame fails on a phone alone, where the table doesn't fit.
  assert.deepEqual(failing(findings, "bare.html", rule, 320), ["dark", "light"]);
  assert.deepEqual(failing(findings, "bare.html", rule), []);
  for (const page of ["table.html", "code.html", "fold.html"]) {
    assert.deepEqual(failing(findings, page, rule, 320), [], page);
  }
  // A frame that scrolls is no page that scrolls.
  assert.deepEqual(findings.filter((finding) => finding.rule === "reflow"), []);
});

test("a table takes the focus once a window turns too narrow for it, and not before", async (t) => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  t.after(() => context.close());
  const tab = await context.newPage();
  await tab.setContent(framed(FRAME, ""));
  await tab.addScriptTag({ path: SCRIPT });
  await tab.evaluate(() => {
    window.dispatchEvent(new Event("load"));
  });
  const frame = tab.locator(".md-typeset__scrollwrap");
  const frames = () => tab.evaluate(async () => {
    for (let each = 0; each < 3; each++) {
      await new Promise((resolve) => requestAnimationFrame(resolve));
    }
  });

  await frames();
  assert.equal(await frame.getAttribute("tabindex"), null);
  await tab.setViewportSize({ width: 320, height: 812 });
  await frames();
  assert.equal(await frame.getAttribute("tabindex"), "0");
});

test("the layout of a phone gets its own violations, with the width where they fail", async (t) => {
  const repo = await repository(t);
  await writeFile(path.join(repo.built, "narrow.html"), styled(
    "<p>Too faint on a phone.</p>",
    "@media (max-width: 45em) { p { color: #eee; } }",
  ));
  const { status, lines } = await run(repo, [repo.built, "narrow.html"], { every: true });

  assert.equal(status, 1);
  assert.match(lines[0], /color-contrast on narrow\.html: .*: 1 element\(s\) in light and dark at 320 px, `p`/);
  assert.doesNotMatch(lines[0], /1280/);
  assert.match(lines.at(-1), /on 1 page\(s\) in the light and the dark scheme, at 1280 and 320 px wide\.$/);
});

test("the command line runs the check when node starts the file", async () => {
  const check = fileURLToPath(new URL("./check.mjs", import.meta.url));
  await assert.rejects(promisify(execFile)(process.execPath, [check]), (error) => {
    assert.equal(error.code, 2);
    assert.match(error.stderr, /^Usage: /);
    return true;
  });
});

// The styles of every website, and what of Material's own they build on: the header that
// stays in sight, and the menu, which is a drawer on a narrow window.
const STYLES = fileURLToPath(new URL("../mkdocs-blueprint.css", import.meta.url));
const MATERIAL = `body { margin: 0; } .md-toggle { display: none; } ul { list-style: none; margin: 0; padding: 0; }
.md-header { background: #ddd; height: 48px; position: sticky; top: 0; z-index: 4; }
.md-header__button { display: inline-block; height: 40px; width: 40px; }
.md-nav__title, .md-nav__link { display: block; height: 32px; }
.md-content a { display: block; margin-bottom: 120px; }
@media screen and (max-width: 76.234375em) {
  .md-sidebar--primary { background: #fff; height: 100%; left: -242px; position: fixed; top: 0; transform: translateX(0); width: 242px; z-index: 5; }
  [data-md-toggle="drawer"]:checked ~ .md-container .md-sidebar--primary { transform: translateX(242px); }
  .md-nav--primary, .md-nav--primary .md-nav { background: #fff; height: 100%; left: 0; position: absolute; right: 0; top: 0; z-index: 1; }
  .md-nav__toggle ~ .md-nav { opacity: 0; transform: translateX(100%); }
  .md-nav__toggle:checked ~ .md-nav { opacity: 1; transform: translateX(0); }
}`;

/** A section of the menu, as Material writes it. */
function section(number, head, pages) {
  return `<li class="md-nav__item"><input class="md-nav__toggle md-toggle" type="checkbox" id="__nav_${number}">${head}<nav class="md-nav"><label class="md-nav__title" for="__nav_${number}">Section ${number}</label><ul class="md-nav__list">${pages.map((page) => `<li class="md-nav__item"><a class="md-nav__link" href="#${page}">${page}</a></li>`).join("")}</ul></nav></li>`;
}

/** A tab with a page of Material's kind and the styles and the script of the website, in
 * a window of this width; at() names what has the focus, with the state that it tells,
 * and whether anything of it shows, and press() does so after a key. */
async function material(t, width, content = "") {
  const context = await browser.newContext({ viewport: { width, height: 600 }, reducedMotion: "reduce" });
  t.after(() => context.close());
  const tab = await context.newPage();
  await tab.setContent(`<!doctype html><html lang="en" class="js"><head><meta charset="utf-8"><title>Website</title><style>${MATERIAL}</style></head><body>
<input class="md-toggle" data-md-toggle="drawer" type="checkbox" id="__drawer">
<header class="md-header"><label class="md-header__button" for="__drawer"></label><a href="#">Source</a></header>
<div class="md-container"><div class="md-sidebar md-sidebar--primary"><nav class="md-nav md-nav--primary" aria-label="Navigation"><label class="md-nav__title" for="__drawer"><a href="#">Logo</a></label>
<ul class="md-nav__list"><li class="md-nav__item"><a class="md-nav__link" href="#">Home</a></li>
${section(1, '<label class="md-nav__link" for="__nav_1" tabindex="0">Section 1</label>', ["One", "Two"])}
${section(2, '<div class="md-nav__link md-nav__container"><a class="md-nav__link" href="#">Section 2</a><label class="md-nav__link" for="__nav_2" tabindex="0"><span></span></label></div>', ["Three"])}
</ul></nav></div><main class="md-content"><article class="md-typeset"><h1>Page<a class="headerlink" href="#page">¶</a></h1>${content}<a href="#">Last</a></article></main></div></body></html>`);
  await tab.addStyleTag({ path: STYLES });
  await tab.addScriptTag({ path: SCRIPT });
  await tab.evaluate(() => {
    window.dispatchEvent(new Event("load"));
  });
  // What closes hides once it has moved away, a quarter of a second later.
  const moved = () => tab.evaluate(() => Promise.all(document.getAnimations().map((each) => each.finished)));
  const at = async () => {
    await moved();
    return tab.evaluate(() => {
      const element = document.activeElement;
      const box = element.getBoundingClientRect();
      const top = document.elementFromPoint(box.left + 2, box.top + box.height / 2);
      const name = element.getAttribute("aria-label") ?? element.textContent.trim();
      const state = { true: " open", false: " closed" }[element.getAttribute("aria-expanded")] ?? "";
      return `${name}${state}${element.contains(top) ? "" : ", out of sight"}`;
    });
  };
  const press = async (...keys) => {
    const seen = [];
    for (const key of keys) {
      await tab.keyboard.press(key);
      seen.push(await at());
    }
    return seen;
  };
  return { tab, at, press };
}

test("the keyboard opens the menu of a narrow window and stops on nothing that is closed", async (t) => {
  const { tab, press } = await material(t, 1000);

  // Closed, the menu has no stop but its button.
  assert.deepEqual(await press("Tab", "Tab", "Tab"), ["Navigation closed", "Source", "¶"]);
  await press("Shift+Tab");
  // It opens with the focus in it, and a section opens over the rest of the menu.
  assert.deepEqual(await press("Shift+Tab", "Enter", "Tab", "Tab"), ["Navigation closed", "Logo", "Home", "Section 1 closed"]);
  assert.deepEqual(await press("Space", "Tab", "Tab"), ["Section 1 open", "One", "Two"]);
  // The title of the section leads back to its button.
  assert.deepEqual(await press("Shift+Tab", "Shift+Tab", "Enter"), ["One", "Section 1 open", "Section 1 closed"]);
  // A section with a page of its own has its link and its button.
  assert.deepEqual(await press("Tab", "Tab", "Enter", "Tab"), ["Section 2", "Section 2 closed", "Section 2 open", "Three"]);
  // Escape closes the menu and leads back to its button.
  assert.deepEqual(await press("Escape", "a"), ["Navigation closed", "Navigation closed"]);
  // It opens at the section that is open, and a focus that leaves it closes it.
  assert.deepEqual(await press("Enter", "Tab", "Tab"), ["Section 2 open", "Three", "¶"]);
  assert.equal(await tab.locator("#__drawer").isChecked(), false);
});

test("the menu of a wide window stays as the theme has it", async (t) => {
  const { tab, press } = await material(t, 1280);

  const back = tab.locator('.md-nav .md-nav .md-nav__title[for="__nav_1"]');
  const button = tab.locator('label.md-nav__link[for="__nav_1"]');
  assert.equal(await back.getAttribute("tabindex"), null);
  assert.equal(await button.getAttribute("tabindex"), "0");
  assert.equal(await button.getAttribute("role"), null);
  // Enter opens a section there as well, and the focus stays on its button.
  await button.focus();
  assert.deepEqual(await press("Enter"), ["Section 1"]);
  assert.equal(await tab.locator("#__nav_1").isChecked(), true);
  // Once the window turns narrow, the same labels are the buttons of the drawer.
  await tab.setViewportSize({ width: 800, height: 600 });
  await tab.waitForFunction((label) => label.getAttribute("role") === "button", await back.elementHandle());
  assert.equal(await back.getAttribute("tabindex"), "0");
  await tab.setViewportSize({ width: 1280, height: 600 });
  await tab.waitForFunction((label) => !label.hasAttribute("role"), await back.elementHandle());
  assert.equal(await back.getAttribute("tabindex"), null);
});

test("a reader who goes back through a page sees each link below the header", async (t) => {
  const links = Array.from({ length: 12 }, (_, index) => `<a href="#">Link ${index}</a>`).join("");
  const { tab, press } = await material(t, 1280, links);
  await tab.locator("text=Last").focus();

  const seen = await press(...Array.from({ length: 12 }, () => "Shift+Tab"));

  assert.deepEqual(seen, Array.from({ length: 12 }, (_, index) => `Link ${11 - index}`));
});

test("the frame of a table that takes the focus says which table it is", async (t) => {
  const { tab } = await material(t, 320, `${FRAME}<h2>Prices <a class="headerlink" href="#prices">¶</a></h2>${FRAME}<h2>After</h2>`);

  const frames = tab.locator(".md-typeset__scrollwrap");
  await tab.waitForFunction(() => document.querySelectorAll('.md-typeset__scrollwrap[tabindex="0"]').length === 2);
  assert.deepEqual(await frames.evaluateAll((all) => all.map((each) => [each.getAttribute("role"), each.getAttribute("aria-label")])), [
    ["group", "Page"],
    ["group", "Prices"],
  ]);
});

/** A page that leads to another address at once, as a page of an old address does: by
 * its refresh, or by its script, which takes the query and the fragment along. */
function moved(target, { script = false, lang = "en" } = {}) {
  const leads = script
    ? `<script>location.replace(${JSON.stringify(target)} + location.search + location.hash);</script>`
    : `<meta http-equiv="refresh" content="0; url=${target}">`;
  const language = lang ? ` lang="${lang}"` : "";
  return `<!doctype html><html${language}><head><meta charset="utf-8"><title>This page has moved - Other</title>${leads}</head><body><main><p>This page has moved to <a href="${target}">the website of Other</a>.</p></main></body></html>`;
}

test("a page that leads to another address is checked as it shows, and the summary says where it leads", async (t) => {
  const repo = await repository(t);
  // Pages of another website at the same address, which this folder doesn't have, and
  // of another server.
  await writeFile(path.join(repo.built, "refresh.html"), moved("https://website.test/other/games.html"));
  await writeFile(path.join(repo.built, "script.html"), moved("other/index.html", { script: true }));
  await writeFile(path.join(repo.built, "away.html"), moved("https://other.test/page.html", { script: true }));
  // Without its language, the page itself fails, not the page where it leads.
  await writeFile(path.join(repo.built, "nolang.html"), moved("https://website.test/other/", { lang: "" }));
  const pages = ["refresh.html", "script.html", "away.html", "nolang.html"];
  const { status, lines, summary } = await run(repo, [repo.built, ...pages], { onRunner: true });

  assert.equal(status, 1);
  const annotations = lines.filter((line) => line.startsWith("::error "));
  assert.equal(annotations.length, 1, annotations.join("\n"));
  assert.match(annotations[0], /title=Accessibility%3A html-has-lang on nolang\.html::/);
  const leads = "It checked 4 page(s) that lead to another address, by a refresh or a script, as they show before they leave, and followed none: `away.html` to https://other.test/page.html, `nolang.html` to https://website.test/other/, `refresh.html` to https://website.test/other/games.html and 1 more.";
  assert.ok(lines.includes(leads), lines.join("\n"));
  assert.ok(summary.includes(`\n${leads}\n`), summary);
  // Where a page leads is no server that it asks.
  assert.doesNotMatch(summary, /asked other servers/);

  const { findings, redirects } = await checkSite(browser, repo.built, ["script.html"], null, ONE);
  assert.deepEqual(findings.filter((finding) => finding.impact === "serious" || finding.impact === "critical"), []);
  assert.deepEqual(redirects, [{ page: "script.html", target: "https://website.test/other/index.html" }]);
  const one = await run(repo, [repo.built, "refresh.html"]);
  assert.equal(one.status, 0);
  assert.ok(one.lines.includes("It checked 1 page(s) that lead to another address, by a refresh or a script, as they show before they leave, and followed none: `refresh.html` to https://website.test/other/games.html."));
});

suite("the accessibility check", { concurrency: CONCURRENCY }, () => {
  for (const { name, fn } of tests) {
    nodeTest(name, fn);
  }
});

// axe-core gives up on a frame that takes it more than a second to load into, and drops
// its findings without a word, so this test runs alone, after the others, on idle cores.
nodeTest("a frame of a page loads its own page, which the page doesn't leave for", async (t) => {
  const built = await mkdtemp(path.join(tmpdir(), "a11y-frames-"));
  t.after(() => rm(built, { recursive: true, force: true }));
  await writeFile(path.join(built, "framed.html"), styled('<iframe title="Faint" src="faint.html"></iframe>'));
  await writeFile(path.join(built, "faint.html"), faint());
  const { findings, redirects } = await checkSite(browser, built, ["framed.html"], null, ONE);

  assert.deepEqual(failing(findings, "framed.html", "color-contrast"), ["light"]);
  assert.deepEqual(redirects, []);
});
