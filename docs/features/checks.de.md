# Prüfungen und der PR-Coach

Was in jedem Pull Request und auf `main` läuft, wie lange es dauert und wie sich eine Prüfung erklärt, die scheitert.

## Prüfungen

`scripts/check.sh` läuft bei jeder Änderung, auf deinem Rechner wie in der CI: die Tests mit voller Abdeckung, die Typen, das Lint und der Paketbau, mit den Werkzeugen der Art des Projekts.

- **Die Werkzeuge** kommen zuerst: Fehlt eines, das die Art braucht, hält das Skript sofort an und nennt die Befehle, die es einrichten. Die eines Python-Projekts findet es von selbst in `.venv`, und was nur manche Prüfungen brauchen, etwa Docker oder ShellCheck, überlässt es ohne sie der CI.
- **Die Tests** laufen in Python-Projekten auf jedem Kern. Auf einem Linux-Runner mit mindestens 4 GB frei liegen ihre temporären Ordner im Arbeitsspeicher, einem anderen Dateisystem als der Checkout; `--basetemp` in den `addopts` von pytest in `pyproject.toml` nennt stattdessen einen Ordner auf der Platte.
- **Die Textdateien** brauchen einen Durchgang von etwa einer Sekunde für Hunderte Dateien, auch unter Windows, und ein Konfliktmarker, den ein Merge zurückließ, lässt ihn scheitern.
- **Das Markdown** jedes Dokuments folgt den Regeln von markdownlint, auf deinem Rechner mit Node oder Docker; die CI überlässt es der Prüfung *lint*.
- **Die Shell-Skripte** bestehen ShellCheck, das die CI nie überspringt.
- **Was schnell geht:** Die CI hält die Pakete von Composer und npm, krankerl und was mypy über den Code weiß in ihrem Cache und installiert die Python-Werkzeuge mit uv in Sekunden. php-cs-fixer prüft nur die geänderten Dateien.
- **Was nur einen Moment scheitert,** lässt keinen Lauf scheitern: Jeder Download der Workflows versucht es erneut, und ein Schritt, der installiert, baut oder herunterlädt, endet nach fünf Minuten, statt einen Pull Request aufzuhalten.

### Aufzeichnungen der Entscheidungen

Eine Aufzeichnung einer Entscheidung trägt die Nummer ihres Pull Requests oder des Issues, das der Pull Request behebt, die GitHub gemeinsam zählt. Darum nehmen zwei Pull Requests, die jeweils eine Aufzeichnung hinzufügen, nie dieselbe Nummer.

- **Der Index:** `docs/decisions/README.md` überlassen sie dem Release, das die Zeile jeder neuen Aufzeichnung und den Status jeder Aufzeichnung im Commit des Changelogs schreibt; so mergen sie auch ohne Konflikt in Git, und eine mit MkDocs gebaute Website führt jederzeit jede Aufzeichnung auf.
- **Die Prüfung:** Der Schritt *Records of decisions* von `scripts/check.sh` scheitert weiterhin, wenn zwei Aufzeichnungen in `docs/decisions/` dieselbe Nummer tragen, eine Datei des Ordners keine Aufzeichnung ist oder der Index eine Aufzeichnung doppelt aufführt, eine Datei nennt, die es nicht gibt, eine Aufzeichnung unter einer anderen Nummer nennt oder die Aufzeichnungen nicht in der Reihenfolge ihrer Nummern aufführt; in der CI eines Pull Requests scheitert er auch an einer neuen Aufzeichnung, die keine der beiden Nummern trägt, und das Log nennt die Nummer, die sie nehmen soll.
- **Die Korrektur:** `blueprint.py decisions --fix` behebt, was nur der Index falsch hat, etwa die Reihenfolge der Zeilen, und der Fix-Bot committet es; welche Aufzeichnung eine neue Nummer bekommt, bleibt ihrem Autor (Entscheidungen 0135 und 1033 der [Entscheidungen](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/README.md)).

### Übersetzungen

Eine Home-Assistant-Integration, eine Nextcloud-App und eine Chrome-Erweiterung prüfen ihre Übersetzungen im Schritt *Translations*: Jede Sprache hat die Texte ihrer Quelle und keine anderen, und jeder Text hat Worte und die Platzhalter der Quelle, etwa `{name}`, `%s`, `$NAME$` oder `$1` ([Entscheidung 0153](../decisions/0153-the-blueprint-checks-the-catalogs-of-the-translations.md), englisch).

- **Home Assistant:** `translations/*.json` haben die Texte von `strings.json`.
- **Nextcloud:** Jeder Katalog in `l10n/` hat die der anderen, ein Plural so viele Formen, wie sein `pluralForm` nennt, und `l10n/<sprache>.js` die Texte seiner `.json`.
- **Chrome:** `_locales/*/messages.json` haben die der `default_locale`.
- **Ein Schlüssel zweimal in einer Datei,** etwa nach dem Merge zweier Branches, die beide eine Gruppe von Texten ergänzt haben, scheitert auch, denn JSON behält nur den letzten der beiden.
- **Die Korrektur:** `blueprint.py translations --fix` behebt die Reihenfolge, die veralteten Texte und die Kopien, und der Fix-Bot committet es. Ein Text, der einer Sprache fehlt, wartet auf einen Menschen, der ihn schreibt.

**Womit:** Die Werkzeuge der jeweiligen Projektart, per Hash gepinnt.

## Lint

Jeder Linter läuft in einem Job, *lint*, und der Titel mit dem Changelog in einem anderen, *conventional title*; beide melden jeden Fund auf einmal.

- **Die Workflows** (actionlint) und die Liste der erlaubten Actions, die jede Action starten lassen muss, die ein Workflow ausführt, auch die, die diese ihrerseits ausführen.
- **Die Lizenz jeder Datei** (REUSE).
- **Das Markdown jedes Dokuments** (markdownlint).
- **Die Dateien des Blueprints,** mit den Werkzeugen und den Regeln, mit denen der Blueprint sie vor seinem Release prüft, damit ein neueres Ruff oder Biome, das Renovate bringt, an keiner Datei scheitert, die das Projekt nicht ändern kann: sein Python in `.github/` mit Ruff ([Entscheidung 1402](../decisions/1402-the-code-of-the-blueprint-is-linted-with-the-ruff-of-the-blueprint.md), englisch) und in einem Node-Projekt seine Skripte und `tsconfig.json` mit Biome ([Entscheidung 1420](../decisions/1420-the-biome-of-a-project-leaves-the-files-of-the-blueprint-to-the-biome-of-the-blueprint.md), englisch).
- **Hinweise** zur Rechtschreibung auf Englisch und Deutsch (cspell) und zum Stil des Englischen (Vale), in den geänderten Dokumenten. Sie lassen nichts scheitern.
- **Das Sign-off jedes Commits** (DCO).
- **Der Titel jedes Pull Requests** (Conventional Commits).
- **Das Changelog:** ein Eintrag für jede Änderung für Nutzer, ein Fragment in `changelog.d/` oder eine Zeile unter *Unreleased*, geprüft so, wie das Release ihn übernimmt.

**Womit:** `lint.yml`, `pull-request-title.yml`.

## Signierte Commits

Wo die Regeln von `main` signierte Commits verlangen, blockiert GitHub den Merge eines Pull Requests mit einem Commit, dessen Signatur es nicht verifiziert hat. Die Prüfung *signed commits* scheitert an jedem solchen Commit und nennt ihn mit seinem kurzen SHA und dem Grund, den GitHub angibt, etwa `unsigned` oder `unknown_key`, und der PR-Coach sagt, wie man ihn neu signiert. Ein Merge von *Update branch* und ein Commit eines Bots über die API sind verifiziert, und ein Repository ohne die Regel besteht. Die Prüfung startet bei jedem Push, auch aus einem Fork, dessen andere Workflows auf die Freigabe eines Maintainers warten, führt keinen Code des Pull Requests aus und liest nur. Sie bleibt außerhalb der Pflichtprüfungen, weil die Regel von GitHub selbst den Merge schon blockiert und eine Pflichtprüfung die Einstellungen jedes Repositorys umsonst ändern würde (Entscheidung 0098 der [Entscheidungen](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/README.md)).

**Womit:** `pull-request-title.yml`, `python3 .github/blueprint.py coach signatures`.

## Abdeckung

Die Abdeckung der Tests eines Pull Requests im Vergleich zu `main`, Datei für Datei, für seinen neuesten Commit, im Bericht des PR-Coachs, und kein Kommentar dafür, wenn keine Datei ihre Abdeckung ändert; der Name jeder Datei steht als reiner Code da, sodass ein Bericht aus einem Fork damit weder Markdown noch Links noch Erwähnungen posten kann.

**Womit:** `after-checks.yml`.

## Schnelle Prüfungen

Eine Prüfung läuft nur, wo sie ein Ergebnis ändern kann: ein Scanner in den Pull Requests, die ändern, was er liest, auf `main` nur, was eine Vergleichsbasis hält oder veröffentlicht, der Rest jede Woche, und im Release-Pull-Request gar kein Scanner; das neueste Python und das neueste Node prüfen `main` eines Python- oder Node-Projekts dreimal in der Woche, und das neueste und das älteste PHP testen den einer Nextcloud-App.

**Womit:** Die Auslöser und Pfadfilter der Workflows, `newest-python.yml`, `newest-node.yml`, `newest-php.yml`.

## Wann die Prüfungen laufen

Eine Prüfung läuft nur, wo sie ein Ergebnis ändern kann, denn ein Konto bei GitHub führt etwa 20 Jobs gleichzeitig aus, und jeder Job, der nicht fehlschlagen kann, lässt einen Pull Request auf einen Runner warten:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/when-the-checks-run.de.dark.svg">
  <img src="../images/diagrams/when-the-checks-run.de.svg" alt="Wann die Prüfungen laufen: Jeder Pull Request führt die Pflichtprüfungen aus, darunter das Fuzzing, das nur eine Änderung des Python-Codes, seiner Ziele oder seiner Werkzeuge fuzzt, und zizmor, auf dessen Analyse die Regeln von main warten, und die Scanner dessen, was er ändert: OSV-Scanner für eine Lock-Datei und die Link-Prüfung für ein Dokument. Der Release-Pull-Request, der nur den Changelog und die Version ändert, führt die Pflichtprüfungen und zizmor ohne die Scanner aus. Nach einem Merge führt main nur aus, was eine Vergleichsbasis hält oder veröffentlicht. Jede Woche führt main Lint und die CI aus, für das, was kein Commit ändert, die Scanner vollständig, den Secret Scan der ganzen History und die SBOM. Dreimal in der Woche prüft es das neueste Python und Node und das neueste und das älteste PHP.">
</picture>

- **Nach einem Merge:** `main` nimmt einen Pull Request nur auf, wenn er auf dem neuesten Stand ist, also bekommt `main` durch den Merge die Dateien, mit denen die Prüfungen des Pull Requests bestanden haben. Lint und die CI laufen außerdem jede Woche auf `main`, für das, was kein Commit ändert und sich [selbst repariert](self-healing.de.md#pull-requests-reparieren-sich-selbst). `main` führt nur die Tests aus, mit deren Abdeckung der Bericht jedes Pull Requests seine eigene vergleicht, die Analysen, mit denen Code Scanning vergleicht, und was veröffentlicht, etwa die Website und das Release. Lint läuft in den Pull Requests und jede Woche auf `main`, Secret Scan und Fuzzing in den Pull Requests und jede Woche, und die SBOM jede Woche; jedes Release hat eine eigene SBOM.
- **Wenige Jobs mit mehreren Prüfungen:** Jeder Job eines Pushes wartet auf einen eigenen Runner, und die schnellen Prüfungen warteten viel länger, als sie arbeiteten ([Entscheidung 0027](../decisions/0027-few-jobs-that-each-run-several-checks.md), englisch). Darum teilen sie sich ihre Jobs:
  - *lint* führt jeden Linter aus, einen nach dem anderen.
  - *conventional title* prüft den Titel und den Eintrag im Changelog, und die Zeilen `Signed-off-by` und `Co-authored-by` der Commits, die der Merge in seine Nachricht übernimmt: Wörter in Klammern wie *skip ci* darin starteten auf `main` keinen Workflow ([Entscheidung 1482](../decisions/1482-a-release-merges-as-one-commit-of-the-bot.md), englisch).
  - *codeql* analysiert jede Sprache, jede unter der Kategorie ihrer Alerts.
  - *home-assistant* führt HACS, hassfest und die Integration auf dem ältesten Home Assistant ihrer `hacs.json` aus.
  - *gitleaks* und *dependency-review* sind die zwei Jobs des Workflows *Quick checks*, sodass ein Push einen Lauf davon und einen Lauf der Bots nach den Prüfungen startet. Sie bleiben außerhalb von Lint, dessen Lauf für einen neueren Commit den davor abbricht: Ein verspäteter Lauf für einen älteren Commit darf nie eine Pflichtprüfung des neuesten abbrechen ([Entscheidung 0178](../decisions/0178-the-secret-scan-and-the-dependency-review-share-one-workflow.md), englisch).
- **Alles auf einmal:** Jeder Schritt läuft auch, wenn einer davor scheiterte, und der PR-Coach erklärt jede gescheiterte Prüfung eines Jobs mit ihrer eigenen Lösung.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-jobs-of-a-pull-request.de.dark.svg">
  <img src="../images/diagrams/the-jobs-of-a-pull-request.de.svg" alt="Die Jobs eines Pull Requests: Jeder Job eines Pushes wartet auf einen eigenen Runner, und das Konto führt etwa 20 Jobs gleichzeitig aus. Darum teilen sich die schnellen Prüfungen ihre Jobs: lint führt jeden Linter aus, der Job des Titels prüft Titel und Eintrag im Changelog, codeql analysiert jede Sprache unter der Kategorie ihrer Warnungen, und home-assistant führt HACS und hassfest aus. Secret-Scan und Dependency Review sind die zwei Jobs eines Workflows, Quick checks, mit einem Lauf für jeden Commit, außerhalb von Lint, dessen Läufe für einen Pull Request einander abbrechen. signed commits steht für sich, außerhalb der Pflichtprüfungen, weil die Regel von GitHub selbst den Merge schon blockiert. Jeder Schritt läuft auch, wenn einer davor fehlschlug, und der PR-Coach erklärt jede Prüfung eines Jobs, die fehlschlug.">
</picture>

- **Ein Merge wiederholt keine Prüfung seines Pull Requests.** `main` nimmt nur einen Pull Request auf seinem neuesten Stand, darum bringt der Merge genau die Dateien, die die Prüfungen bestanden haben. Nach einem Push fragt die CI zuerst GitHub, ob das so ist, am Hash des Dateibaums, und gibt dann den Coverage-Bericht des Pull Requests weiter, statt erneut zu laufen ([Entscheidung 1472](../decisions/1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md), englisch). Im Zweifel läuft sie: bei einem Push ohne Pull Request, einer übersprungenen oder abgebrochenen Prüfung, einem fehlgeschlagenen letzten Lauf von `main` oder einer Änderung einer Lock-Datei, deren Lauf die Caches der nächsten Pull Requests füllt. Der Lauf jeder Woche prüft immer alles.
- **Der Release-Pull-Request** ändert nur den Changelog und die Version, die nichts an dem ändern, was ein Scanner findet. Im Blueprint steht die Pflichtprüfung *variants* für die Varianten und Updates jeder Projektart: Sie besteht, wenn jede bestanden hat oder keine laufen musste, wie im Release-Pull-Request. Seine Prüfungen [laufen einmal, vor dem Merge](releases.md#die-prüfungen-laufen-einmal-vor-dem-merge).
- **Das neueste Python** führt die Prüfungen eines Python-Projekts dreimal in der Woche auf `main` aus, und von Hand mit `gh workflow run newest-python.yml`, in einem eigenen Workflow, der die CI von `main` grün lässt: das neueste Release, das `check-latest` holt, sobald es erschienen ist, nicht das ältere Python, das der Runner in seinem Cache hält, und die Zusammenfassung des Laufs nennt es. Ein neues Python bricht jeden Pull Request gleichermaßen, und keiner wartet darauf, daher zeigt sich eine Änderung, die nur das neueste Python ablehnt, erst ein paar Tage später ([Entscheidung 1458](../decisions/1458-a-merge-takes-no-runner-for-what-its-pull-request-showed.md)). Ein Fehlschlag hält ein Issue offen, das das Python nennt, mit dem er fehlschlug, und das der nächste Lauf schließt, sobald die Prüfungen wieder bestehen.
- **Das neueste Node** tut dasselbe für ein Node-Paket, in `newest-node.yml`: Die CI prüft das Node aus `.nvmrc`, dieser Workflow das neueste Release von Node, das die Nutzer des Pakets im Bereich von `engines.node` in `package.json` schon verwenden können.
- **Das neueste und das älteste PHP** testen eine Nextcloud-App in `newest-php.yml`, dreimal in der Woche auf `main`, und von Hand ([Entscheidung 1119](../decisions/1119-the-tests-of-a-nextcloud-app-run-on-the-newest-and-the-oldest-php.md), englisch). Die CI führt die Tests mit dem PHP der Werkzeuge der App aus, `config.platform.php` aus `composer.json`, und parst den Code mit dem ältesten PHP aus `appinfo/info.xml` nur.
  - *tests (newest PHP)* führt PHPUnit ohne Abdeckung aus, mit den Werkzeugen aus `composer.lock`, auf dem neuesten PHP, das das gepinnte setup-php als finales Release einrichtet, also nie auf einem Entwicklungs-Build. Renovate bewegt es mit dem Pin.
  - *tests (oldest PHP)* löst das neueste PHPUnit auf, das auf dem ältesten PHP läuft, etwa PHPUnit 11.5 für PHP 8.2, und führt die Tests damit aus. Eine App, deren ältestes PHP das ihrer Werkzeuge ist, überspringt seine Schritte.
  - Ein Fehlschlag der Tests hält das Issue *The tests fail with the newest or the oldest PHP* offen, das der nächste Lauf schließt, sobald beide bestehen. Ein Job, der vor seinen Tests scheiterte, etwa weil Composer bei beiden Versuchen scheiterte, öffnet keines, und der Bot-Health-Bot führt ihn einmal neu aus.
- **Die Runner** sind mit ihrer Version benannt, `ubuntu-24.04`, nicht `ubuntu-latest`: GitHub zieht dieses Label über Wochen Job für Job auf ein neues Image um, wie ab dem 19. Oktober 2026 auf Ubuntu 26.04, sodass die Läufe eines Workflows zufällig auf dem einen oder dem anderen Image landen würden, mit einem anderen Python, ShellCheck und Docker, und wie ein wackeliger Test fehlschlügen. Im Blueprint führt der Workflow Next runner die Varianten jede Woche auf dem nächsten Runner aus, und ein Fehlschlag hält ein Issue offen; sobald sie dort bestehen, zieht ein Release des Blueprints jeden Job dorthin um. Ein eigener Workflow, den ein Update nicht anfasst, behält den Runner, den er nennt: Mit `ubuntu-latest` zieht er mit GitHubs Label um.

## Die eigenen Prüfungen eines Projekts

Das Auto-Merge von GitHub, das die Pull Requests von Renovate und der anderen Bots nutzen, die sich selbst mergen, wartet nur auf die Pflichtprüfungen und übergeht jede andere. Eine Prüfung aus einem eigenen Workflow des Projekts, etwa eine visuelle Prüfung, hält einen solchen Pull Request also nur an, wenn `required_checks` von `[branch]` in `.github/repository.project.toml` sie nennt. Ihren Workflow in der Antwort [`test_workflows`](../reference/questions.md#test_workflows) zu nennen, gibt ihr den Bot für wackelige Tests und den Fix-Bot, macht sie aber nicht zur Pflichtprüfung.

- **Bei jedem Pull Request:** Eine Pflichtprüfung muss bei jedem Pull Request berichten, sonst wartet jeder Pull Request, den sie auslässt, für immer auf sie. Ein Workflow, der nur bei einigen Pfaden läuft, braucht deshalb einen Job, der immer läuft und besteht, wenn sich nichts geändert hat, was er testet, wie die Prüfung `e2e` von homedarts-for-autodarts für ihre End-to-End-Tests in Docker.
- **Nur ein Bericht:** Eine Prüfung, die nur berichtet und deren Fehlschlag keinen Merge anhalten soll, bleibt aus der Liste heraus.
- **Ein Beispiel:** [homedarts-for-autodarts#845](https://github.com/Dennis-Otto/homedarts-for-autodarts/pull/845) hob Home Assistant von 2026.11.3 auf 2026.12.0 und mergte sich selbst, während die visuelle Prüfung des Projekts fehlschlug, da diese Prüfung keine Pflichtprüfung ist: Das Werkzeug der Screenshots fand das Einrichtungsmenü des neuen Home Assistant nicht, und `main` behielt diesen Fehler bis zu einer Behebung fünf Tage später.

**Wie:** `required_checks` von `[branch]` in `.github/repository.project.toml`, das der Settings-Bot in die Regeln von `main` übernimmt.

## Der PR-Coach

Eine Prüfung, die scheitert, erklärt sich selbst, dir und allen, die einen Pull Request schicken, auch aus einem Fork: was sie gefunden hat, warum das wichtig ist und wie man es behebt, mit den Befehlen dafür. Sie tut es in ihrer Zusammenfassung, als ihre Annotation und in einem Kommentar am Pull Request, der jedem Push folgt. `scripts/check.sh` erklärt den Schritt, an dem es scheitert, auch auf deinem Rechner.

**Womit:** `.github/checks.toml`, `.github/checks.project.toml`, `after-checks.yml`, `docs.yml`.

Derselbe Kommentar sagt, was ein Pull Request einer Person bewirkt: die nächste Version und den Eintrag im Changelog, die Abdeckung, die Website mit den Seiten, die er ändert, und die Teile, die die Workflows des Projekts hinzufügen.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-pr-coach.de.dark.svg">
  <img src="../images/diagrams/the-pr-coach.de.svg" alt="Der PR-Coach: Ein Push in einen Pull Request, auch in einen aus einem Fork, startet die Prüfungen. Eine Prüfung, die scheitert, erklärt sich in ihrer Zusammenfassung und als ihre Annotation, aus den Erklärungen von .github/checks.toml und .github/checks.project.toml. Nach den Prüfungen liest der PR-Coach die Check-Runs und ihre Annotationen über die API, ohne Code des Pull Requests auszuführen, und hält einen Kommentar am Pull Request aktuell: einen Abschnitt für jede gescheiterte Prüfung, mit dem Problem, warum es wichtig ist, der Behebung und ihren Befehlen. Du pushst die Behebung, und sobald jede Prüfung besteht, sagt der Kommentar das.">
</picture>

- **In der Prüfung:** Ein Job, der scheitert, endet mit einem Schritt, der die Erklärung seiner Prüfung in die Zusammenfassung und als Annotation schreibt, die die Liste der Prüfungen zeigt. `scripts/check.sh` macht dasselbe für den Schritt, an dem es scheitert, auch auf deinem Rechner, und in der CI zeigen die Dateien des Pull Requests jeden Fund eines Werkzeugs an seiner Zeile, den auch der Kommentar auflistet: die der Textdateien, von Ruff, ShellCheck, mypy, pytest und actionlint, von PHP CS Fixer, Psalm und PHPUnit und von Biome, dem TypeScript-Compiler und den Tests von Node. `blueprint.py annotate` macht die Annotationen aus dem, was ein Werkzeug schreibt, oder aus dem JUnit-Bericht der Tests, und gibt das Protokoll unverändert weiter (Entscheidung 0071).
- **Ein Kommentar, auch für einen Fork:** Die Läufe eines Pull Requests aus einem Fork können nicht in ihn schreiben, deshalb läuft der Coach nach den Prüfungen, im Repository selbst. Er hält einen Kommentar mit einem Abschnitt für jede gescheiterte Prüfung, den Funden ihrer Annotationen und einem Link zu ihrem Log, und einem Vorschlag für den Titel, wenn der Titel kein Conventional Commit ist. Sobald jede Prüfung besteht, wird ein Kommentar, der Fehler gezeigt hat, zu einer kurzen Entwarnung. Ein Pull Request, den Auto-Merge am Ende seiner letzten Pflichtprüfung mergt, bekommt im selben Kommentar das letzte Wort: dass er gemergt ist und ob eine Prüfung gescheitert war.
- **Keine Entwarnung für einen Pull Request, der nicht gemergt werden kann:** Jeder Lauf des Coachs fragt GitHub selbst, ob eine Regel des Branches, in den der Pull Request geht, signierte Commits verlangt und welchen Commits eine verifizierte Signatur fehlt. Solange einem Commit eine fehlt, sagt der Kommentar zuerst, dass GitHub den Merge blockiert, und erklärt die Prüfung *signed commits* mit den Befehlen, die die Commits neu signieren, auch bevor diese Prüfung geendet hat, und er sagt weder, dass jede Prüfung bestanden ist, noch, was der Merge aus dem nächsten Release macht.
- **Keine Entwarnung, bevor die Prüfungen gelaufen sind:** GitHub hält die Workflows eines Pull Requests aus dem Fork eines außenstehenden Mitwirkenden an, bis ein Maintainer sie mit *Approve and run* startet, nach jedem Push aufs Neue. Bis dahin gibt es keine ihrer Prüfungen, deshalb fragt der Coach GitHub auch nach den Workflows, die warten, und der Kommentar nennt sie, damit der Mitwirkende weiß, dass er nichts zu tun hat.
- **Sicher mit jedem Pull Request:** Der Coach liest die Check-Runs und ihre Annotationen über die API und checkt nur die Erklärungen des Standard-Branches aus; er führt keinen Code des Pull Requests aus. Text, den ein Pull Request bestimmt, etwa ein Dateiname, eine Meldung oder ein Titel, erscheint nur als Code, auf eine kurze Länge gekürzt, sodass er niemanden erwähnen, nirgendwohin verlinken und den Kommentar nicht kaputt machen kann.
- **Jede Prüfung erklärt sich:** Die Erklärungen stehen in `.github/checks.toml`, die der Blueprint aktuell hält, und die der eigenen Prüfungen eines Projekts in `.github/checks.project.toml`, die dem Projekt gehört und Vorrang hat. Der Schritt *Explanations of the checks* von `scripts/check.sh` scheitert an einer Pflichtprüfung oder einem Schritt ohne Erklärung, im Blueprint und in jedem Repository, das aus ihm entsteht, und `python3 .github/blueprint.py coach verify` listet sie auf.
- **Was der Pull Request bewirkt:** An einem Pull Request einer Person sagt derselbe Kommentar nach den gescheiterten Prüfungen ([Entscheidung 0030](../decisions/0030-one-report-on-each-pull-request.md), englisch):
  - was der Merge mit dem nächsten Release macht, etwa *makes the next release 0.13.0, a minor release after 0.12.0*, aus dem Titel und einer Zeile `BREAKING CHANGE:` oder `Release-As:` der Beschreibung, oder statt beider aus dem Override des Autors
  - den Eintrag, den er dem Changelog hinzufügt, so wie das Release ihn übernimmt
  - die Abdeckung seiner Tests im Vergleich zu `main`, Datei für Datei
  - wenn er die Website ändert, einen Link zu der Website, die die Prüfung *docs* gebaut hat, eine Woche lang als Artefakt `website` aufbewahrt, mit der Adresse jeder Seite, die er ändert
- **Wann es keinen Kommentar gibt:** Ein Pull Request, dessen Prüfungen bestehen, bekommt ihn nur, wenn er davon etwas zu sagen hat, und einer eines Bots nur für eine gescheiterte Prüfung.
- **Die Dateien des Blueprints:** Derselbe Kommentar nennt die Dateien des Blueprints, die ein Pull Request einer Person ändert, und wohin die Änderung stattdessen gehört, weil das nächste Update, das dieselben Zeilen ändert, damit in Konflikt gerät; [Abhängigkeiten und Updates](updates.md#was-einem-projekt-gehört) sagt mehr.
- **Die Teile der Workflows des Projekts:** Ein Workflow des Projekts, etwa die visuellen Tests einer Karte oder die Größe eines Moduls, fügt demselben Kommentar einen eigenen Teil hinzu statt eines eigenen Kommentars ([Entscheidung 0066](../decisions/0066-the-workflows-of-a-project-add-their-parts-to-the-one-report.md), englisch).
  - Er behält das Artefakt `pr-report-<name>` mit der Datei `report.md` für den Head des Pull Requests.
  - `[report.<name>]` in `.github/checks.project.toml` des Standard-Branches gibt dem Teil seinen Titel, einen Text und in `replaces` die Markierung eines alten Kommentars, den der Coach dann löscht.
  - Der Coach lädt ein Artefakt von höchstens 256 kB, führt nichts davon aus und zeigt sein Markdown nur als Code, höchstens 8.000 Zeichen davon, mit einem Link zum Artefakt.
  - Ein Teil, dessen erste Zeile `<!-- quiet -->` ist, etwa eine Größe, die gleich bleibt, bringt keinen Kommentar, solange die Prüfungen bestehen.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-report-of-a-pull-request.de.dark.svg">
  <img src="../images/diagrams/the-report-of-a-pull-request.de.svg" alt="Der Bericht eines Pull Requests: Ein Push in einen Pull Request einer Person startet die Prüfungen, die die Abdeckung der Tests und die gebaute Website als Artefakte behalten, und die Workflows des Projekts, die ihre Teile als Artefakte pr-report-name behalten. Nach den Prüfungen liest der PR-Coach die Check-Runs, Titel und Beschreibung, die Dateien, die Abdeckungsberichte des Pull Requests und von main, das Artefakt website und die Teile über die API, dazu die release-please-Dateien, mkdocs.yml und die Teile, die .github/checks.project.toml von main nennt, und führt keinen Code des Pull Requests aus. Er hält einen Kommentar aktuell: die gescheiterten Prüfungen, die nächste Version mit dem Eintrag im Changelog, die Abdeckung Datei für Datei, die Website mit den Seiten, die sich ändern, und die Teile der Workflows als Code. Ein Pull Request, dessen Prüfungen bestehen, bekommt ihn nur, wenn er davon etwas zu sagen hat.">
</picture>

Der Kommentar des PR-Coachs an einem Pull Request von issue-assistant, während zwei Prüfungen noch liefen: was der Merge mit dem nächsten Release macht, die Abdeckung der Tests gegenüber `main` mit der Datei, die er hinzufügt, und die Seiten der Website, die er ändert:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/github-pr-coach.dark.png">
  <img src="../images/github-pr-coach.png" alt="Der Kommentar des PR-Coachs an einem Pull Request von issue-assistant: bisher ist keine Prüfung fehlgeschlagen; der Pull Request veröffentlicht nichts von sich aus, als Änderung der Art ci; die Abdeckung von 4.702 Zeilen mit 100,00 % gegenüber 4.483 Zeilen von main mit 100,00 %, mit images/pages.py neu mit 100,00 %; und die Seite docs/security.md der Website, die er ändert">
</picture>
