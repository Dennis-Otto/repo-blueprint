---
description: "Eine Vorlage für eine Desktop-App von Electron in TypeScript: die App in jeder Prüfung in Electron gestartet, ihre Installer für Windows, macOS und Linux im Release-Pull-Request gebaut und in jedem Release attestiert, aus dem sich die installierte App selbst aktualisiert."
---

# Vorlage für eine Electron-App mit Installern für Windows, macOS und Linux

Eine Desktop-App von Electron in TypeScript auf Node 24, mit den Voreinstellungen der Sicherheits-Checkliste von Electron. Der Release-Pull-Request baut ihre Installer auf Windows, macOS und Linux und startet dort die installierte App, und jedes Release trägt sie, attestiert wie jedes andere Asset, mit den Dateien, aus denen sich die installierte App selbst aktualisiert.

## Eine anlegen

```sh
uvx --from copier==9.19.1 copier copy --data project_type=electron-app gh:Dennis-Otto/repo-blueprint my-app
cd my-app
python3 .github/blueprint.py create
```

Mit [uv](https://docs.astral.sh/uv/) und der GitHub CLI, wie [der Schnellstart](../guide.md#ein-repository-anlegen) zeigt. Copier fragt nach dem Namen, dem Eigentümer und den übrigen Antworten, und `create` legt das Repository auf GitHub an, wendet die Einstellungen als Code an und zeigt die Checkliste.

## Was du bekommst

- **Das Beispiel:** ein Fenster, das grüßt, in drei Teilen, wie Electron sie ausführt: der Hauptprozess in `src/main/`, das Preload-Skript in `src/preload/index.cts` und die Seite in `src/renderer/`, mit Code für alle in `src/shared/`. Jede Seite läuft in der Sandbox von Chromium, mit Context Isolation und ohne Node, und erreicht die App nur über die Aufrufe von `window.app`, die ihr das Preload-Skript gibt. Die Seiten kommen von `app://bundle/` statt von `file://`, unter einer Content Security Policy ohne Inline-Skript, und die App blockiert jede Navigation weg, jedes neue Fenster und jede Berechtigung. `npm start` startet sie. Ersetze den Gruß durch die echte App; ihre Tests zeigen, wie man den Hauptprozess mit Fakes von Electron testet.
- **Die Schritte von `scripts/check.sh` für diese Art,** auf deinem Rechner wie in der CI: die eines Node-Pakets, die Lock-Datei, Biome, tsc und node:test mit jeder Zeile, jedem Zweig und jeder Funktion abgedeckt, und dann *App*. Er baut die App und startet sie mit `scripts/e2e-app.mjs` in Electron, das fehlschlägt, wenn die Seite `require`, `process` oder sonst etwas von Node erreicht, und dann den End-to-End-Test des Projekts, `test/e2e.mjs`, gegen ihr Fenster ausführt: der des Beispiels grüßt durch es. Ein Test, der Minuten dauert, kann in Teilen laufen: `test/e2e.mjs` exportiert, wie viele er hat, etwa `export const parts = 2`, und sein Default-Export bekommt als drittes Argument die Nummer des Teils, der läuft, oder 0 für den ganzen Test. Die CI führt die Teile dann nebeneinander auf demselben Runner aus, jeden in einer eigenen App auf einem eigenen virtuellen Bildschirm; unter Windows, unter macOS und auf deinem Bildschirm läuft der ganze Test in einer App. Die Einstiege der Prozesse, `src/**/index.ts` und das Preload-Skript, die nur Electron ausführt, deckt dieser Schritt ab. `npm ci --ignore-scripts` lässt den Download von Electron mit dem Installationsskript seines Pakets aus, darum führt `scripts/fetch-electron.mjs` dieses Skript bewusst aus, das das Programm gegen die Prüfsummen des gesperrten Pakets prüft.
- **Die Installer:** `scripts/build-installers.sh` baut die des Systems, auf dem es läuft, mit [electron-builder](https://www.electron.build/) nach `electron-builder.yml`: eine `.exe` von NSIS für Windows, ein `.dmg` und das Zip der Updates für macOS auf Apple Silicon und auf Intel und ein AppImage für Linux, jeweils mit der `latest*.yml`, aus der eine installierte App von einem Release erfährt. Sie sind unsigniert, bis die Secrets einer Signatur gesetzt sind; `docs/releases.md` des neuen Repositorys sagt, wie man sie öffnet und was eine Signatur braucht.
- **Workflows dieser Art:** *Installers* (`installers.yml`), der im Release-Pull-Request, und von Hand für jeden Branch, die Installer auf Windows, macOS und Linux baut, dort die installierte App startet und sie eine Woche als Artefakte behält, und das neueste Node auf `main` (`newest-node.yml`).
- **Die Schritte jeder Art:** die Textdateien, die Diagramme, die Seiten in einer Spalte, die Dateien des Projekts, die Fragmente des Changelogs, die akzeptierten Advisories, die Lock-Dateien, die Version, die Git-Hooks, ShellCheck für die Shell-Skripte und der strenge Build der Website.
- **Auf deinem Rechner:** Node 24 oder neuer.
- **Alles, was jedes Repository bekommt:** den PR-Coach und den Fix-Bot, den Release-Bot, Renovate, die Einstellungen als Code, den Issue-Assistenten, die Website auf Deutsch und Englisch, die Sicherheitsprüfungen und den Blueprint-Bot, wie [die Anleitung](../guide.md#was-ein-neues-repository-bekommt) sie nennt.

## Die Prüfungen, die ein Pull Request braucht

Das Ruleset *Protect main* von `.github/repository.toml` lässt einen Pull Request mergen, sobald diese Prüfungen grün sind:

- `check (node)`: `scripts/check.sh` mit den Werkzeugen von Node, mit der in Electron gestarteten App unter Linux.
- `installers`: die Installer, auf Windows, macOS und Linux gebaut, jeweils in einem eigenen Job, und die dort gestartete installierte App; nur im Release-Pull-Request, in dem einer Änderung übersprungen, was als bestanden zählt. Er braucht die der Systeme, die das Release braucht, und warnt bei einem anderen nur, wie der nächste Abschnitt sagt.
- `lint`, `diagrams`, `docs`, `conventional title`, `codeql`, `dependency-review` und `gitleaks`, die jede Art braucht: jeder Linter in einem Job, die Bilder der Diagramme, der strenge Build der Website, der Titel des Pull Requests mit seinem Eintrag im Changelog, CodeQL, die Prüfung neuer Abhängigkeiten und der Secret-Scan.

## Auslieferung

Der Merge des Release-Pull-Requests veröffentlicht das Release. Sein isolierter Build baut die Installer aus dem signierten Tag, jeweils auf Windows, macOS und Linux, in Jobs mit einem Token, das nur lesen darf, und ohne Secret, und startet auf jedem die installierte App. Der Job, der das Release attestiert, nimmt sie dann, attestiert sie mit den SBOMs und der signierten Provenance nach SLSA Build Level 3 und hängt sie an, und *Verify the release* prüft, dass ein Installer jedes Systems da ist und jede `latest*.yml` die Version, Installer des Releases und deren SHA-512 nennt, ohne den eine installierte App das Update ablehnt. Eine installierte App liest sie mit [electron-updater](https://www.electron.build/docs/features/auto-update/) und aktualisiert sich selbst: auf Windows und Linux unsigniert, auf macOS erst, wenn die App signiert ist. Harden-Runner zeichnet den Verkehr der Builds auf Windows und macOS auf, wo es nicht blockieren kann. [Entscheidung 1180](../decisions/1180-an-electron-app-ships-its-installers-in-its-release.md) hält fest, warum.

### Systeme, ohne die ein Release auskommen darf

Das Release braucht die Installer jedes Systems, außer die Repository-Variable `INSTALLERS_REQUIRED` nennt einige von `windows`, `macos` und `linux`, durch Leerzeichen getrennt, unter `[variables]` von `.github/repository.project.toml`, die der Settings-Bot anwendet:

```toml
[variables]
INSTALLERS_REQUIRED = "windows"
```

Die Installer eines anderen Systems werden weiter gebaut, im Release-Pull-Request und im Release, dürfen aber fehlschlagen oder keinen Runner finden, wie es die macOS-Runner eines Kontos oft nicht tun: Die Prüfung *installers* besteht mit einer Warnung, die das System und den Grund nennt, etwa *not acquired by Runner*, und das Release nimmt die Installer, die da sind, sagt in seinen Notizen, ohne welche Systeme es auskommt, und wird veröffentlicht. *Verify the release* prüft jedes System, dessen Installer das Release hat, und jedes, das es braucht. Eine App, die auf einem System installiert ist, ohne das ein Release auskommt, findet dort keine `latest*.yml` dafür und bleibt bei ihrer Version, bis ein Release sie wieder bringt. [Entscheidung 1364](../decisions/1364-a-release-may-go-without-the-installers-of-a-system.md) hält fest, warum.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/how-an-electron-app-reaches-its-users.de.dark.svg">
  <img src="../images/diagrams/how-an-electron-app-reaches-its-users.de.svg" alt="Wie eine Electron-App zu ihren Nutzern kommt: Der Release-Pull-Request baut die Installer auf Windows, macOS und Linux und startet auf jedem die installierte App. Sein Merge veröffentlicht das Release, dessen isolierter Build die Installer aus dem signierten Tag auf jedem System baut; der Job, der das Release attestiert, attestiert sie und hängt sie mit den Dateien der Updates an. Verify the release prüft sie, und die installierte App aktualisiert sich aus dem neuesten Release.">
</picture>

## Einmal von Hand

`python3 .github/blueprint.py checklist` hakt jeden Schritt ab, den es sehen kann, und nennt den Rest, jeweils mit seinem Link: die Release-App des Eigentümers mit ihrem privaten Schlüssel, wie [dein eigenes Konto](../own-account.md) zeigt, das Token des Issue-Assistenten, außer seine KI ist aus, OpenSSF Best Practices, die REUSE-API und die Social Preview.

Diese Art bringt diese Schritte dazu:

- Nach dem ersten Release einen Installer von Hand auf jedem System ausprobieren, für das die App ist; sie sind unsigniert, bis die Secrets einer Signatur gesetzt sind, und `docs/releases.md` des neuen Repositorys sagt, wie jedes System einen öffnet.

GitHub sieht nicht, ob du sie ausprobiert hast, also nennt die Checkliste das als einen Schritt, den sie nicht abhaken kann.

## Ein echtes Repository

<!-- --8<-- [start:real-repository] -->

[Promptline](https://github.com/Dennis-Otto/promptline) ist aus dem Blueprint entstanden: ein KI-zentrierter Vektoreditor für xTool-Laser, dessen Chat parametrische Entwürfe zeichnet.

<!-- --8<-- [end:real-repository] -->

Wie sich der Blueprint mit anderen Vorlagen vergleicht: [der Vergleich](../compare.md).
