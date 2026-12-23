# Anleitung

Wie man ein Repository anlegt, die Arten von Projekten, was jedes Repository bekommt und was eine Person einmal einrichtet.

## Ein Repository anlegen

--8<-- "README.de.md:quick-start"

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-a-new-repository-starts.de.dark.svg">
  <img src="images/diagrams/how-a-new-repository-starts.de.svg" alt="Wie ein neues Repository beginnt: copier copy schreibt die Dateien des Projekts und führt keinen Code des Blueprints aus. python3 .github/blueprint.py create, das jede Kopie mitbringt, macht den ersten Commit auf dem Branch main mit Sign-off, legt das Repository mit gh repo create an und pusht dorthin, wendet die Einstellungen als Code an und zeigt die Checkliste. Du erledigst die Schritte, die nur eine Person erledigen kann, etwa die Release-App und die Secrets, und dann laufen die Prüfungen und die Bots.">
</picture>

### Was create zuerst prüft

`create` beginnt mit einer Vorabprüfung (*preflight*), die nur fragt und nichts ändert:

- **Deine Werkzeuge:** Python ab 3.12, die GitHub CLI ab 2.48 und Git mit dem Namen und der E-Mail-Adresse des ersten Commits.
- **Deine Anmeldung:** die GitHub CLI mit den Scopes `repo` und `workflow`, und `read:org` für eine Organisation.
- **Das Repository:** ein Eigentümer, bei dem dein Konto es anlegen darf, und ein Name, den GitHub noch nicht hat.
- **Deine Signatur:** ob Git jeden Commit signiert, was `main` nach dem ersten verlangt.
- **Der Name eines Pakets** für PyPI oder npm: ob ihn dort schon jemand hat.

Ein Befund mit ✘ hält `create` an, bevor etwas entsteht, und nennt den Befehl, der ihn behebt, etwa `gh auth refresh --hostname github.com --scopes workflow`. Einer mit · warnt nur, etwa der vergebene Name eines Pakets oder ein Git, das keinen Commit signiert: [Richte einmal einen Schlüssel ein](troubleshooting.md#ein-commit-hat-keine-verifizierte-signatur). [Die Fehlerbehebung](troubleshooting.md#create-hält-bei-seiner-vorabprüfung-an) erklärt jeden Befund.

- **Die Vorabprüfung allein:** `python3 .github/blueprint.py doctor`. `create --dry-run` zeigt die Vorabprüfung und die Befehle und führt keinen aus.
- **Ein Lauf, der mittendrin aufgehört hat,** beim Push oder bei den Einstellungen: Starte `create` noch einmal. In einem Ordner, dessen `origin` zum Repository auf GitHub pusht, macht es beim ersten Schritt weiter, der noch fehlt. Einen Ordner, der zu einem anderen Repository pusht, lehnt es ab.
- **Der Branch:** Jeder Workflow läuft auf `main`, deshalb nennt `settings check` ein Repository, dessen Standard-Branch anders heißt.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-create-checks-first-and-goes-on-where-it-stopped.de.dark.svg">
  <img src="images/diagrams/how-create-checks-first-and-goes-on-where-it-stopped.de.svg" alt="Wie create zuerst prüft und dort weitermacht, wo es aufgehört hat: python3 .github/blueprint.py create beginnt mit seiner Vorabprüfung, die nur fragt: Python, Git und die Identität des ersten Commits, die GitHub CLI und ihre Anmeldung mit den Scopes repo und workflow, den Eigentümer und den Namen. Ein Befund mit ✘ hält es an, bevor etwas entsteht, und nennt den Befehl, der ihn behebt; python3 .github/blueprint.py doctor zeigt dasselbe allein. Eine neue Kopie bekommt dann git init, ihren ersten Commit und gh repo create mit dem Push. Ein Ordner, dessen origin schon zum Repository auf GitHub pusht, von einem Lauf, der mittendrin aufgehört hat, bekommt nur den Push, wenn GitHub noch keinen Branch main hat. Beide enden mit settings apply und der Checkliste.">
</picture>

### Was create nach seinem Push nachsieht

GitHub startet einen Workflow erst, wenn es ihn registriert hat, und der erste Push eines neuen Repositorys registriert womöglich keinen ([#652](https://github.com/Dennis-Otto/repo-blueprint/issues/652)). Ein Lauf registriert seinen Workflow, also lernt GitHub die, die ein Push oder ein Pull Request startet, von selbst kennen. Einer, den nur ein Zeitplan, ein Release oder eine Person startet, kann unbekannt bleiben, etwa der Blueprint-Bot: `gh workflow run` antwortet für ihn mit 404, nicht einmal sein Zeitplan startet ihn, und der Rollout kann ihm kein Release bringen.

Deshalb fragt `create` nach seinem Push GitHub bis zu einer Minute lang, ob es jeden Workflow aus `.github/workflows/` kennt. Für die, die es nicht kennt, führt es diesen Befehl aus, der ein älteres Repository genauso repariert:

```sh
python3 .github/blueprint.py workflows register
```

1. Der Befehl öffnet einen Pull Request vom Branch `bot/register-workflows` mit einem Commit, den GitHub signiert. Er hängt ans Ende jedes unbekannten Workflows einen Kommentar von drei Zeilen an.
2. Merge ihn: Der Merge ist ein Push, der diese Workflows ändert, und registriert sie.
3. Führ den Befehl noch einmal aus, und er öffnet den Pull Request, der die Kommentare wieder herausnimmt, sodass die Dateien wieder die des Blueprints sind. Solange einer der beiden offen ist, nennt er diesen.

Die Checkliste nennt jeden Workflow, den GitHub nicht kennt, und jeden Kommentar, der noch übrig ist. Die Prüfung der Dateien des Blueprints gibt keinem der beiden Pull Requests einen Hinweis, denn der Branch gehört einem Bot.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-github-comes-to-know-every-workflow.de.dark.svg">
  <img src="images/diagrams/how-github-comes-to-know-every-workflow.de.svg" alt="Wie GitHub jeden Workflow eines neuen Repositorys kennenlernt: GitHub startet einen Workflow erst, wenn es ihn registriert hat, und der erste Push eines neuen Repositorys registriert womöglich keinen; ein Lauf registriert seinen Workflow, also bleiben die unbekannt, die nur ein Zeitplan, ein Release oder eine Person startet. Nach seinem Push fragt python3 .github/blueprint.py create GitHub bis zu einer Minute lang, ob es jeden Workflow aus .github/workflows/ kennt. Für jeden, den es nicht kennt, führt create python3 .github/blueprint.py workflows register aus, das einen Pull Request mit einem Commit öffnet, den GitHub signiert, mit einem Kommentar am Ende jedes solchen Workflows. Sein Merge ist ein Push, der sie ändert, und registriert sie. Erneut ausgeführt, öffnet der Befehl den Pull Request, der die Kommentare wieder herausnimmt, und die Dateien sind wieder die des Blueprints. Dann startet jeder Workflow bei seinem Push, seinem Zeitplan, seinem Release oder von Hand.">
</picture>

## Arten von Projekten

--8<-- "README.de.md:kinds"

## Was ein neues Repository bekommt

Jede dieser Seiten beschreibt eine Gruppe dessen, was jedes Repository bekommt: was läuft, die Dateien, die es ausführen, und die Einzelheiten.

- [Prüfungen und der PR-Coach](features/checks.md): Was in jedem Pull Request und auf `main` läuft, wie lange es dauert und wie sich eine Prüfung erklärt, die scheitert.
- [Fix-Bot und Selbstheilung](features/self-healing.md): Was ein Repository selbst repariert: die Befunde, die ein Befehl beheben kann, Tests, die einmal scheitern, Prüfungen, die abbrechen, Releases und Bots, die fehlschlagen.
- [Mutationstests, Fuzzing und Property-Tests](features/tests.md): Die Tests über die Prüfungen eines Pull Requests hinaus: ob die Tests eine Änderung des Codes bemerken, und Eingaben, die niemand aufgeschrieben hat.
- [Releases und Sicherheit](features/releases.md): Wie aus einer Änderung ein signiertes Release wird, und die Sicherheitsprüfungen jedes Repositorys.
- [Abhängigkeiten und Updates](features/updates.md): Wie die Abhängigkeiten und die Dateien des Blueprints aktuell bleiben, und welche Dateien dem Projekt gehören.
- [Bots, ihre Kosten und das Dashboard](features/bots.md): Die Bots der Issues und Pull Requests, was sie startet und was sie kosten, und das Dashboard aller Repositorys.
- [Website, Diagramme und Screenshots](features/website.md): Die Website der Dokumentation, und die Diagramme und Screenshots, die sich selbst aktuell halten.
- [Einstellungen als Code](features/settings.md): Die Einstellungen eines Repositorys als Datei, die ein Pull Request ändert.
- [Community und Entwicklung](features/development.md): Die Dateien der Community, der Dev-Container und die Regeln für Coding-Agents.

## Ein Repository einrichten

Was eine Person einmal erledigt: die Release-App des Kontos und seine Vorgaben, die Secrets und die Auslieferung jedes Repositorys und den Weg, auf dem ein bestehendes Repository den Blueprint übernimmt.

### Dein eigenes Konto

Der Blueprint funktioniert für jedes Konto und jede Organisation auf GitHub, und ein Repository daraus nennt nichts vom Eigentümer des Blueprints außer den Links auf den Blueprint. Jeder Eigentümer bringt zwei eigene Dinge mit:

- **Eine Release-App,** einmal für alle seine Repositorys. Die Bots handeln als GitHub App des Eigentümers: Ihr Token startet die Prüfungen der Release- und Update-Pull-Requests, darf Workflows ändern und legt die Release-Tags an, was das Token eines Jobs nicht kann. Nur der Eigentümer einer App hat ihren privaten Schlüssel, deshalb kann der Blueprint seine eigene nicht verleihen. Kopiere den Blueprint und lass die Frage nach der Release-App leer, dann registriert sie nach `create` ein Befehl auf deinem Konto oder deiner Organisation, mit Name und Berechtigungen vorausgefüllt und ohne Webhook:

  ```sh
  python3 .github/blueprint.py app register
  ```

  Du bestätigst eine Seite auf GitHub. Der Befehl setzt den privaten Schlüssel, den keine Datei hält, und öffnet den Pull Request, der die App in `.github/repository.toml` nennt, wo nur sie Release-Tags anlegen darf; du installierst die App und mergst den Pull Request, wie [die Schritt-für-Schritt-Anleitung](own-account.md#3-die-release-app-registrieren) zeigt. `app connect --key-file DATEI` tut dasselbe für eine vorhandene App, etwa für ein weiteres Repository. Bis dahin prüft jeder Bot, der als die App handelt, zuerst, ob es sie gibt, und sagt in seiner Zusammenfassung, was fehlt, die Variable oder der private Schlüssel, statt an einem Token zu scheitern: Ein Bot, dessen Arbeit die der App ist, wie der Blueprint-Bot, der Settings-Bot oder Renovate, schlägt fehl, und einer, der einem Pull Request nur weiterhilft, wie der Fix-Bot oder der Branch-Bot, warnt und macht ohne sie weiter.
- **Deine Vorgaben,** damit jedes neue Repository nur fragt, was neu ist. Die [Einstellungsdatei](https://copier.readthedocs.io/en/stable/settings/) von Copier nimmt die Antworten auf, die gleich bleiben, unter Windows in `%LOCALAPPDATA%\copier\settings.yml` und unter macOS in `~/Library/Application Support/copier/settings.yml`:

  ```yaml
  # ~/.config/copier/settings.yml, oder die Datei, die COPIER_SETTINGS_PATH nennt
  defaults:
    owner: octo-org
    author: Octo Org
    release_app: octo-org-release-automation
    release_app_client_id: Iv23liExample
    release_app_id: "123456"
  ```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-an-owner-gets-a-release-app.de.dark.svg">
  <img src="images/diagrams/how-an-owner-gets-a-release-app.de.svg" alt="Wie ein Eigentümer zu seiner Release-App kommt: Du kopierst den Blueprint und lässt die Frage nach der Release-App leer. python3 .github/blueprint.py app register registriert die App auf deinem Konto oder deiner Organisation: Du bestätigst eine Seite, der Befehl setzt den privaten Schlüssel und öffnet den Pull Request, der die App nennt. Du installierst die App und mergst den Pull Request. Dann setzt settings apply die Variablen und das Ruleset der Release-Tags, und die Bots laufen als deine App; bis dahin sagt jeder Bot, der als sie handelt, in seiner Zusammenfassung, was fehlt.">
</picture>

Zwei weitere Antworten entscheiden, was für dich läuft, und die Seite [Dein eigenes Konto](https://dennis-otto.github.io/repo-blueprint/de/own-account.html) führt durch jeden Schritt:

- **Renovate,** nach der Antwort `renovate_runner`. Der Eigentümer des Blueprints behält `hub`, den Renovate-Workflow des Blueprints, der es für jedes seiner Repositorys ausführt. Jeder andere Eigentümer bekommt `self`: `.github/workflows/renovate.yml`, denselben Workflow mit demselben Renovate, gepinnt auf seinen Digest, der es alle zwei Stunden als Release-App ausführt, mit einem Token nur für dieses Repository, und den Bot-Benutzer der App als Autor seiner Commits nennt. In einem Pull Request, der die Regeln oder eine Lock-Datei ändert, zeigt seine Prüfung *renovate rules*, ob Renovate die Regeln annimmt und jede Datei liest, und erklärt ein Scheitern über den PR-Coach, wie jede andere Prüfung. Mit `mend` installiert der Eigentümer stattdessen die [Mend-Renovate-App](https://github.com/apps/renovate), die bei jedem Push kommt und keinen Workflow braucht. Jeder Weg liest dieselben Regeln, und `checklist` hakt Renovate ab, sobald es einen Pull Request geöffnet hat.
- **Die KI des Issue-Assistenten,** nach der Antwort `issue_assistant_ai`: Ohne sie ist die Variable `ISSUE_ASSISTANT_AI` `off`, das Environment `issue-assistant` fragt nach keinem Secret, `SUPPORT.md` sagt, dass keine KI die Issues liest, und die README eines neuen Repositorys zeigt kein Badge des Issue-Assistenten; Labels, Erinnerungen, Schließen und die Befehle des Maintainers laufen weiter, und die Checkliste besteht ohne ein Token von Claude.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/who-runs-renovate.de.dark.svg">
  <img src="images/diagrams/who-runs-renovate.de.svg" alt="Wer Renovate ausführt: Die Antwort renovate_runner entscheidet, wer Renovate für ein Repository ausführt. Der Eigentümer des Blueprints behält den Hub, den Renovate-Workflow des Blueprints, der es für jedes seiner Repositorys ausführt, auf dem die Release-App installiert ist. Jeder andere Eigentümer bekommt einen Renovate-Workflow im Repository selbst, der es alle zwei Stunden als Release-App ausführt, nur für dieses Repository, mit demselben Renovate und denselben Regeln; oder er installiert die Mend-Renovate-App, die keinen Workflow braucht und bei jedem Push kommt. Jeder Weg liest die Regeln aus .github/renovate.json5 und öffnet die Updates als Pull Requests, deren Prüfungen entscheiden, ob sie gemergt werden.">
</picture>

### Einmal pro Repository

- **Die Release-App** des Eigentümers öffnet die Release- und Update-Pull-Requests, damit ihre Prüfungen laufen. Registriere sie einmal für das Konto, wie [Dein eigenes Konto](#dein-eigenes-konto) zeigt, installiere sie auf dem Repository und hinterlege ihren privaten Schlüssel als Secret `RELEASE_AUTOMATION_PRIVATE_KEY` im Environment `release`.
- **Ihre Berechtigungen,** die `app register` ausfüllt: *Actions*, *Administration*, *Commit statuses*, *Contents*, *Dependabot alerts*, *Issues*, *Pages*, *Pull requests*, *Variables* und *Workflows* (Lesen und Schreiben) sowie *Checks* und *Environments* (Lesen). Damit wendet der Settings-Bot die Einstellungen als Code an, Renovate aktualisiert die Abhängigkeiten, und der Rollout startet nach einem Release den Blueprint-Bot. Der Release-Workflow schließt die Dependabot-Alerts der Advisories, die eine `osv-scanner.toml` akzeptiert.
- **Engere Tokens:** Kein Bot bekommt alle diese Berechtigungen auf einmal ([Entscheidung 0075](decisions/0075-the-settings-bot-asks-for-only-what-it-needs-and-environments-bind-administrators.md), englisch).
  - Renovate bekommt ein Token ohne *Administration*.
  - Der Settings-Bot bekommt eines mit nur *Administration*, *Issues*, *Pages* und *Variables* (Lesen und Schreiben) sowie *Actions*, *Contents* und *Environments* (Lesen), das weder einen Commit pushen noch einen Workflow ändern kann. Einer App, der eine davon fehlt, verweigert GitHub dieses Token, und die Zusammenfassung des Laufs nennt die Berechtigungen, die sie braucht.
- **Die Settings-App** ist optional: eine zweite App, die die Verwaltung übernimmt, damit die Release-App sie abgeben kann. [Dein eigenes Konto](own-account.md#8-die-settings-app-optional) richtet sie ein.
- **Release-Tags:** Der Release-Workflow legt jeden Release-Tag mit der App an, und das Ruleset *Release tag creation* lässt niemand anderen einen anlegen. Die Variablen `RELEASE_APP`, `RELEASE_AUTOMATION_CLIENT_ID` und `RELEASE_AUTOMATION_APP_ID` in `.github/repository.toml` nennen die App, aus den Antworten `release_app`, `release_app_client_id` und `release_app_id`. Ein Projekt mit einer anderen App, als seine Antworten nennen, setzt sie in `.github/repository.project.toml`.
- **Der Issue-Assistent** braucht `CLAUDE_CODE_OAUTH_TOKEN` im Environment `issue-assistant`, außer die Antwort `issue_assistant_ai` hat seine KI ausgeschaltet.
- **Auslieferung:** was die Art des Projekts einmal braucht, auf ihrer eigenen Seite und in der Checkliste:
  - ein [Python-Paket](kinds/python-package.md#einmal-von-hand): Trusted Publishing auf PyPI
  - ein [Node-Paket](kinds/node-package.md#einmal-von-hand): Trusted Publishing auf npm
  - eine [Nextcloud-App](kinds/nextcloud-app.md#einmal-von-hand): ihr Zertifikat und ihre Registrierung im App Store
  - eine [Home-Assistant-Integration](kinds/home-assistant.md#einmal-von-hand): ihre Einreichung bei HACS
  - ein [Container](kinds/container.md#einmal-von-hand): das Paket seines Images öffentlich machen, nach dem ersten Release
  - ein [Cloudflare Worker](kinds/cloudflare-worker.md#einmal-von-hand): den Worker mit einem ersten Deploy anlegen und sein Repository mit Workers Builds verbinden
  - eine [Chrome-Erweiterung](kinds/chrome-extension.md#einmal-von-hand): die erste Version von Hand hochladen und die Anmeldung bei Google ohne gespeichertes Secret einrichten
  - eine [Electron-App](kinds/electron-app.md#einmal-von-hand): einen Installer des ersten Releases auf jedem System ausprobieren
- **Die Social Preview** und der Eintrag bei **OpenSSF Best Practices** haben unten eigene Abschnitte.

`python3 .github/blueprint.py checklist` zeigt, welche dieser Schritte erledigt sind, und gibt die `gh secret set`-Befehle aus. Den Wert tippst du in die Abfrage der GitHub CLI, und er erscheint nirgends sonst.

### Die Social Preview

Die Social Preview ist das Bild, das GitHub und Chats für einen Link auf das Repository zeigen. Ein neues Repository beginnt mit einer Zeichnung seiner Art von Projekt in `.github/social-preview.html`, aus seinen Antworten gemacht, etwa dem `uses:` einer Action, dem `pip install` eines Pakets oder den Entitäten einer Integration ([Entscheidung 0127](decisions/0127-a-new-social-preview-draws-its-kind-of-project.md), englisch).

1. Ersetze dieses Panel, das `data-default-panel` markiert, durch das Projekt selbst: einen Screenshot dessen, was es zeigt, oder eine getreue Zeichnung dessen, was es hervorbringt.
2. Rendere das Bild mit `bash scripts/social-preview.sh`.
3. Lade `.github/social-preview.png` unter *Settings → General → Social preview* hoch: Keine API von GitHub nimmt es an.

Die Checkliste nennt die Schritte, bis sie erledigt sind. Ein Bild, das sich später ändert, braucht einen weiteren Upload: Der Schritt *Social preview uploaded and current* der Checkliste vergleicht den Upload Byte für Byte mit dem committeten Bild, und der nächtliche Blick des Bot-Health-Bots hält das Issue *Upload the new social preview* offen, bis GitHub es zeigt. Ein privates Repository wartet damit, bis es öffentlich ist, da GitHub die Social Preview nur für ein öffentliches zeigt ([Entscheidung 0132](decisions/0132-the-bot-health-bot-asks-for-the-upload-of-a-new-social-preview.md), englisch).

### OpenSSF Best Practices

[bestpractices.dev](https://www.bestpractices.dev/) gibt einem Projekt ein Badge für die Praktiken der OpenSSF und ein weiteres für ihre OSPS Baseline. Etwa 100 der Antworten stehen schon in `.bestpractices.json`, jede mit der Datei, die sie belegt, denn der Blueprint garantiert sie für die Art des Projekts.

1. **Lege das Projekt** [auf der Seite an](https://www.bestpractices.dev/en/projects/new), mit der URL des Repositorys.
2. **Übernimm die Antworten des Blueprints:** *Save (and continue) 🤖* trägt sie auf jeder Stufe ein, aber nur für die Fragen, die noch offen sind.
3. **Beantworte den Rest,** was nur deine Software und deine Leute sagen können, in `.github/bestpractices.project.toml`, einer Datei deines Projekts, die kein Update anfasst: eine Tabelle je Kriterium, mit seinem Status und seiner Begründung oder mit nur der Begründung eines Kriteriums, das `.bestpractices.json` beantwortet. Ein Schritt von `scripts/check.sh` prüft die Datei.
4. **Setze beide Badges** in die README, wie es die Checkliste zeigt.

Von da an änderst du eine Antwort in den Dateien, nicht auf der Seite. Der wöchentliche Lauf von *Links* vergleicht den öffentlichen Eintrag mit ihnen, und wo sie abweichen, hält er das Issue *The entry on bestpractices.dev differs from the answers of the repository* offen. Das Issue gibt für jede Stufe einen Link, der genau das einträgt, was abweicht: Öffne ihn angemeldet, prüfe die hervorgehobenen Felder und speichere. [Die Seite der Bots](features/bots.md#der-eintrag-auf-bestpracticesdev) hat die Einzelheiten.

Diese Antworten kann der Blueprint nicht für dich geben ([Entscheidung 0129](decisions/0129-the-blueprint-answers-what-it-guarantees-of-the-baseline-and-of-gold.md), englisch):

- **Deine Leute:** die Zwei-Faktor-Authentifizierung aller mit Zugriff (OSPS-AC-01.01, *secure_2FA*), eine zweite Person, die jede Änderung von `main` freigibt (OSPS-QA-07.01, *two_person_review*), Mitwirkende verschiedener Organisationen (*contributors_unassociated*) und ein Sicherheitsreview (*security_review*). Gib für ein Projekt mit nur einem Maintainer nie einen zweiten Reviewer an; ein Team verlangt ihn mit `required_approvals` von `[branch]`, wie [die Einstellungen](features/settings.md) zeigen.
- **Deine anderen Repositorys:** N/A für OSPS-QA-04.01 und OSPS-QA-04.02, wenn jedes Release allein aus diesem Repository gebaut wird. Sonst liste die Repositorys auf, deren Code in ein Release eingeht, etwa in der README, jedes mit so strengen Prüfungen wie diese.
- **Deine Dateien:** ein Copyright- und ein Lizenzvermerk in jeder Quelldatei (*copyright_per_file*, *license_per_file*), die `REUSE.toml` stattdessen für alle Dateien auf einmal angibt; die Abdeckung der Tests (*test_statement_coverage80*, *test_statement_coverage90*, *test_branch_coverage80*), die dein Projekt für den Code festlegt, den es misst; und ein reproduzierbarer Build (*build_reproducible*), N/A, wenn nichts gebaut wird.

### Ein bestehendes Repository

Ein bestehendes Repository übernimmt den Blueprint auf einem Branch, in einem Pull Request:

1. **Kopiere den Blueprint darüber,** in seinem Ordner, mit den Antworten, die zum Repository passen, etwa Beschreibung, Topics und Homepage wie auf GitHub, damit `settings apply` dort nichts ändert. `sample_code=false` lässt den Beispielcode und die Beispieltests eines neuen Repositorys weg:

   ```sh
   uvx --from copier==9.19.1 copier copy --overwrite --vcs-ref vX.Y.Z --data sample_code=false gh:Dennis-Otto/repo-blueprint .
   ```

   Copier nimmt einen Namen aus Kleinbuchstaben, Ziffern und Bindestrichen: Benenne ein Repository mit anderem Namen vorher um, GitHub leitet seine alte Adresse auf die neue. Die Dateien des Projekts (README, Changelog, Code, Tests, Manifeste, Labels, Issue-Formulare, Icons) bleiben, wie sie sind.
2. **Sieh dir den Diff** jeder Datei des Blueprints an und hol zurück, was nur dem Projekt gehört: Abschnitte von SECURITY.md oder CONTRIBUTING.md, Regeln von Renovate (in `.github/renovate.json5`), die Hosts und Dateien des Issue-Assistenten (in `.github/issue-assistant/config.project.toml`), Ignore-Regeln. `copier update` behält diese Änderungen von da an.
3. **Führ `python3 .github/blueprint.py adopt` aus,** das schreibt, was den Dateien des Projekts für die Bots noch fehlt, und nur das. `--dry-run` zeigt es vorher, und ein zweiter Lauf findet nichts mehr.
   - **Die Version** des letzten Releases auf GitHub, in `.release-please-manifest.json`, und in `version.txt`, wo die Art des Projekts ihre Version dort führt. Bei einem Repository, das den Tag einer Version, aber kein letztes Release hat, etwa nur einen Entwurf, hält der Befehl an: Nenne die Version mit `--version X.Y.Z`. Ein anderer Tag als `v1.2.3`, wie release-please ihn schreibt, bekommt eine Warnung.
   - **Die Überschrift** `## Unreleased` über dem ersten Release in `CHANGELOG.md`.
   - **Die Labels der Bots,** die `.github/labels.toml` fehlen: die der Gruppe `release` in der [`labels.toml` der Vorlage](https://github.com/Dennis-Otto/repo-blueprint/blob/main/template/.github/labels.toml.jinja), `maintenance` und `no-bot-fixes`, das den Fix-Bot von einem Pull Request fernhält.
   - **Eine Liste** der Workflows, die der Blueprint nicht mitbringt, für den nächsten Schritt. Bevor er schreibt, prüft der Befehl, dass `origin` zum Repository der Antworten pusht, wie die Vorabprüfung von `create`.
4. **Zieh die Prüfungen nur dieses Projekts um,** etwa seine End-to-End-Tests, in `.github/repository.project.toml` und `scripts/check-project.sh`, mit den Mustern der Actions, die seine eigenen Workflows ausführen und die `blueprint.py settings check` nennt. Behalte oder entferne jeden Workflow, den `adopt` gelistet hat, und entferne die Skripte und Tests, die der Blueprint ersetzt. Ein Repository ohne `docs/` hat keine Website, bis es `docs/index.md` schreibt; `mkdocs.yml` zeigt, wie deutsche Seiten dazukommen.
5. **Committe und öffne den Pull Request,** mit `git commit -s -S`: `main` nimmt nur noch signierte Commits, sobald die Einstellungen angewendet sind. Sobald seine neuen Prüfungen bestehen, stellt `blueprint.py settings apply` die Pflichtprüfungen, Variablen und Labels um, und der Pull Request kann gemergt werden. Ein klassischer Branch-Schutz von `main` aus der Zeit davor, den `settings apply` nennt, wartet weiter auf die alten Prüfungen oder eine Freigabe: Entferne ihn, denn jetzt schützen die Rulesets `main`.

Die Konfiguration der Prüfungen gehört dem Blueprint und sucht den Code dort, wo ihn ein neues Projekt derselben Art hat. Jede Datei, die sie nennt, kommt mit dem Blueprint, auch ohne den Beispielcode:

- **Nextcloud-App:** der Code in `lib/`, die PHPUnit-Tests in `tests/Unit/`. Der Blueprint bringt `psalm.xml` und `phpunit.xml` mit, dazu `tests/bootstrap.php` und `tests/stubs/`, die sie laden.
- **Node-Paket:** der Code in `src/`, gebaut nach `dist/`, die Tests in `test/`; das `npm test` eines neuen Projekts führt `test/**/*.test.ts` aus. Der Blueprint bringt `tsconfig.json` und `tsconfig.build.json` mit, die `typescript` und `@types/node` in der `package.json` des Projekts brauchen, und `biome.jsonc`, dessen Schritt *Lint and format* läuft, sobald dort auch `@biomejs/biome` steht.
- **Chrome-Erweiterung:** wie ein Node-Paket, mit dem Code gebaut nach `extension/lib/` und mit `extension/`, das `manifest.json` und `_locales/` enthält. `tsconfig.json` kennt das DOM und `@types/chrome`. Der Schritt *Extension* braucht `extension/manifest.json`, `store/permissions.json` und eine `store/listing.<Sprache>.md` für jede Sprache.
- **Electron-App:** wie ein Node-Paket, mit dem Hauptprozess in `src/main/`, dem Preload-Skript in `src/preload/` und der Seite in `src/renderer/`. Die Tests lassen die Einstiege `src/**/index.ts` und `src/**/*.cts` aus, die der Schritt *App* startet. Dieser Schritt und die Prüfung *installers* brauchen `electron`, `electron-builder` und `playwright-core` in `package.json`, eine `electron-builder.yml` und das `main` von `package.json`.
- **Cloudflare Worker:** der Code in `src/`, mit dem Hauptmodul, das `wrangler.jsonc` (oder `wrangler.json`, `wrangler.toml`) nennt, die Tests in `test/**/*.test.ts`, ausgeführt in workerd. Der Blueprint bringt `vitest.config.ts`, `tsconfig.json` und `scripts/deploy-worker.sh` mit, den Deploy-Befehl von Workers Builds. Sie brauchen `wrangler`, `vitest`, `@vitest/coverage-istanbul` und `@cloudflare/vitest-plugin` in `package.json` und das Skript `typecheck` als `wrangler types && tsc`.

Die anderen Arten legen diese Orte in eigenen Dateien fest, etwa in `pyproject.toml`. Was in `tests/` liegt, gehört dem Projekt: Die Kopie und jedes Update ergänzen dort nur die Dateien, die fehlen, und eine App mit eigenem Bootstrap behält ihn.
