#!/usr/bin/env bash
# The trial build of decision 0160: the website of a commit of the blueprint, built
# unchanged with a release of Zensical, then taken through the steps of blueprint.py
# that need no generator and through `blueprint.py site-check`, as the check docs
# takes the build of MkDocs. Run it at each release of Zensical, and by 1 February
# 2027 at the latest, and write what it finds into #872 and its decision record. It
# is no job of the CI (decision 0160): a check that may fail is a red mark nobody
# reads.
#
#   bash scripts/zensical-trial.sh [VERSION] [COMMIT]
#
# VERSION is a release of Zensical on PyPI, the newest one without it; COMMIT the
# commit whose website it builds, HEAD without it. It installs Zensical into a
# virtual environment of its own in a folder of its own, builds a copy of the files
# of the commit there and changes nothing in the checkout. ZENSICAL names a zensical
# that is installed already, which it takes instead, and TRIAL a folder that keeps
# the copy, the website and the logs after the run. It ends with a summary: the
# release, whether the build and the strict build pass, the warnings by their kind
# and what site-check finds.
set -euo pipefail

version="${1:-}"
commit="${2:-HEAD}"
root="$(git rev-parse --show-toplevel)"
if [[ -n "${TRIAL:-}" ]]; then
  work="$TRIAL"
  mkdir -p "$work"
else
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
fi

# The first command that runs Python 3, as scripts/check.sh takes it: on Windows,
# python3 can be the alias of the store, which runs no Python.
python=""
for candidate in python3 python py; do
  if command -v "$candidate" >/dev/null 2>&1 &&
    "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
    python="$candidate"
    break
  fi
done
if [[ -z "$python" ]]; then
  echo "zensical-trial.sh: no Python 3.12 or later here." >&2
  exit 2
fi

zensical="${ZENSICAL:-}"
if [[ -z "$zensical" ]]; then
  "$python" -m venv "$work/venv"
  bin="$work/venv/bin"
  [[ -d "$bin" ]] || bin="$work/venv/Scripts"
  "$bin/python" -m pip install --quiet --disable-pip-version-check \
    "zensical${version:+==$version}"
  zensical="$bin/zensical"
fi
release="$("$zensical" --version 2>&1 | tail -n 1)"

# A clone that shares the objects of the checkout, so that the plugin of the dates
# reads the history of each page, as in the Docs workflow.
tree="$work/tree"
rm -rf "$tree"
# Without the variables that point git at the checkout, such as GIT_DIR in a hook.
read -r -a variables <<<"$(git rev-parse --local-env-vars | tr '\n' ' ')"
unset "${variables[@]}"
git clone --quiet --shared --no-checkout "$root" "$tree"
git -C "$tree" checkout --quiet --detach "$commit"
cd "$tree"

# The values of mkdocs.yml that the steps of blueprint.py take, read without its tags,
# such as !ENV, which only a generator resolves.
read_config() {
  "$python" - "$1" <<'PY'
import sys
from pathlib import Path

import yaml


class Loader(yaml.SafeLoader):
    pass


Loader.add_multi_constructor("", lambda loader, suffix, node: None)


def read(path):
    config = yaml.load(path.read_text(encoding="utf-8"), Loader=Loader) or {}
    parent = config.pop("INHERIT", None)
    return merged(read(path.parent / parent), config) if parent else config


def merged(below, above):
    result = dict(below)
    for key, value in above.items():
        both = isinstance(value, dict) and isinstance(result.get(key), dict)
        result[key] = merged(result[key], value) if both else value
    return result


config = read(Path("mkdocs.yml"))
if sys.argv[1] == "languages":
    plugins = config.get("plugins") or {}
    if isinstance(plugins, list):
        plugins = {k: v for p in plugins if isinstance(p, dict) for k, v in p.items()}
    i18n = plugins.get("i18n") or {}
    built = [one for one in i18n.get("languages") or [] if one.get("build", True)]
    built.sort(key=lambda one: not one.get("default"))
    print(" ".join(one["locale"] for one in built) or "en")
else:
    print(config.get(sys.argv[1]) or "")
PY
}
site_name="$(read_config site_name)"
site_url="$(read_config site_url)"
repo_url="$(read_config repo_url)"
read -r -a languages <<<"$(read_config languages)"

# Before the build: the page of the automation, into a copy of docs/ that replaces
# it in the copy of the commit.
flags=()
for language in "${languages[@]}"; do
  flags+=(--language "$language")
done
"$python" blueprint.py website automation "$work/automation" --site-name "$site_name" \
  --repository "$repo_url" "${flags[@]}" >"$work/automation.log" 2>&1 || true
if [[ -d "$work/automation" ]]; then
  cp -R "$work/automation/." docs/
fi

status=0
"$zensical" build -f mkdocs.yml >"$work/build.log" 2>&1 || status=$?
strict=0
"$zensical" build --strict -f mkdocs.yml >"$work/strict.log" 2>&1 || strict=$?
# The strict build stops early; the website is that of the first build.
if ((status == 0)); then
  "$zensical" build -f mkdocs.yml >/dev/null 2>&1 || true
fi

# After the build: the pages, the sitemaps and llms.txt, then the check of the website.
steps=0
if [[ -d site ]]; then
  "$python" blueprint.py website pages site --site-url "$site_url" \
    --repository "$repo_url" >"$work/pages.log" 2>&1 || steps=$?
  "$python" blueprint.py website finish site --site-url "$site_url" --nav mkdocs.yml \
    >"$work/finish.log" 2>&1 || steps=$?
fi
checked=0
"$python" blueprint.py site-check site >"$work/site-check.log" 2>&1 || checked=$?

pages=0
if [[ -d site ]]; then
  pages="$(find site -name '*.html' | wc -l | tr -d ' ')"
fi
# Without the colours of the terminal, which Zensical writes into its log.
sed -i 's/\x1b\[[0-9;]*m//g' "$work/build.log" "$work/strict.log"
warnings="$(grep -c -i 'warning' "$work/build.log" || true)"
echo "Zensical: $release"
echo "Commit: $(git -C "$tree" rev-parse --short HEAD)"
echo "Build: exit $status, $pages page(s), $warnings warning(s); $(grep -E 'issues? found' "$work/build.log" | tail -n 1)"
echo "Strict build: exit $strict"
echo "Steps of blueprint.py after the build: exit $steps"
echo "site-check: exit $checked"
echo
echo "The warnings by their kind, the most frequent first:"
grep -i 'warning' "$work/build.log" |
  sed -E "s/'[^']*'/'…'/g; s/\"[^\"]*\"/\"…\"/g; s/[0-9]+/N/g" |
  sort | uniq -c | sort -rn | head -n 20 || true
echo
echo "What site-check finds, the first lines:"
head -n 30 "$work/site-check.log"
if [[ -n "${TRIAL:-}" ]]; then
  echo
  echo "The copy, the website and the logs are in $work."
fi
