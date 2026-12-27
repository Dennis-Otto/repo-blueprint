---
description: "Eine Vorlage für eine eigene Home-Assistant-Integration: HACS und hassfest in jedem Pull Request, Python 3.14 mit voller Abdeckung, Mutations- und Property-Tests und signierte Releases, die HACS installiert, aktuell gehalten von einem Bot."
---

# Vorlage für Home-Assistant-Integrationen mit HACS, hassfest und signierten Releases

Eine eigene Integration für Home Assistant, mit den Prüfungen von Home Assistant selbst in jedem Pull Request und einem Release, das HACS ab dem ersten Merge installiert.

## Eines anlegen

```sh
uvx --from copier==9.19.1 copier copy --data project_type=home-assistant gh:Dennis-Otto/repo-blueprint my-integration
cd my-integration
python3 .github/blueprint.py create
```

Mit [uv](https://docs.astral.sh/uv/) und der GitHub CLI, wie [der Schnellstart](../guide.md#ein-repository-anlegen) zeigt. Copier fragt nach dem Namen, dem Eigentümer und den anderen Antworten, und `create` legt das Repository auf GitHub an, wendet die Einstellungen als Code an und zeigt die Checkliste.

## Was du bekommst

- **Das Beispiel:** `custom_components/<domain>/` mit seinem `manifest.json`, einem Config Flow, Übersetzungen auf Englisch und Deutsch und den Brand-Icons, `hacs.json` und die Tests in `tests/` mit pytest-homeassistant, auf Python 3.14. Ersetze es durch den echten Code; seine Tests zeigen, wie.
- **Bilder der Integration:** `scripts/screenshots.sh` startet Home Assistant in Docker mit `custom_components/`, richtet die Integration über das Onboarding und ihren Config Flow ein und fotografiert ihre Seite, als `docs/images/screenshots/home-assistant.png` und `.dark.png`, neben der Startseite der Website; der Screenshot-Bot erneuert sie, wenn sich sichtbar etwas ändert, und Renovate hält den Home Assistant des Skripts aktuell.
- **Die Schritte von `scripts/check.sh` für diese Art,** auf deinem Rechner wie in der CI: Ruff, mypy und die Tests mit jeder Zeile und jedem Zweig abgedeckt, auf jedem Kern. Ihre Lock-Datei ist für Linux kompiliert, also laufen sie unter Linux wie in der CI, unter Windows in WSL 2 oder im Dev-Container und unter macOS im Dev-Container, wie `CONTRIBUTING.md` und `AGENTS.md` des Repositorys sagen.
- **Die Schritte jeder Art:** die Textdateien, die Diagramme, die Seiten in einer Spalte, die Dateien des Projekts, die Fragmente des Changelogs, die akzeptierten Advisories, die Lock-Dateien, die Version, die Git-Hooks, ShellCheck für die Shell-Skripte und der strenge Build der Website.
- **Auf deinem Rechner:** Python 3.14, das uv mitbringt, wo das System ein älteres hat, unter Linux, in WSL 2 oder im Dev-Container: Home Assistant läuft nicht unter Windows, also auch seine Prüfungen nicht.
- **Die Advisories der Testwerkzeuge, die Home Assistant festlegt:** Das Test-Plugin, pytest-homeassistant, erscheint mit jedem Release von Home Assistant in derselben Version und legt es fest, und Home Assistant legt Pakete wie Pillow genau fest, sodass kein Update der Lock-Datei ihre Advisories beheben kann, bis Home Assistant weitergeht. `osv-scanner.toml` akzeptiert eine solche Version dann mit jedem Advisory, mit seinem Grund und bis zu einem Datum, und `.github/renovate-accepted.json5` hält Renovate von einer Behebung ab, die die Lock-Datei nicht aufnehmen kann, wie [die Fehlerbehebung](../troubleshooting.md#osv-scanner-meldet-eine-version-die-ein-anderes-paket-festlegt) zeigt. Eine neue Integration beginnt mit dem, was der Blueprint akzeptiert, keinem, solange das neueste Home Assistant sie behoben hat.
- **Workflows dieser Art:** die Property-Tests mit neuen zufälligen Eingaben jede Nacht (`properties.yml`) und die Mutationstests mit mutmut jede Woche und in jedem Pull Request, der das Python ändert, ob mutmut es mutieren kann (`mutation.yml`).
- **Alles, was jedes Repository bekommt:** den PR-Coach und den Fix-Bot, den Release-Bot, Renovate, die Einstellungen als Code, den Issue-Assistenten, die Website auf Deutsch und Englisch, die Sicherheitsprüfungen und den Blueprint-Bot, wie [die Anleitung](../guide.md#was-ein-neues-repository-bekommt) sie nennt.

## Die Prüfungen, die ein Pull Request braucht

Das Ruleset *Protect main* aus `.github/repository.toml` lässt einen Pull Request mergen, sobald diese Prüfungen grün sind:

- `check (home-assistant)`: `scripts/check.sh` mit den Werkzeugen von Home Assistant.
- `home-assistant`: die HACS-Action und hassfest, die Validierung von Home Assistant, und das älteste Home Assistant, das die Integration verspricht. Sie läuft in jedem Pull Request und jede Woche auf `main`, nicht noch einmal nach einem Merge. Erreicht HACS oder hassfest GitHub oder das eigene Image nicht, versucht es die Prüfung erneut, insgesamt dreimal; ein Fehler der Integration lässt sie sofort scheitern.
- `lint`, `diagrams`, `docs`, `conventional title`, `codeql`, `dependency-review` und `gitleaks`, die jede Art braucht: jeder Linter in einem Job, die Bilder der Diagramme, der strenge Build der Website, der Titel des Pull Requests mit seinem Eintrag im Changelog, CodeQL, die Prüfung neuer Abhängigkeiten und der Secret-Scan.

### Das älteste Home Assistant

`hacs.json` nennt in `homeassistant` das älteste Home Assistant, das die Integration unterstützt, und HACS bietet jedes Release jedem Home Assistant ab diesem an. Die Tests laufen auf dem neueren Home Assistant der Lock-Datei, das Renovate jeden Monat weiterbewegt. Darum startet die Prüfung `home-assistant` das Image dieses ältesten Releases, `ghcr.io/home-assistant/home-assistant:<minimum>`, installiert dort die Requirements jeder `manifest.json` so, wie Home Assistant es tut, und importiert jedes Modul aus `custom_components/` mit dessen Python und dessen Paketen. Ein Modul, das etwas Neueres braucht, etwa einen Helfer, der erst mit einem späteren Release kam, lässt die Prüfung an seiner Datei fehlschlagen, und der PR-Coach zeigt die zwei Auswege: den Code auf dem Minimum lauffähig halten, oder `homeassistant` in `hacs.json` anheben und das im Changelog sagen. Das Minimum steht weiter nur einmal da, in `hacs.json`, einer Datei des Projekts.

## Auslieferung

Der Merge des Release-Pull-Requests veröffentlicht ein Release mit dem Zip der Integration, das `hacs.json` nennt, also installiert HACS dieses Zip. Das Release hat seine SBOM und die signierte Provenance nach SLSA Build Level 3.

Nach jedem Release, und jede Woche für das neueste, prüft `verify-release.yml` das Zip so, wie HACS es installiert: Das Release hat das Zip, das `hacs.json` nennt, seine `manifest.json` liegt in der obersten Ebene des Zips, mit der Domain des Ordners in `custom_components/` und der Version des Releases, und HACS bietet es richtig an, ein Release jedem Nutzer und eine Beta nur denen, die Betas anzeigen. Eine Beta des Beta-Kanals hat ihre eigene Version in der `manifest.json` ihres Zips, etwa 1.3.0-beta.1, die Home Assistant ihren Testern zeigt ([Entscheidung 0065](../decisions/0065-the-release-verification-checks-the-zip-that-hacs-installs.md), englisch).

## Einmal von Hand

`python3 .github/blueprint.py checklist` hakt jeden Schritt ab, den es sehen kann, und nennt den Rest, jeweils mit seinem Link: die Release-App des Eigentümers mit ihrem privaten Schlüssel, wie [dein eigenes Konto](../own-account.md) zeigt, das Token des Issue-Assistenten, außer seine KI ist aus, OpenSSF Best Practices, die REUSE-API und die Social Preview.

Diese Art bringt diese Schritte dazu:

- Dem Repository die Beschreibung und die Topics geben, die HACS anzeigt und seine Prüfung braucht: Die Antwort `topics` nennt sie in `.github/repository.toml`, und `settings apply` setzt sie.
- Das Repository bei den Default-Repositorys von HACS einreichen: <https://github.com/hacs/default>.

## Ein echtes Repository

<!-- --8<-- [start:real-repository] -->

[HomeDarts for Autodarts](https://github.com/Dennis-Otto/homedarts-for-autodarts) ist aus dem Blueprint entstanden: lokale Steuerung des Boards in Echtzeit, Spiele, Turniere und Statistiken, ohne Cloud-Konto.

Der Workflow Variants probiert jeden Pull Request des Blueprints, der ändert, was die Antworten von HomeDarts for Autodarts rendern, mit ihnen aus, bevor er gemergt wird.

<!-- --8<-- [end:real-repository] -->

Wie sich der Blueprint mit anderen Vorlagen vergleicht: [der Vergleich](../compare.md).
