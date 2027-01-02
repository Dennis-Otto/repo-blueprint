---
description: "Antworten auf die häufigen Fragen zu Repo Blueprint: dein eigenes Konto oder deine Organisation, die KI des Issue-Assistenten, Updates, die sich selbst mergen, private Repositorys und die Kosten von Actions, die Dateien, die ein Projekt ändern darf, und wie man den Blueprint verlässt."
---

# Fragen und Antworten

Die Fragen, die am häufigsten aufkommen, wenn ein Repository den Blueprint übernimmt. Was zu tun ist, wenn etwas nicht funktioniert, steht auf der Seite [Fehlerbehebung](troubleshooting.md), jede Frage von Copier und jede Variable und jedes Secret in der [Referenz](reference/questions.md) (englisch).

## Ist der Blueprint etwas für mein eines kleines Projekt?

Ja, wenn sich seine Tests, seine Releases und seine Updates um sich selbst kümmern sollen: Ein Repository des Blueprints ist für einen Maintainer mit wenig Zeit gemacht. Du beantwortest ein paar Fragen, startest einen Befehl, bestätigst eine Seite für die App, als die deine Bots handeln, und von da an siehst du Pull Requests durch und mergst sie, wie [die Schritt-für-Schritt-Anleitung](own-account.md) zeigt. Keines der Werkzeuge musst du vorher kennen.

- **Was du siehst:** mehr als 30 Workflows im Tab *Actions* und Pull Requests von Bots, von denen sich die meisten selbst mergen, sobald ihre Prüfungen bestehen.
- **Was es kostet:** nichts für ein öffentliches Repository. Ein [privates](#kann-ein-repository-privat-sein-und-was-kostet-es) braucht die Minuten deines Plans, und bei GitHub Free fehlt ihm ein guter Teil.
- **Was es von dir verlangt:** Änderungen als Pull Requests, auch deine eigenen, und Commits mit [Signatur](troubleshooting.md#ein-commit-hat-keine-verifizierte-signatur). Dein Code bleibt deiner, jede Datei lässt sich ändern, und [du kannst gehen](#wie-verlasse-ich-den-blueprint), indem du eine Datei löschst.

Nein, wenn du nur eine Kopie einiger Dateien willst und danach nichts mehr, oder keine eigene App: [Der Vergleich](compare.md#wo-ein-anderes-werkzeug-besser-passt) sagt, welches Werkzeug besser passt.

## Was bedeuten die Wörter?

- **Copier** macht aus einer Vorlage ein neues Repository und stellt dir ihre Fragen. Später führt es die Änderungen der Vorlage mit deinen Dateien zusammen.
- **Die Release-App** ist eine GitHub App, die nur dir gehört. Deine Bots handeln als sie, weil das Token eines Workflows nicht darf, was sie brauchen ([warum](#warum-brauchen-die-bots-eine-release-app)).
- **Renovate** sucht nach neuen Versionen deiner Abhängigkeiten und öffnet für jede einen Pull Request.
- **Ein Ruleset** ist eine Regel von GitHub für einen Branch oder einen Tag, etwa *nur Pull Requests, deren Prüfungen bestehen, erreichen `main`*.
- **Ein Environment** ist der Ort, an dem GitHub ein Secret für die wenigen Jobs aufbewahrt, die es nutzen dürfen.
- **Eine SBOM** listet alles auf, was ein Release enthält, mit den Versionen, damit ein Scanner erkennt, ob eine bekannte Schwachstelle darin steckt. Ein **OpenVEX**-Dokument sagt, welche dieser Funde das Release nicht betreffen, und warum.
- **Die Provenance** ist eine signierte Aussage darüber, welcher Workflow eine Datei gebaut hat und aus welchem Commit. **SLSA Build Level 3** verlangt, dass dieser Build für sich läuft, wo nichts anderes an seine Signatur kommt.
- **Ein Fragment** ist eine kleine Datei in `changelog.d/` mit dem Eintrag eines Pull Requests für das Changelog.

## Funktioniert der Blueprint für mein eigenes Konto oder meine Organisation?

Ja, für jedes Konto und jede Organisation auf GitHub. Ein Repository aus ihm nennt nichts vom Eigentümer des Blueprints außer den Links zum Blueprint, und jeder Bot handelt als eine App von dir. Du bringst zweierlei mit: eine **Release-App**, einmal für all deine Repositorys, die du mit Hilfe der Checkliste registrierst, und **deine Vorgaben** in der Einstellungsdatei von Copier, damit jedes neue Repository nur fragt, was neu ist. Renovate läuft in einem Workflow jedes Repositorys oder als die Mend-Renovate-App, nach der Antwort [`renovate_runner`](reference/questions.md#renovate_runner). Die Seite [Dein eigenes Konto](own-account.md) führt durch jeden Schritt, von der Kopie bis zu einer Checkliste ohne Kreuz.

## Warum brauchen die Bots eine Release-App?

Was ein Workflow mit dem Token tut, das GitHub ihm gibt, `GITHUB_TOKEN`, startet keinen anderen Workflow: Ein Release- oder Update-Pull-Request, den es öffnet, führte keine Prüfungen aus, und ein Merge damit startete kein Release. Die Bots handeln stattdessen als eine GitHub-App von dir, deren Token die Prüfungen startet, Workflows ändern darf und die Release-Tags anlegt, die nur diese App anlegen darf. Nur der Eigentümer einer App hat ihren privaten Schlüssel, deshalb kann der Blueprint seine eigene nicht verleihen. Bis die App da ist, sagen die Bots in ihrer Zusammenfassung, was fehlt, statt an einem Token zu scheitern.

## Wie schalte ich die KI des Issue-Assistenten ab?

Ändere die Antwort [`issue_assistant_ai`](reference/questions.md#issue_assistant_ai) und merge [den Pull Request](#wie-ändere-ich-später-eine-antwort), den der Befehl öffnet:

```sh
python3 .github/blueprint.py answer issue_assistant_ai=false
```

Der Settings-Bot setzt dann die Variable [`ISSUE_ASSISTANT_AI`](reference/variables.md#issue_assistant_ai) auf `off`, das Environment `issue-assistant` verlangt kein Secret, und `SUPPORT.md` sagt Meldenden, dass keine KI ihre Issues liest. Labels, Erinnerungen, das Schließen mit dem Release und die Befehle des Maintainers funktionieren wie zuvor. Das Secret `CLAUDE_CODE_OAUTH_TOKEN` zu löschen, stoppt die KI ebenfalls sofort, aber die Checkliste fragt dann wieder danach. `issue_assistant_ai=true` schaltet die KI später wieder ein. Die README gehört dir, deshalb lässt das Update das Badge des Issue-Assistenten darin: Nimm seine Zeile `[![issues: triaged by issue assistant](…)](https://dennis-otto.github.io/issue-assistant/)` von Hand heraus, und kopiere sie aus der [README des Issue-Assistenten](https://github.com/Dennis-Otto/issue-assistant#show-that-you-use-it) zurück, wenn du die KI wieder einschaltest.

## Wie verhindere ich, dass sich die Updates des Blueprints selbst mergen?

Setze die Repository-Variable [`BLUEPRINT_AUTOMERGE`](reference/variables.md#blueprint_automerge) auf `off`: Jedes Update des Blueprints wartet dann auf dich, mit seinen Notizen und den Dateien, die es ändert, in seiner Beschreibung. Setze sie in `[variables]` von `.github/repository.project.toml`, das der Settings-Bot anwendet, oder unter *Settings → Secrets and variables → Actions → Variables*. Damit sie sich wieder selbst mergen, setze sie dort auf `on` oder lösche die Variable auf GitHub, mit `gh variable delete BLUEPRINT_AUTOMERGE` oder auf jener Seite: Der Settings-Bot setzt Variablen, löscht aber nie eine, eine aus der Datei entfernte Zeile lässt `off` also stehen. Ein Update mit Konflikten wartet immer, ebenso eines, dessen Auto-Merge du abgeschaltet hast, das abgeschaltet bleibt.

Die anderen Bots, die ihre eigenen Pull Requests mergen, haben eigene Schalter:

- **Der Upstream-Bot einer Nextcloud-App** wartet, wenn [`UPSTREAM_AUTOMERGE`](reference/variables.md#upstream_automerge) auf `off` steht.
- **Renovate** mergt, was die Regeln von `.github/renovate.json5` erlauben; eine Regel mit `"automerge": false` stoppt das für die Pakete, die sie nennt. Die wöchentliche Auffrischung der Lock-Dateien mergt sich nur aus Versionen selbst, die mindestens eine Woche alt sind, und die von Composer mergt sich mit Versionen jeden Alters selbst, da nichts sie datiert ([Entscheidung 0174](decisions/0174-the-refresh-of-composer-merges-by-itself-with-versions-of-any-age.md)).

## Wie schnell kommt ein Release des Blueprints an?

In einem Repository der Release-App des Eigentümers des Blueprints binnen Minuten: Der Rollout startet seinen Blueprint-Bot gleich nach dem Release. In jedem anderen, etwa einem eines anderen Eigentümers, innerhalb eines Tages: Der nächtliche Blick des Bot-Health-Bots startet den Blueprint-Bot, sobald der Blueprint ein neueres Release hat, als `.copier-answers.yml` nennt, und der Pull Request des Bots es noch nicht bringt. Der Bot läuft außerdem jede Woche. Für ein Release, das nicht warten kann, starte ihn von Hand, mit `gh workflow run blueprint-update.yml` oder unter *Actions → Blueprint update*.

## Kann ein Repository privat sein, und was kostet es?

Ja: `python3 .github/blueprint.py create --private` legt ein privates Repository an. Öffentliche Repositorys nutzen GitHub Actions kostenlos. Ein privates hat bei GitHub Free 2.000 Minuten im Monat, und GitHub rundet jeden Job auf eine ganze Minute auf:

- **Die Zeitpläne** und die Läufe, die sie starten, kommen auf etwa 20 Läufe am Tag, etwa 600 im Monat.
- **Renovate als Workflow des Repositorys** (`renovate_runner` ist `self`) ist zwölfmal am Tag fällig, jedes Mal ein bis zwei Minuten, mit einem kurzen Lauf des Bot-Health-Bots danach: bis zu etwa 1.000 Minuten im Monat zusätzlich, auch wenn GitHub nur einen Teil davon startet. Antworte bei einem privaten Repository mit GitHub Free mit `mend`: Die [Mend-Renovate-App](https://github.com/apps/renovate) verbraucht keine deiner Minuten.
- **Die Prüfungen der Pull Requests** kosten mehr als die Zeitpläne, weshalb der Blueprint eine Prüfung nur dort ausführt, wo sie ein Ergebnis ändern kann, und mit wenigen Jobs auskommt (Entscheidungen [0009](decisions/0009-run-a-check-only-where-it-can-change-a-result.md) und [0027](decisions/0027-few-jobs-that-each-run-several-checks.md), englisch).

Manches, was der Blueprint einschaltet, ist nur für öffentliche Repositorys kostenlos, und der Blueprint kommt ohne es aus ([Entscheidung 0082](decisions/0082-a-private-repository-passes-its-checks-without-what-its-plan-lacks.md)):

| Teil | Öffentlich | Privat, Free | Privat, Pro oder Team | Mit Code Security |
| --- | --- | --- | --- | --- |
| Actions | kostenlos | 2.000 Minuten | 3.000 Minuten | nach Plan |
| Rulesets für `main` | ja | nein | ja | ja |
| Auto-Merge | ja | nein | ja | ja |
| Website | Pages | Artefakt | Pages | Pages |
| Code Scanning | ja | nein (CodeQL übersprungen) | nein (CodeQL übersprungen) | ja |
| Dependency Review | ja | OSV-Scanner | OSV-Scanner | ja |
| Secret Scanning | ja | gitleaks | gitleaks | mit Secret Protection |
| Private Meldungen von Schwachstellen | ja | nein | nein | nein |

GitHub Code Security und GitHub Secret Protection gibt es für Organisationen mit GitHub Team oder Enterprise. Ohne sie läuft jede verlangte Prüfung trotzdem, und sie besteht, wo nichts falsch ist:

- **`settings apply`** liest, ob das Repository privat ist und GitHub Code Security hat. Ohne setzt es die Variablen [`CODE_SCANNING`](reference/variables.md#code_scanning) und [`DEPENDENCY_REVIEW`](reference/variables.md#dependency_review) auf `off`, und das Ruleset von `main` wartet nicht mehr auf eine Analyse des Code Scannings. Was GitHub dem Repository nicht bietet, etwa die Rulesets, Auto-Merge und GitHub Pages bei GitHub Free oder die privaten Meldungen von Schwachstellen und die Freigabe der Läufe eines Forks, die es nur für öffentliche Repositorys gibt, nennt es als Hinweis, der nichts scheitern lässt; es setzt sie, sobald das Repository öffentlich ist oder einen Plan hat, der sie bietet, und setzt die Variablen zurück auf `on`.
- **CodeQL** analysiert nicht: Seine Bedingungen erlauben es für privaten Code nur mit GitHub Code Security oder Advanced Security. Die Prüfung *codeql* besteht mit einem Hinweis, der das sagt, damit die verlangten Prüfungen bleiben, wie sie sind.
- **zizmor** scheitert an jedem Fund, mit einer Anmerkung an seiner Zeile; **OSV-Scanner** behält seine Funde in seiner Prüfung. Die **Scorecard** wird übersprungen, denn ihre Action unterstützt ein privates Repository nur mit Code Security.
- **Das Dependency Review** überlässt die Schwachstellen der Prüfung *osv-scanner (pull request)*, die die Lock-Dateien des Pull Requests mit denen seiner Basis vergleicht. Die Lizenzen neuer Abhängigkeiten bleiben ungeprüft.
- **Die Website** jedes Laufs auf `main` ist bei GitHub Free das Artefakt `website`, wie die eines Pull Requests.
- **Secret Scanning** ist die Prüfung *gitleaks* jedes Pull Requests; der Push-Schutz von GitHub, der ein Geheimnis schon vor dem Push stoppt, fehlt.
- **Environments** und ihre Secrets, die das Release und die Bots nutzen, gehen auch bei GitHub Free: GitHub nimmt sie für ein privates Repository von `settings apply` an, obwohl seine Dokumentation sie erst ab GitHub Pro nennt.

Bei GitHub Free schützt nichts `main`: Ein Push geht an den Prüfungen vorbei, also bleib bei Pull Requests. `python3 .github/blueprint.py checklist` zeigt einem privaten Repository den Schritt *GitHub Code Security on*.

## Welche Dateien darf ein Projekt ändern?

Jede Datei, und jede Änderung übersteht die Updates:

- **Die Dateien des Projekts,** etwa die README, das Changelog, der Code, die Tests, die Manifeste und die Seiten der Website, überschreibt ein Update nie, und eine, die du löschst, etwa eine Datei des Beispielcodes, bleibt gelöscht. Die [Referenz](reference/questions.md#the-files-of-a-project) (englisch) listet ihre Muster aus `_skip_if_exists` von `copier.yml`.
- **Die Dateien des Blueprints,** etwa die Workflows und `scripts/check.sh`, übernehmen die Änderungen jedes Updates: `copier update` führt sie Zeile für Zeile mit den Änderungen des Repositorys zusammen und markiert einen Konflikt nur dort, wo beide dieselben Zeilen geändert haben.

Damit Updates selten Konflikte haben, ergänzt ein Projekt das Seine neben den Dateien des Blueprints statt in ihnen. Jedes Update behält diese Orte:

- **Einstellungen:** `.github/repository.project.toml`.
- **Prüfungen:** `scripts/check-project.sh` und für die gebaute Website `scripts/check-site.sh`; ihre Erklärungen in `.github/checks.project.toml`.
- **Workflows:** eigene Dateien in `.github/workflows/`.
- **Hinweise für Coding-Agents:** `.github/agents.project.md`.
- **Hosts und Dateien des Issue-Assistenten:** `.github/issue-assistant/config.project.toml`.
- **Antworten von OpenSSF Best Practices:** `.github/bestpractices.project.toml`, nie `.bestpractices.json`.
- **Deine Worte in einer Seite des Blueprints,** zwischen den beiden markierten Zeilen eines ihrer Teile:
  - deine Anforderungen, Prüfungen, Website und Releases am Ende von `## Requirements for changes`, in `## Checks`, am Ende von `## Website` und in `## Releases` in `CONTRIBUTING.md`
  - deine Hilfe und deine Issues unter den ersten Absätzen und über der Liste von `SUPPORT.md`
  - deine Sicherheit in `SECURITY.md` und [weitere Maintainer](#wie-betreue-ich-das-repository-zu-zweit) und deine Entscheidungen in `GOVERNANCE.md`
- **Dateien, die nur du ignorierst:** zwischen den beiden markierten Zeilen von `.gitignore`.
- **Ein Fund von zizmor, den du hinnimmst:** an der Zeile seines Workflows, mit `# zizmor: ignore[<audit>]` und dem Grund, nie in `.github/zizmor.yml`.

[Was einem Projekt gehört](features/updates.md#was-einem-projekt-gehört) sagt mehr zu jedem davon. Ein Fix, den jedes Repository braucht, gehört in den Blueprint, dessen nächstes Release ihn zu allen bringt.

Ein Pull Request erfährt das, wenn es passiert. Die Prüfung *lint* annotiert jede geänderte Datei des Blueprints, wie `.github/blueprint/owned.txt` sie auflistet, und der Bericht des PR-Coachs nennt sie mit den Orten oben, verlinkt ein neues Issue im Blueprint, das mit den Dateien ausgefüllt ist, und setzt das Label `blueprint-file`. Es bleibt ein Hinweis und lässt nichts scheitern, denn so eine Änderung kann richtig sein; setze die Repository-Variable [`BLUEPRINT_OWNERSHIP`](reference/variables.md#blueprint_ownership) (englisch) auf `fail`, um daraus einen Fehlschlag zu machen. Das Update des Blueprints und die Pull Requests der anderen Bots bekommen keinen Hinweis.

## Wie ändere ich später eine Antwort?

Mit einem Befehl im Ordner des Repositorys, etwa für die Topics:

```sh
python3 .github/blueprint.py answer 'topics=python, pypi, cli'
```

Er öffnet einen Pull Request mit der Änderung und bringt dich auf deinen Branch zurück; merge ihn, sobald seine Prüfungen grün sind. Was die Antwort in `.github/repository.toml` ändert, etwa eine Variable oder die Topics, wendet danach der Settings-Bot an.

- **Was bleibt:** jede andere Antwort und das Release des Blueprints, auf dem das Repository steht. Eine Datei des Projekts, die du gelöscht hast, etwa eine des Beispielcodes, bleibt gelöscht.
- **Was er braucht:** uv, pipx oder einen eigenen Copier, GitHub CLI und einen Schlüssel, der deine Commits signiert, wie ihn [die Fehlerbehebung](troubleshooting.md#ein-commit-hat-keine-verifizierte-signatur) einrichtet. Er prüft das zuerst und ändert nichts, solange etwas fehlt.
- **Ein Konflikt** hält ihn vor dem Commit an, und er nennt die Dateien und die Befehle, die übrig sind.
- **Unter Windows** scheitert `copier update` von Hand in einem großen Repository, mit etwa 600 eigenen Dateien oder mehr, mit `[WinError 206]`. Der Befehl funktioniert auch dort: Er legt die Dateien des Projekts beiseite, solange Copier läuft, und holt sie zurück, wie auch immer es ausgeht.
- **Mehrere Antworten auf einmal** gehen in einen Pull Request, jede als `name=wert`; [die Referenz](reference/questions.md) (englisch) erklärt die Namen.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-an-answer-changes.de.dark.svg">
  <img src="images/diagrams/how-an-answer-changes.de.svg" alt="Wie sich eine Antwort ändert: Du führst python3 .github/blueprint.py answer mit der neuen Antwort aus, etwa den Topics oder nach einem Umzug dem Eigentümer. Der Befehl prüft, was er braucht, beginnt einen Branch beim main von GitHub und lässt Copier das Repository auf dem Release aktualisieren, auf dem es steht. Dann tut er, was ein Mensch im Diff sehen müsste: Eine Datei des Beispiels, die du gelöscht hast, bleibt gelöscht, dein Code bleibt, wenn das Beispiel geht, und die Adressen in deinen Dateien folgen einem anderen Eigentümer oder Namen. Ein Konflikt hält ihn vor dem Commit an, mit den Dateien und den Befehlen, die übrig sind. Sonst committet er signiert, pusht und öffnet den Pull Request. Du mergst ihn, sobald seine Prüfungen grün sind, und der Settings-Bot wendet an, was die Antwort in den Einstellungen ändert.">
</picture>

`--dry-run` zeigt die Befehle, die er ausführt. Von Hand, oder auf einem Release des Blueprints, das `answer` noch nicht hat, sind es diese:

```sh
git fetch origin main
git switch --force-create change-the-answers FETCH_HEAD
uvx --from copier==9.19.1 copier update --defaults --vcs-ref=:current: --data 'topics=python, pypi, cli'
git add --all
git commit --signoff --message 'chore: change the answers of the blueprint'
git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push --set-upstream origin HEAD
gh pr create --fill
```

Mit pipx statt uv beginnt die Copier-Zeile mit `pipx run --spec copier==9.19.1 copier update`, und mit einem eigenen Copier mit `copier update`. Copier schreibt die Dateien des Beispiels, die du gelöscht hast, neu; schau also vor `git add` in `git status` und lösche sie wieder. Ohne `commit.gpgsign` ergänze `--gpg-sign` beim Commit.

## Mein Code hat das Beispiel ersetzt: Wie behandeln die Updates ihn nicht länger als Beispiel?

Antworte auf [`sample_code`](reference/questions.md#sample_code) mit Nein und merge den Pull Request:

```sh
python3 .github/blueprint.py answer sample_code=false
```

Copier löscht jede Datei, die nur das Beispiel gebracht hat, etwa `docs/index.md` und deinen eigenen Code in `src/`, weil die neue Antwort sie nicht mehr rendert, und der Befehl holt jede davon zurück. Der Pull Request ändert nur `.copier-answers.yml` und die Seiten, die vom Beispiel sprechen, etwa `CONTRIBUTING.md`. Von da an gehören die Dateien allein dir, und kein Update des Blueprints fasst sie an.

## Wie betreue ich das Repository zu zweit?

1. **Lade die zweite Person ein,** auf GitHub unter *Settings → Collaborators*, nach der Prüfung, die `GOVERNANCE.md` deines Repositorys verlangt. Im Repository eines persönlichen Kontos pusht sie Branches, prüft und merged, und nur du änderst die Einstellungen und die Secrets. Eine Organisation gibt eine Rolle deiner Wahl, bis zum Administrator.
2. **Nenne sie** in `GOVERNANCE.md`, zwischen den beiden markierten Zeilen unter der Tabelle der Maintainer, die jedes Update behält, etwa `- **[@octocat](https://github.com/octocat)**, maintainer: reviews and merges`.
3. **Verlangt ein Review voneinander,** wenn ihr eines wollt, mit `required_approvals = 1` unter `[branch]` von `.github/repository.project.toml`. Jeder Pull Request eines Menschen wartet dann auf die Zustimmung eines anderen, auch während der andere weg ist; die der Bots mergen ohne sie, wie [die Einstellungen](features/settings.md) es sagen.

## Wie benenne ich das Repository um, oder gebe es einem anderen Eigentümer?

GitHub leitet Links und git von der alten Adresse zur neuen, nicht aber die Besucher der Website auf GitHub Pages, und die Einstellungen, die Badges und die Release-App gehören noch zur alten.

1. **Benenne oder übertrage es** auf GitHub unter *Settings → General*, und richte deinen Klon darauf: `git remote set-url origin https://github.com/NEUER-OWNER/NEUER-NAME.git`.
2. **Ändere die Antworten** und merge den Pull Request: `python3 .github/blueprint.py answer owner=NEUER-OWNER` für einen anderen Eigentümer, `project_slug=NEUER-NAME` für einen anderen Namen, oder beides zugleich. Der Pull Request zieht auch die Adresse der Website um und die des Repositorys in deinen eigenen Dateien, etwa in den Badges der README; das Changelog bleibt, wie es geschrieben wurde.
3. **Gib einem anderen Eigentümer eine eigene Release-App.** Eine private App funktioniert nur für das Konto, dem sie gehört, also nimmt die Antwort die alte heraus, und bis es eine andere gibt, geht kein Release hinaus. Auf `main` legt `python3 .github/blueprint.py app register` eine an, und `app connect --key-file FILE` nimmt eine, die der Eigentümer schon hat, wie [die Anleitung](own-account.md#3-die-release-app-registrieren) zeigt.
4. **Wende die Einstellungen an,** als Administrator auf `main`: `python3 .github/blueprint.py settings apply`, danach `checklist`.
5. **Sag den Registries Bescheid.** PyPI und npm veröffentlichen nur aus dem Repository, das der Trusted Publisher nennt, also trage dort vor dem nächsten Release das neue ein. Die Images eines Containers gehen nach `ghcr.io` unter den neuen Eigentümer, und die alten bleiben beim alten.

## Ein Workflow lässt sich nicht starten (404)

Antwortet `gh workflow run` für einen Workflow, dessen Datei auf `main` liegt, mit `HTTP 404: workflow … not found on the default branch`, hat GitHub ihn nicht registriert, und dann startet ihn nicht einmal sein Zeitplan. Ein Lauf registriert seinen Workflow, und ein Push, der seine Datei ändert, ebenso; der erste Push eines neuen Repositorys registriert womöglich keinen ([#652](https://github.com/Dennis-Otto/repo-blueprint/issues/652)), also kann ein Workflow, den nur ein Zeitplan, ein Release oder eine Person startet, unbekannt bleiben, etwa der Blueprint-Bot, den der Rollout dann nicht starten kann. `python3 .github/blueprint.py checklist` nennt jeden davon, und im Ordner des Repositorys führst du aus:

```sh
python3 .github/blueprint.py workflows register
```

Das öffnet einen Pull Request mit einem Commit, den GitHub signiert und der ans Ende jedes Workflows, den GitHub nicht kennt, einen Kommentar anhängt. Merge ihn, sobald seine Prüfungen grün sind: Der Merge ist ein Push, der sie ändert, und registriert sie. Führ den Befehl dann noch einmal aus, und er öffnet den Pull Request, der die Kommentare wieder herausnimmt, sodass die Dateien wieder die des Blueprints sind. `create` macht den ersten Schritt von selbst, wenn GitHub einen Workflow eine Minute nach seinem Push noch nicht kennt ([Anleitung](guide.md#was-create-nach-seinem-push-nachsieht)).

## Wie verlasse ich den Blueprint?

Lösche `.github/workflows/blueprint-update.yml`, und kein Update des Blueprints kommt mehr; der Rollout des Blueprints lässt ein Repository ohne Blueprint-Bot aus, und kein Pull Request hört mehr, dass eine Datei dem Blueprint gehört. Alles andere bleibt und funktioniert, wie es ist, denn es ist eine Datei deines Repositorys: die Workflows, die Prüfungen, die Einstellungen als Code mit `.github/blueprint.py` und die anderen Bots. Die Lizenz des Blueprints, [MIT No Attribution](https://github.com/Dennis-Otto/repo-blueprint/blob/main/LICENSE), verlangt nichts für das, was du behältst, nicht einmal einen Hinweis. Behalte `.copier-answers.yml`, wenn du vielleicht zurückkommst: `copier update` setzt bei dem Release an, das sie nennt.

Um die Updates nur anzuhalten, statt den Blueprint zu verlassen, setze [`BLUEPRINT_AUTOMERGE`](reference/variables.md#blueprint_automerge) auf `off` und lass den Update-Pull-Request offen; ein neueres Release bringt ihn weiter.
