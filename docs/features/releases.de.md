# Releases und Sicherheit

Wie aus einer Änderung ein signiertes Release wird, und die Sicherheitsprüfungen jedes Repositorys.

## Releases

Der Release-Bot hält einen Pull Request mit der nächsten Version, und sein Merge veröffentlicht das Release:

- **Die Version** folgt aus den Titeln der gemergten Pull Requests: `fix` ein Patch, `feat` ein Minor, `!` ein Major, unter 1.0.0 ein Minor.
- **Die Notes** sind der Text der Fragmente in `changelog.d/` und von *Unreleased* im Changelog.
- **Der Build** ist isoliert und hat kein Secret, außer eine Nextcloud-App braucht den Schlüssel, der sie signiert. Seine signierte Provenance erreicht SLSA Build Level 3, und das Release trägt sein Paket und seine SBOMs. Ein Container-Image hat einen eigenen isolierten Build, `build-image.yml`.
- **Geprüft, wie seine Nutzer es können,** gleich nach der Auslieferung, jede Woche und sobald jemand anderes ein Release veröffentlicht.
- **Wer ihn mergt:** Ein Release, das nur Abhängigkeiten aktualisiert, mergt sich einmal am Tag selbst, auch neben einem Commit eines Bots, der kein Release macht, etwa neuen Bildern, und sofort, wenn es eine Schwachstelle behebt. Eines mit einer Änderung einer Person wartet auf den Maintainer, außer das Repository veröffentlicht [einmal am Tag](#einmal-am-tag).
- **Betas:** Wo die Repository-Variable `BETA_CHANNEL` auf true steht, wird außerdem jede Änderung für Nutzer zu einer Beta des nächsten Releases, einem Prerelease für Tester.

**Womit:** Release-please, die Release-App, unveränderliche Releases, `verify-release.yml`.

## Von einer Änderung zum Release

Der Titel eines Pull Requests bestimmt die nächste Version, und der Merge des Release-Pull-Requests erledigt den Rest:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/from-a-change-to-a-release.de.dark.svg">
  <img src="../images/diagrams/from-a-change-to-a-release.de.svg" alt="Von einer Änderung zum Release: Ein Pull Request mit dem Titel fix, feat oder feat! mergt in main, sobald alle Prüfungen grün sind. Der Release-Bot hält einen Release-Pull-Request mit der nächsten Version und dem Text der Fragmente und von Unreleased. Sein Merge signiert zuerst seinen Tag, im nächsten Lauf des Release-Bots, baut dann das Release isoliert, sobald der Tag geprüft ist, signiert und veröffentlicht es, liefert es aus und prüft es, sofort und jede Woche. Mit BETA_CHANNEL wird außerdem jede Änderung für Nutzer zu einer Beta.">
</picture>

Ein Pull Request beschreibt, was er für Nutzer ändert, in einer eigenen Datei, einem Fragment in `changelog.d/`, etwa `changelog.d/dark-mode.md`, unter der Überschrift seiner Art von Änderung, etwa `### Features`.

- **Keine Konflikte:** Eine neue Datei kollidiert mit nichts, also mergen Pull Requests, die gleichzeitig laufen, nacheinander, und ein Release kollidiert mit keinem, der wartet. Eine Zeile unter `## Unreleased` in `CHANGELOG.md` funktioniert weiterhin.
- **Geprüft:** Die Prüfung des Titels, *conventional title*, prüft jedes Fragment eines Pull Requests so, wie das Release es übernimmt, und zählt nur ein neues als seinen Eintrag. `scripts/check.sh` prüft auch jedes Fragment, das auf `main` wartet.
- **Korrigiert:** Eine Überschrift, die sicher eine Art von Änderung meint, etwa `### Fixes` für `### Fixed` oder `## Features` für `### Features`, benennt der Fix-Bot auf dem Branch des Pull Requests um und schlägt sie auf einem aus einem Fork vor. Eine, die einer Art so nahe ist wie einer anderen, etwa `### Change`, bleibt ihrem Autor.
- **Übernommen:** Der Release-Bot verschiebt jedes Fragment in den Abschnitt des Releases und löscht es im selben Commit. Bis dahin zeigt eine Seite der Website, die `CHANGELOG.md` einbindet, die Einträge unter *Unreleased*, gruppiert, wie das Release sie gruppiert.

Die Aufzeichnungen der Entscheidungen nehmen denselben Weg: Ein Pull Request benennt seine Aufzeichnung nach seiner eigenen Nummer oder der des Issues, das er behebt, und lässt den Index in Ruhe, und der Commit, der den Changelog schreibt, schreibt die Zeile jeder neuen Aufzeichnung und den Status jeder Aufzeichnung in `docs/decisions/README.md`, während die Website sie sofort aufführt (Entscheidung 1033).

release-please liest den Titel jedes gemergten Pull Requests, nicht seine ganze Beschreibung ([Entscheidung 0060](../decisions/0060-release-please-reads-the-title-of-each-merged-pull-request.md), englisch). Der Squash-Commit trägt die Beschreibung, und eine Zeile darin, die der strenge Parser von release-please für einen Footer hielt, etwa `**[(Full` aus den Release Notes, die Renovate zitiert, ließ ihn den Commit in einem grünen Lauf überspringen.

Darum schreibt der Release-Bot, bevor release-please läuft, den Titel und die Zeilen `Release-As:` und `BREAKING CHANGE:` jedes gemergten Pull Requests an das Ende seiner Beschreibung, als Override in einem HTML-Kommentar, den die Seite nicht zeigt. Eine Änderung, die GitHub ablehnt, ist eine Warnung, und release-please läuft trotzdem.

Ein Pull Request mit mehreren Änderungen kann sie selbst nennen, in einem eigenen Override: einem HTML-Kommentar in seiner Beschreibung von `BEGIN_COMMIT_OVERRIDE` bis `END_COMMIT_OVERRIDE` mit einem Conventional Commit in jeder Zeile, etwa `fix: …` und `feat: …`. Das Release nimmt dann diese statt des Titels, und der Bericht des Pull Requests nennt die Version, die sich daraus ergibt.

Ein Override, `Release-As:` und `BREAKING CHANGE:` zählen nur im Pull Request einer Person, die zum Repository gehört, als Eigentümer, Mitglied oder Mitwirkender mit Zugriff. Bei einem Pull Request von allen anderen, und bei dem eines Bots, dessen Beschreibung die Release Notes anderer zitiert, zählt nur der Titel, so wie er beim Merge war; ein `!` hinter seinem Typ kennzeichnet eine inkompatible Änderung. Der Release-Bot hält außerdem mit einer Begründung an, wenn die Version des Release-Pull-Requests kein Patch-, Minor- oder Major-Schritt nach der letzten ist und niemand aus dem Repository sie gesetzt hat.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-changelog-without-conflicts.de.dark.svg">
  <img src="../images/diagrams/the-changelog-without-conflicts.de.svg" alt="Der Changelog ohne Konflikte: Zwei Pull Requests fügen je eine eigene Datei zu changelog.d hinzu, also mergen sie nacheinander ohne Konflikt in main. Der Release-Bot schreibt den Abschnitt des nächsten Releases aus den Fragmenten und dem Text von Unreleased in CHANGELOG.md des Release-Pull-Requests und löscht die Fragmente im selben Commit. Sein Merge macht diesen Abschnitt zu den Notes des Releases. Bis dahin zeigt die Website die Einträge der Fragmente unter Unreleased, und der Fix-Bot benennt eine Überschrift eines Fragments um, die sicher eine Art von Änderung meint.">
</picture>

Wann der Release-Pull-Request neu auf `main` gebaut wird ([Entscheidung 0175](../decisions/0175-the-release-pull-request-is-rebuilt-once-before-it-merges.md), englisch):

- **Sofort,** nach einem Merge, der seine Notes ändert, etwa einem `feat`, einem `fix` oder einem `perf`. Seine Prüfungen warten trotzdem, siehe unten.
- **Später,** nach einem Merge, der nichts an dem ändert, was er veröffentlicht, etwa `docs`, `chore`, `ci` oder `test`. Der Pull Request bleibt dann hinter `main` zurück, was nichts aufhält: Sein Changelog nimmt weiter in jedem Lauf die Fragmente aus `main` auf, und die Zusammenfassung des Branch-Bots zeigt ihn als einen, der auf seinen Neubau wartet.
- **Einmal, bevor er gemergt wird:** wenn Auto-Merge für ihn an ist, im täglichen Lauf und in einem Lauf von Hand. Schaltest du Auto-Merge an, während er zurückliegt, startet der Branch-Bot binnen Minuten den Release-Bot. Gemergt wird er eine Runde Prüfungen später, etwa 15 bis 25 Minuten.

Ohne das startete jeder Merge eines Tages jede seiner Prüfungen neu, für ein Release, das gleich blieb. *Update branch* auf ihm kann nur Änderungen bringen, die keine Notes nennen.

### Die Prüfungen laufen einmal, vor dem Merge

Der Release-Pull-Request sammelt die Merges eines Tages und wird einmal gemergt, darum laufen auch seine Prüfungen einmal ([Entscheidung 1472](../decisions/1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md), englisch). Bis dahin startet sein letzter Commit keine, und die Zeile *checks of the release* an ihm sagt, warum.

- **Was sie startet:** Auto-Merge, das du für ihn anschaltest, der tägliche Lauf und ein Lauf des Workflows *Release*, den du von Hand startest oder den eine App mit der Eingabe `wanted` für dich startet, etwa [Repo Pager](https://github.com/Dennis-Otto/repo-pager) mit seinem Knopf 🚀 Veröffentlichen. Ein Lauf mit `wanted` startet die Prüfungen und mergt nichts, während einer von Hand ohne die Eingabe das Release sofort herausbringt. Mit Auto-Merge starten sie binnen Minuten, und das Release wird gemergt, sobald sie bestehen.
- **Nichts mergt ihn ohne sie:** Bis dahin fehlen die Pflichtprüfungen, und GitHub lehnt den Merge ab, ob er von einer Person, von Auto-Merge oder über die API kommt. Wo keine Regel von `main` eine Prüfung verlangt, wie in einem privaten Repository im kostenlosen Tarif, laufen die Prüfungen sofort.
- **Wo du die Releases selbst mergst,** mit `RELEASE_MERGE = "maintainer"`, startet der tägliche Lauf sie einmal am Tag, damit du ein Release findest, das bereit zum Merge ist.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/when-the-release-pull-request-is-rebuilt.de.dark.svg">
  <img src="../images/diagrams/when-the-release-pull-request-is-rebuilt.de.svg" alt="Wann der Release-Pull-Request neu gebaut wird: Ein Merge in main startet den Release-Bot. Solange Auto-Merge für den Release-Pull-Request aus ist, lässt ein Merge, der seine Notes ändert, etwa ein feat, ein fix oder ein perf, release-please ihn neu auf main bauen, und seine Prüfungen warten. Ein Merge, der nichts an dem ändert, was er veröffentlicht, etwa docs, chore, ci oder test, lässt ihn, wie er ist, hinter main, was nichts aufhält. Sobald du Auto-Merge anschaltest, startet der Branch-Bot den Release-Bot, außer ein Lauf von ihm, der seitdem kam, läuft noch. Auch der tägliche Lauf und ein Lauf, den du von Hand startest, starten die Prüfungen. Neu auf main gebaut, laufen seine Prüfungen einmal, und er mergt, sobald sie grün sind. Solange Auto-Merge an ist, baut ihn jeder Merge sofort neu. Der Branch-Bot aktualisiert seinen Branch nie.">
</picture>

### Einmal am Tag

Jedes Release des Blueprints kostet jedes Repository, das ihm folgt, einen Update-Pull-Request mit allen seinen Prüfungen, darum veröffentlicht der Blueprint höchstens einmal am Tag ([Entscheidung 0180](../decisions/0180-the-blueprint-releases-at-most-once-a-day.md), englisch): Seine `.github/repository.toml` setzt die Variable `RELEASE_MERGE` auf `daily`.

- **Was geschieht:** Der Release-Pull-Request sammelt, was seit dem letzten Release gemergt wurde, und der Release-Bot mergt ihn in seinem täglichen Lauf, sobald seine Prüfungen bestehen, nachdem er ihn auf `main` neu gebaut hat. Der Lauf jedes anderen Merges hält ihn nur aktuell, und sein Log sagt, warum er wartet.
- **Wann:** GitHub startet den täglichen Lauf ab 02:25 UTC, derzeit meist Stunden später. Ein Kommentar im Release-Pull-Request sagt, wann er geht.
- **Eines am Tag:** Ein täglicher Lauf an einem Tag (UTC), an dem schon ein Release hinausging, auch eines von Hand, überlässt den Release-Pull-Request dem nächsten.

- **Sofort:** Für einen Fix, der nicht warten kann, etwa einen für die Repositorys, die ein Release kaputt gemacht hat, starte den Workflow *Release* von Hand, unter *Actions → Release → Run workflow* oder mit `gh workflow run release.yml`: Er baut den Release-Pull-Request neu und mergt ihn, sobald seine Prüfungen bestehen. Ein Fix einer Schwachstelle, den Renovate mit `[security]` kennzeichnet, geht von selbst sofort, im Lauf seines Merges. Ein Lauf, den ein Bot startet, etwa der Bot-Health-Bot für einen täglichen Lauf, den GitHub ausließ oder der fehlschlug, hält sich an den Tag wie der tägliche Lauf: Nur der Start einer Person macht ein zweites Release an einem Tag.
- **Warum 02:25 UTC:** 03:25 in Berlin im Winter, 04:25 im Sommer. Es ist die Zeit des Crons, ab der GitHub den täglichen Lauf starten darf: nach dem Cron des täglichen Blicks des Bot-Health-Bots, vor den wöchentlichen Jobs der Repositorys, die ab 03:20 beginnen, und nicht zu einer vollen Stunde, zu der GitHub die meisten Zeitpläne startet. GitHub startet geplante Läufe, wenn es kann, derzeit meist Stunden später, darum kommen das Release und der Rollout später am Tag; kommt der Lauf sehr spät, startet ihn zuerst der Bot-Health-Bot ([Entscheidung 1055](../decisions/1055-github-starts-the-daily-release-hours-after-its-schedule.md)).
- **Ein Repository aus dem Blueprint** beginnt mit `RELEASE_MERGE = "maintainer"`: Sein Maintainer mergt den Release-Pull-Request, und nur ein Release aus Abhängigkeits-Updates mergt sich einmal am Tag selbst. `RELEASE_MERGE = "daily"` unter `[variables]` seiner `.github/repository.project.toml` wählt das tägliche Release, das der Settings-Bot mit dem Merge setzt.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/when-the-release-pull-request-merges.de.dark.svg">
  <img src="../images/diagrams/when-the-release-pull-request-merges.de.svg" alt="Wann der Release-Pull-Request gemergt wird: Wo die Variable RELEASE_MERGE daily ist, wie im Blueprint, mergt der Release-Bot jedes Release selbst. Der Lauf eines Merges in main hält den Release-Pull-Request nur aktuell, außer der Merge behebt eine Schwachstelle, der sofort gemergt wird. Der tägliche Lauf, den GitHub ab 02:25 UTC startet, derzeit meist Stunden später, mergt ihn, sobald seine Prüfungen bestehen, außer an diesem Tag ging schon ein Release hinaus. Ein Lauf von Release, den du von Hand startest, veröffentlicht sofort, für einen Fix, der nicht warten kann. Mit maintainer, der Vorgabe eines neuen Repositorys, mergst du ihn, und nur ein Release aus Abhängigkeits-Updates mergt sich selbst, einmal am Tag. Der Rollout bringt das Release dann in jedes Repository, das dem Blueprint folgt.">
</picture>

Jedes Release beschreibt in seinen SBOMs, als SPDX und als CycloneDX, was es ausliefert: das Paket, das seine Nutzer installieren, oder die Dateien seines Tags ohne die, die das Projekt nur prüfen, testen und dokumentieren, unter dem Namen des Repositorys und der Version des Releases. Ein Scanner eines Nutzers meldet nur die Advisories dessen, was das Release ausliefert, und wendet sein OpenVEX-Dokument darauf an (Entscheidung 0034 der [Entscheidungen](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/README.md)):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/what-the-sboms-of-a-release-describe.de.dark.svg">
  <img src="../images/diagrams/what-the-sboms-of-a-release-describe.de.svg" alt="Was die SBOMs eines Releases beschreiben: Der Build entpackt, was das Release ausliefert, in einen eigenen Ordner: das Zip von HACS, das Wheel, das npm-Paket, das Zip der Chrome-Erweiterung oder die signierte Nextcloud-App, und für eine Action, ein Image oder ein Projekt ohne Paket die Dateien seines Tags ohne die, die das Projekt nur prüfen, testen und dokumentieren. syft, geprüft an seinem sha256, listet die Komponenten, die ein Paket installiert oder die die Quellen deklarieren, unter dem Namen des Repositorys und der Version des Releases, als SPDX und als CycloneDX. Der Build und die Release-Prüfung prüfen, dass beide das Release nennen, und ein Scanner eines Nutzers wendet das OpenVEX-Dokument des Releases auf die SPDX-SBOM an.">
</picture>

Die Prüfung nach einem Release nennt jedes Problem, das sie findet, in einer Annotation und in der Zusammenfassung ihres Laufs, und der Bot-Health-Bot meldet den fehlgeschlagenen Lauf in einem Issue. Das gilt auch für das, was die Prüfung vorzeitig beendet, etwa einen Entwurf, der noch kein veröffentlichtes Release ist, oder einen Download von gitsign mit einer anderen Prüfsumme.

Die Prüfung ist ein eigener Lauf, *Release verification*, den der Release-Bot startet, sobald das Release öffentlich ist und, wo ein Job von ihm es ausliefert, ausgeliefert. So wartet das nächste Release nicht auf sie ([Entscheidung 1480](../decisions/1480-what-follows-a-public-release-has-a-run-of-its-own.md)): An einem vollen Tag des kostenlosen Tarifs wartet jeder Job eine Viertelstunde auf einen Runner. Nur ein Release, das der Release-Bot veröffentlicht hat, startet die Bots, die einem Release folgen ([Entscheidung 0173](../decisions/0173-only-a-run-that-published-a-release-starts-its-followers.md)). Ein Release, das er mit dem Token seines Jobs veröffentlicht, startet keinen Workflow über `release: published`, und die meisten Läufe von *Release* veröffentlichen nichts: Sie halten nur den Release-Pull-Request aktuell. Also startet der letzte Job der Prüfung, *start the bots after the release*, sie von Hand, sobald das Release bestanden hat, auch eines, das der Release-Bot aus einem Entwurf fertiggestellt hat:

- **Was das Release weiterbringt:** der Rollout im Blueprint und die Auslieferung an den Chrome Web Store, wo `PUBLISH_TO` `chrome-web-store` ist. GitHub macht kein Ereignis für das Ende eines Laufs, den das Token eines Jobs gestartet hat, darum startet die Prüfung sie selbst, und ein Fehlschlag von einem meldet sich beim Bot-Health-Bot ([Entscheidung 1485](../decisions/1485-the-verification-starts-what-brings-a-release-on.md)).
- **Wenn einer nie startet:** Zwei Stunden nach einem Release fragt der Bot-Health-Bot, ob seine Prüfung und was nach ihr kommt einen Lauf hatten. Er startet, was fehlt, und öffnet das Issue *What follows a release didn't start*.
- **Issue lifecycle** schließt die Issues, die das Release behebt, mit seinem Link. Ein Prerelease schließt keines, also startet es keinen Durchlauf. Ein Issue, dessen Fixes alle kein Release machen, etwa eine Änderung vom Typ `docs` oder `chore`, wartet auf keines: Gleich nachdem Issue lifecycle es markiert, schließt *Unreleased fixes* es mit einer Zeile, die sagt, warum, außer in einer Vorlage wie dem Blueprint, deren Änderungen andere Repositorys nur mit einem Release erreichen ([Entscheidung 1234](../decisions/1234-an-issue-whose-every-fix-makes-no-release-closes-at-once.md)).
- **Screenshots** rendert die Bilder der neuen Version, aber nicht nach einer Beta und nicht, wo das Repository kein `scripts/screenshots.sh` hat.
- **Ein Aufruf, an dem GitHub dreimal scheitert,** ist eine Warnung, und das Release bleibt grün: Der morgendliche Durchlauf von *Issue lifecycle* und der wöchentliche Lauf von *Screenshots* holen es nach.
- **Einmal:** *Issue lifecycle* folgt nicht mehr dem Ende jedes Laufs von *Release*. `config.toml` des Issue-Assistenten setzt `sweep_after_release_workflow = false` unter `[releases]`, also schreibt sein `install` die `issue-lifecycle.yml` ohne diesen Start, und ein Release geht die Issues einmal durch ([Entscheidung 0182](../decisions/0182-only-the-release-starts-the-sweep-after-a-release.md)).
- **Leise für dich:** Ein Issue, an dem nur Maintainer und Bots beteiligt sind, schließt ohne Kommentar, denn sein Label, sein Meilenstein und das Schließen sagen dasselbe. `comment_on_own_issues = true` unter `[releases]` bringt die Kommentare zurück.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/what-starts-after-a-release.de.dark.svg">
  <img src="../images/diagrams/what-starts-after-a-release.de.svg" alt="Was nach einem Release startet: Ein Lauf des Release-Bots startet nach jedem Merge in main, jeden Tag und von Hand. Nur ein Lauf, der ein Release veröffentlicht oder einen Entwurf fertiggestellt hat, den ein früherer Lauf hinterließ, startet Release verification, einen eigenen Lauf, auf den das nächste Release nicht wartet; jeder andere Lauf hält nur den Release-Pull-Request aktuell. Sobald das Release seine Prüfung bestanden hat, startet der letzte Job dieses Laufs Issue lifecycle, das die Issues, die das Release behebt, mit seinem Link schließt, außer nach einem Prerelease, und Screenshots, das die Bilder der neuen Version rendert, außer nach einer Beta und wo das Repository kein scripts/screenshots.sh hat. Startet GitHub einen davon nicht, holen der morgendliche Durchlauf von Issue lifecycle und der wöchentliche Lauf von Screenshots es nach.">
</picture>

Ein Projekt, das etwas ausliefert, das keine Registry baut, etwa das Zip einer Browser-Erweiterung, baut es mit einem eigenen `scripts/release-assets.sh`. Der Build des Releases führt `bash scripts/release-assets.sh ORDNER VERSION` am Commit des Releases aus, in einem eigenen Job, der nichts schreiben darf und kein Secret hat, mit Node.js und zuerst `npm ci --ignore-scripts`, wo das Projekt eine `package.json` hat. Er attestiert jede Datei, die das Skript schreibt, mit dem Rest des Releases und hängt sie an den Entwurf, bevor das Release veröffentlicht wird; seine SBOMs beschreiben diese Zips und Tarballs, wo keine Registry das Projekt ausliefert, und die Release-Prüfung schlägt bei einem Asset ohne seine signierte Provenance fehl (Entscheidung 0084 der [Entscheidungen](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/README.md)):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/how-a-project-adds-its-own-release-assets.de.dark.svg">
  <img src="../images/diagrams/how-a-project-adds-its-own-release-assets.de.svg" alt="Wie ein Projekt eigene Assets zum Release hinzufügt: Das scripts/release-assets.sh des Projekts baut seine eigenen Assets, etwa das Zip einer Browser-Erweiterung, am Commit des Releases, in einem Job, der nichts schreiben darf, kein Secret hat und nur GitHub, Node.js und npm erreicht. Der Job prüft, dass jedes Asset eine Datei mit einem Namen ist, den GitHub behält, und gibt die Dateien als Artefakt weiter. Der Job des Releases übernimmt sie, nachdem er den signierten Tag geprüft hat, lehnt einen Namen ab, den eines seiner eigenen Assets hat, und attestiert sie mit dem Paket, den SBOMs und den Hinweisen. Alle kommen an den Entwurf, bevor er veröffentlicht wird, und die Release-Prüfung schlägt bei einem Asset ohne seine signierte Provenance fehl.">
</picture>

Scheitert das Skript, bleibt das Release ein Entwurf, und der Job erklärt in der Zusammenfassung seines Laufs, was fehlschlug und wie man es behebt. Nach einer Störung startet man die fehlgeschlagenen Jobs dieses Laufs neu, das stellt den Entwurf fertig. Eine Korrektur des Skripts kommt mit dem nächsten Release, denn der Build läuft auf dem Commit des Releases. Ihr Pull Request braucht daher einen Titel mit `fix:`, und sobald dieses Release draußen ist, löscht man den alten Entwurf von Hand mit `gh release delete vX.Y.Z --yes`, was den signierten Tag behält.

Ein Release von paperless-sync, wie GitHub seine Assets zeigt: die signierte App, ihre Signatur, ihre SBOMs als CycloneDX und SPDX, die Provenance ihres Builds mit ihrem Sigstore-Bundle, die Hinweise zu ihren Abhängigkeiten und die Attestation des Releases:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/github-release.dark.png">
  <img src="../images/github-release.png" alt="Die Assets des Releases v1.2.0 von paperless-sync auf GitHub: paperless-sync.cdx.json, paperless-sync.spdx.json, paperless_sync.tar.gz, paperless_sync.tar.gz.sig, provenance.intoto.jsonl, provenance.sigstore.json und THIRD_PARTY_NOTICES.md, jedes mit seinem sha256 und seiner Größe, dann der Quellcode als zip und tar.gz und die Attestation des Releases">
</picture>

## Sicherheit

Was nach Schwächen sucht:

- **Im Code:** CodeQL, und für das PHP einer Nextcloud-App die Taint-Analyse von Psalm, die die Controller, Dateien und den HTTP-Client von Nextcloud kennt und mit einem Canary in jedem Lauf beweist, dass sie noch sieht.
- **In den Abhängigkeiten:** das Dependency Review jedes Pull Requests, und OSV-Scanner für jede Lock-Datei gegen die OSV-Datenbank.
- **In den Workflows:** zizmor prüft sie, und jede Action ist auf einen Commit-Hash gepinnt.
- **Nach Secrets:** der Secret-Scan jedes Pull Requests, und jede Woche der ganzen Historie.
- **In den Praktiken:** OpenSSF Scorecard, und die Antworten von OpenSSF Best Practices und der OSPS Baseline, die der Blueprint garantiert (`.bestpractices.json`).

Was ein Release und seine Nutzer schützt:

- **Release-Tags** sind ohne Schlüssel signiert (gitsign) und werden vor jedem Build geprüft.
- **Jedes Release** listet in seinen SBOMs, als SPDX und CycloneDX, was es ausliefert, mit einem OpenVEX-Dokument der Advisories, die das Projekt akzeptiert.
- **Harden-Runner** zeichnet den Netzwerkverkehr jedes Jobs auf und sperrt in jedem Job, der ein Secret hat oder schreiben darf, jeden Host außer denen, die er braucht. `SECURITY.md` nennt die wenigen Ausnahmen mit ihrem Grund.
- **Findings** scheitert, solange ein Alert von Code Scanning offen ist, den `.github/findings.toml` nicht akzeptiert.

**Womit:** `codeql.yml`, `quick-checks.yml`, `osv-scanner.yml`, `zizmor.yml`, `scorecard.yml`, `findings.yml`, `sbom.yml`.

## App Store

Für eine Nextcloud-App: die Registrierung ihrer ID mit ihrem Zertifikat, einmal, von Hand.

**Womit:** `register-app.yml`.

## Chrome Web Store

Für eine Chrome-Erweiterung: jedes Release kommt in den Chrome Web Store, als das Zip, das das Release bezeugt, nach einer Prüfung seiner Provenance, bei Google angemeldet mit dem OIDC-Token von GitHub und ohne gespeichertes Geheimnis. Ein täglicher Lauf liefert ein Release nach, dessen Prüfung warten musste, und meldet eine Ablehnung oder eine Warnung von Google mit der Lösung.

**Womit:** `publish-store.yml`, `scripts/store-status.mjs`, [die Seite der Art](../kinds/chrome-extension.md).

## Installer

Für eine Electron-App: Der isolierte Build baut ihre Installer aus dem signierten Tag auf Windows, macOS und Linux, jeden auf seinem eigenen System mit einem Token, das nur lesen darf, startet auf jedem die installierte App und attestiert sie mit dem Rest des Releases, mit den `latest*.yml`, aus denen sich die installierte App selbst aktualisiert. Der Release-Pull-Request baut sie vorher genauso, in der Pflichtprüfung *installers*. Die Repository-Variable `INSTALLERS_REQUIRED`, etwa `windows`, nennt die Systeme, deren Installer ein Release braucht; die eines anderen Systems dürfen fehlschlagen oder keinen Runner finden, und das Release kommt ohne sie aus und sagt das in seinen Notizen.

**Womit:** `installers.yml`, `scripts/build-installers.sh`, [die Seite der Art](../kinds/electron-app.md).

## Cloudflare

Für einen Cloudflare Worker: Workers Builds von Cloudflare baut jeden Commit von `main` und liefert nur den Merge des Release-Pull-Requests aus, als die Version des Releases; jeder andere Commit wird eine Version ohne Verkehr. Kein Schlüssel von Cloudflare liegt in GitHub, und die Geheimnisse des Workers liegen bei Cloudflare.

**Womit:** `scripts/deploy-worker.sh`, [die Seite der Art](../kinds/cloudflare-worker.md).
