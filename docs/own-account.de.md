---
description: Repo Blueprint für dein eigenes GitHub-Konto oder deine Organisation, mit eigener Release-App, Renovate in deinen eigenen Repositorys oder als Mend-App und dem Issue-Assistenten mit oder ohne KI.
---

# Dein eigenes Konto

Der Blueprint funktioniert für jedes Konto und jede Organisation auf GitHub. Ein Repository daraus nennt nichts vom Eigentümer des Blueprints außer den Links auf den Blueprint und seine Werkzeuge, und jeder Bot läuft als eine App von dir. Diese Seite führt durch ein neues eigenes Repository, von der Kopie bis zu einer Checkliste ohne Kreuz und [dem ersten Release](#9-die-erste-änderung-und-das-erste-release).

## Was du mitbringst und was optional ist

- **Eine Release-App,** einmal für alle deine Repositorys, als die die Bots handeln: Ihr Token startet die Prüfungen der Release- und Update-Pull-Requests, darf Workflows ändern und legt die Release-Tags an, was das Token eines Jobs nicht kann. Nur der Eigentümer einer App hat ihren privaten Schlüssel, darum kann der Blueprint seine eigene nicht verleihen.
- **Renovate,** das die Abhängigkeiten aktuell hält: in einem Workflow jedes Repositorys, als deine Release-App, oder als Mend-Renovate-App, die du installierst. Der Renovate-Workflow des Blueprints läuft nur für die Repositorys des Eigentümers des Blueprints.
- **Die KI des Issue-Assistenten** ist optional. Ohne sie labelt der Issue-Assistent neue Issues weiter, erinnert und schließt und führt die Befehle des Maintainers aus, und es braucht kein Secret.
- **Die Settings-App** ist optional: eine zweite App mit nur den Berechtigungen der Einstellungen, die sie dann anstelle der Release-App anwendet, damit die Release-App kein *Administration* braucht. [Schritt 8](#8-die-settings-app-optional) richtet sie ein.
- **Der Rollout** ist optional: Der nächtliche Blick des Bot-Health-Bots startet den Blueprint-Bot jedes Repositorys, sobald der Blueprint ein neueres Release hat, also kommt ein Release innerhalb eines Tages, und der Bot läuft weiter jede Woche als Sicherheitsnetz. Das Update kommt als Pull Request, der [sich selbst mergt, sobald alle Prüfungen grün sind](features/updates.md); die Repository-Variable `BLUEPRINT_AUTOMERGE` mit dem Wert `off` lässt stattdessen jedes Update auf dich warten, wie [die Fragen und Antworten](faq.md#wie-verhindere-ich-dass-sich-die-updates-des-blueprints-selbst-mergen) sagen. Der Rollout des Blueprints startet nur die Bots der Repositorys seines Eigentümers gleich nach einem Release, binnen Minuten.

## 1. Den Blueprint kopieren

Du brauchst Git, Python ab 3.12, [uv](https://docs.astral.sh/uv/) und die GitHub CLI ab 2.48, angemeldet als Administrator deines Kontos oder deiner Organisation (`gh auth login`), einen Schlüssel, mit dem Git jeden Commit signiert, und keinen Checkout des Blueprints. `main` nimmt nur signierte Commits, vom ersten nach `create` an: Signiert Git noch keinen, richte einen Schlüssel ein, wie [die Fehlerbehebung](troubleshooting.md#ein-commit-hat-keine-verifizierte-signatur) sagt, mit SSH in wenigen Zeilen, und die Vorabprüfung von `create` warnt, bis es das tut.

```sh
uvx --from copier==9.19.1 copier copy gh:Dennis-Otto/repo-blueprint mein-projekt
```

[Die Anleitung](https://dennis-otto.github.io/repo-blueprint/de/guide.html#ein-repository-anlegen) zeigt diesen Befehl auch mit pipx und mit einem eigenen Copier; die anderen `uvx`-Befehle dieser Seite ändern sich genauso.

Copier fragt nach deinem Konto oder deiner Organisation, `owner`, und nimmt es als Maintainer. Lass die Frage nach der Release-App leer und beantworte zwei weitere:

- **`renovate_runner`**, wer Renovate ausführt: `self`, ein Workflow im Repository, die Vorgabe für jeden Eigentümer außer dem des Blueprints; oder `mend`, die Mend-Renovate-App, die zu einem privaten Repository mit GitHub Free besser passt, da sie [keine deiner Minuten](faq.md#kann-ein-repository-privat-sein-und-was-kostet-es) verbraucht. Die Repositorys des Eigentümers des Blueprints behalten den Workflow des Blueprints, `hub`, der schon für jedes von ihnen läuft.
- **`issue_assistant_ai`**, ob eine KI, Claude, jedes neue Issue analysiert; *no* schaltet sie aus.

Die Antworten, die für jedes Repository gleich bleiben, nimmt Copiers Einstellungsdatei auf, wie [die Anleitung zeigt](guide.md#dein-eigenes-konto):

```yaml
# ~/.config/copier/settings.yml
defaults:
  owner: octo-org
  author: Octo Org
  renovate_runner: self
  issue_assistant_ai: false
```

## 2. Das Repository anlegen

Jede Kopie bringt das Werkzeug des Blueprints in `.github/` mit, deshalb laufen dieser und jeder spätere Befehl im Ordner der Kopie; unter Windows startet `py -3` Python statt `python3`:

```sh
cd mein-projekt
python3 .github/blueprint.py create
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-a-new-repository-starts.de.dark.svg">
  <img src="images/diagrams/how-a-new-repository-starts.de.svg" alt="Wie ein neues Repository beginnt: copier copy schreibt die Dateien des Projekts und führt keinen Code des Blueprints aus. python3 .github/blueprint.py create, das jede Kopie mitbringt, macht den ersten Commit auf dem Branch main mit Sign-off, legt das Repository mit gh repo create an und pusht dorthin, wendet die Einstellungen als Code an und zeigt die Checkliste. Du erledigst die Schritte, die nur eine Person erledigen kann, etwa die Release-App und die Secrets, und dann laufen die Prüfungen und die Bots.">
</picture>

`create` nimmt den Eigentümer und den Namen aus deinen Antworten. Es prüft zuerst, was es braucht, und ein Befund mit ✘ hält es an, bevor etwas entsteht, und nennt den Befehl, der ihn behebt, wie [die Fehlerbehebung](troubleshooting.md#create-hält-bei-seiner-vorabprüfung-an) erklärt. Dann macht es den ersten Commit mit Sign-off auf dem Branch `main`, auf dem jeder Workflow läuft, mit den Skripten und dem Hook als ausführbar auch unter Windows, das keinen solchen Modus hat, legt das Repository an und pusht dorthin, öffentlich, außer du gibst `--private` an, wendet die Einstellungen als Code an und zeigt die Checkliste. `--dry-run` zeigt die Vorabprüfung und die Befehle und führt keinen aus, und ein Lauf, der mittendrin aufgehört hat, macht dort weiter, wenn du `create` noch einmal startest.

## 3. Die Release-App registrieren

Ein Befehl registriert die App auf deinem Konto oder deiner Organisation, mit Name und allen Berechtigungen vorausgefüllt und ohne Webhook, setzt ihren privaten Schlüssel und öffnet den Pull Request, der sie nennt. Lass Git vorher jeden Commit signieren, mit `commit.gpgsign` und einem Schlüssel auf deinem Konto, wie [die Fehlerbehebung](troubleshooting.md#ein-commit-hat-keine-verifizierte-signatur) es einrichtet: Die Regeln von `main` verlangen eine Signatur auf jedem Commit, auch auf dem, der die App nennt, und die Vorabprüfung von `app register` warnt, wenn Git keinen signiert.

```sh
python3 .github/blueprint.py app register
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-the-release-app-is-registered.de.dark.svg">
  <img src="images/diagrams/how-the-release-app-is-registered.de.svg" alt="Wie die Release-App registriert wird: python3 .github/blueprint.py app register prüft zuerst, was es braucht, und nichts geschieht, solange etwas es aufhalten würde. Ein Formular auf einem freien Port von 127.0.0.1 schickt das Manifest der App an GitHub, und du drückst auf der Seite von GitHub auf Create GitHub App. GitHub kommt zu diesem Port zurück, mit einem Code und dem State des Formulars; ein falscher State wird abgewiesen, und das Warten geht weiter. gh tauscht den Code gegen die App ID, die Client ID und den privaten Schlüssel. gh secret set nimmt den Schlüssel auf seiner Standardeingabe, sodass keine Datei ihn hält, und Copier nennt die App in einem Pull Request. Du installierst die App und mergst den Pull Request, und die Checkliste hakt die App ab.">
</picture>

Wie `create` prüft er zuerst, was er braucht, und ein mit ✘ markierter Befund hält ihn an, bevor etwas entsteht. Dann öffnet er in deinem Browser eine Seite, die das [Manifest der App](https://docs.github.com/en/apps/sharing-github-apps/registering-a-github-app-from-a-manifest) an GitHub schickt. Sei dort bei GitHub als Eigentümer des Repositorys oder als Eigentümer seiner Organisation angemeldet und drücke auf *Create GitHub App*. GitHub übergibt dann den Namen, die Client ID und die App ID der App, sodass nichts von Hand kopiert wird, und ihren privaten Schlüssel, dieses eine Mal:

- **Der private Schlüssel** geht über die Standardeingabe der GitHub CLI in das Secret `RELEASE_AUTOMATION_PRIVATE_KEY` der Umgebung `release`. Keine Datei hält ihn, nichts gibt ihn aus, und kein Download bleibt liegen.
- **Die Antworten des Blueprints** nennen die App auf einem eigenen Branch, in einem Pull Request, weil `create` `main` schon geschützt hat. `--no-update` gibt diese Befehle aus, statt sie auszuführen.

Zwei Dinge bleiben dir, und den Link des ersten gibt der Befehl aus:

1. **Installiere die App** auf dem Repository, unter `https://github.com/apps/NAME/installations/new`.
2. **Merge den Pull Request,** sobald seine Prüfungen grün sind, auf seiner Seite oder mit `gh pr merge --squash`. Die Prüfung *signed commits* nennt einen Commit ohne Signatur und wie du ihn neu signierst, wie es [die Fehlerbehebung](troubleshooting.md#ein-commit-hat-keine-verifizierte-signatur) tut.

Die Checkliste erkennt die Installation an der Check Suite, die GitHub für eine installierte App bei jedem Push öffnet. Sie hakt die App also nach dem Merge ab, wenn du zuerst installierst, und sonst nach dem nächsten Push.

Der Browser muss auf demselben Rechner laufen, denn nur dieser Rechner erreicht die Seite. Auf einem anderen Rechner gibt `--no-browser` die Adresse der Seite aus: Leite ihren Port weiter, etwa mit `ssh -L`, und öffne sie dort. Eine Organisation, die GitHub nicht als Eigentümer nennt, nimmt `--org ORG`. [Die Fehlerbehebung](troubleshooting.md#app-register-geht-nicht-weiter) zeigt, was zu tun ist, wenn der Befehl wartet oder anhält.

**Ein weiteres Repository** nimmt dieselbe App, registriere sie also einmal. Behalte die drei Zeilen, die der Befehl ausgegeben hat, in [der Einstellungsdatei von Copier](guide.md#dein-eigenes-konto), dann nennt jede neue Kopie die App. Jedes Repository braucht trotzdem den privaten Schlüssel: Drück auf der Einstellungsseite der App im Tab *Credentials* unter *Key pairs* auf *New key*; dein Browser speichert ihn als Datei, die du dem Befehl der Kopie gibst und danach löschst:

```sh
python3 .github/blueprint.py app connect --key-file private-key.pem
```

Derselbe Befehl nimmt eine App, die du von Hand registriert hast, mit den Berechtigungen, die [die Anleitung](guide.md#einmal-pro-repository) aufzählt, oder eine vorhandene Kopie, die die App noch nicht nennt: Ergänze `--name NAME --client-id CLIENT_ID --app-id APP_ID` von ihrer Einstellungsseite. Sie können nicht von GitHub kommen, das eine private App keinem Token der GitHub CLI zeigt. Der Befehl prüft sie wie die Fragen von Copier und nennt die App in einem Pull Request wie `app register`.

Bis die App genannt ist und ihren privaten Schlüssel hat, sagt jeder Bot, der als sie handelt, in seiner Zusammenfassung, was fehlt, statt an seinem Token zu scheitern: Einer, dessen Arbeit die der App ist, schlägt fehl, und einer, der einem Pull Request nur weiterhilft, warnt, wie die [Fehlerbehebung](troubleshooting.md#ein-bot-sagt-dass-er-die-release-app-braucht) zeigt. Eine App, die nicht auf dem Repository installiert ist, scheitert weiterhin an ihrem Token.

## 4. Die Einstellungen anwenden

`create` hat die Einstellungen angewendet, bevor die App einen Namen hatte. Sobald der Pull Request gemergt ist, wende sie noch einmal an:

```sh
git switch main
git pull
python3 .github/blueprint.py settings apply
```

Es setzt alles, was die API setzen kann: die Rulesets, die Variablen, die die App nennen, die Environments, die Sicherheitsfunktionen und die Actions, die laufen dürfen. Ein privates Repository geht auch, mit `--private` für `create`: Was GitHub ihm in seinem Plan nicht bietet, etwa Code Scanning oder die Rulesets bei GitHub Free, nennen die Einstellungen als Hinweis und überlassen es den Workflows, über die Variablen `CODE_SCANNING` und `DEPENDENCY_REVIEW`. Die [FAQ](faq.md#kann-ein-repository-privat-sein-und-was-kostet-es) zeigt, was mit welchem Plan geht.

## 5. Renovate

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/who-runs-renovate.de.dark.svg">
  <img src="images/diagrams/who-runs-renovate.de.svg" alt="Wer Renovate ausführt: Die Antwort renovate_runner entscheidet, wer Renovate für ein Repository ausführt. Der Eigentümer des Blueprints behält den Hub, den Renovate-Workflow des Blueprints, der es für jedes seiner Repositorys ausführt, auf dem die Release-App installiert ist. Jeder andere Eigentümer bekommt einen Renovate-Workflow im Repository selbst, der es alle zwei Stunden als Release-App ausführt, nur für dieses Repository, mit demselben Renovate und denselben Regeln; oder er installiert die Mend-Renovate-App, die keinen Workflow braucht und bei jedem Push kommt. Jeder Weg liest die Regeln aus .github/renovate.json5 und öffnet die Updates als Pull Requests, deren Prüfungen entscheiden, ob sie gemergt werden.">
</picture>

Jeder Weg liest dieselben Regeln, die des Blueprints in `.github/renovate-blueprint.json5` und deine in `.github/renovate.json5`, und hält kein Issue offen: Was auf dich wartet, ist ein Pull Request. Die Checkliste hakt Renovate ab, sobald es einen Pull Request geöffnet hat.

- **`self`, ein Workflow des Repositorys:** `.github/workflows/renovate.yml` ist alle zwei Stunden fällig und führt Renovate als deine Release-App aus, mit einem Token nur für dieses Repository und ohne *Administration*.
  - Sein erster Lauf startet von selbst, und *Actions → Renovate → Run workflow* startet sofort einen. Ein Lauf ohne die Release-App sagt in seiner Zusammenfassung, was fehlt.
  - Es ist der Workflow des Hubs des Blueprints, mit demselben Renovate, gepinnt auf seinen Digest, das jedes Update des Blueprints weiterbewegt. `.github/renovate-global.json5` hält die Einstellungen des Bots: Commits über die API, die GitHub signiert, und keine Skripte der Paketmanager. Der Bot-Benutzer deiner App ist der Autor.
  - Ein Pull Request, der die Regeln oder eine Lock-Datei ändert, zeigt in seiner Prüfung *renovate rules*, ob Renovate sie weiter annimmt und liest, und [die Fehlerbehebung](troubleshooting.md#die-prüfung-renovate-rules-scheitert) erklärt ein Scheitern.
- **`mend`, die Mend-Renovate-App:** Installiere die [Mend-Renovate-App](https://github.com/apps/renovate) auf dem Repository. Sie liest dieselben Regeln, kommt bei jedem Push statt nach einem Zeitplan und braucht keinen Workflow und kein Token von dir. Der Branch-Bot und der Fix-Bot aktualisieren ihre Branches als deine Release-App, was Renovate für eine Bearbeitung durch jemand anderen hielte. Deshalb nehmen die Regeln des Blueprints die Commits deiner App als Renovates eigene, mit einem Muster aus dem Namen in deinen Antworten, und du musst nichts eintragen ([Entscheidung 0104](decisions/0104-renovate-takes-the-commits-of-the-release-app-for-its-own.md)). Nennst du die App nur in `.github/repository.project.toml`, bittet dich die Checkliste, auch ihren Namen zu beantworten.

Um die Antwort später zu ändern, führ `python3 .github/blueprint.py answer renovate_runner=mend` aus und merge den Pull Request, den es öffnet.

## 6. Der Issue-Assistent

Mit `issue_assistant_ai` analysiert der Issue-Assistent jedes neue Issue mit Claude, und die Checkliste fragt nach seinem Token, als Secret `CLAUDE_CODE_OAUTH_TOKEN` des Environments `issue-assistant`: `claude setup-token` von [Claude Code](https://code.claude.com/docs) erzeugt es für ein Claude-Abo, und ein API-Schlüssel von Anthropic tut es auch, als Secret `ANTHROPIC_API_KEY`. Ohne die KI setzt `.github/repository.toml` die Variable `ISSUE_ASSISTANT_AI` auf `off`, das Environment fragt nach keinem Secret, `SUPPORT.md` sagt den Meldenden, dass keine KI ihre Issues liest, und die README zeigt kein Badge des Issue-Assistenten; Labels, Erinnerungen, Schließen und die Befehle des Maintainers funktionieren wie bisher. `python3 .github/blueprint.py answer issue_assistant_ai=false` schaltet die KI später aus und `=true` wieder ein. Die README gehört dir, deshalb fügt das Update das Badge nicht hinzu: kopiere seine Zeile aus der [README des Issue-Assistenten](https://github.com/Dennis-Otto/issue-assistant#show-that-you-use-it).

## 7. Die Checkliste

```sh
python3 .github/blueprint.py checklist
```

Sie zeigt, welche Schritte erledigt sind und was für einen Menschen bleibt, in drei Gruppen, jede mit der Zahl dessen, was offen ist, und nennt den Schritt, der als Nächstes kommt:

- **Needed for the bots and the releases,** nötig für die Bots und die Releases: die Release-App und ihre Installation, die Einstellungen, die Secrets, Renovate und was die Registry oder der Store deiner Art von Projekt vor dem ersten Release verlangt.
- **Once, as only a person can,** einmal und nur von einem Menschen: das Community-Profil, die Social-Preview, hochgeladen und aktuell, und die Einstellungen von GitHub, die keine API bietet. Nichts wartet auf sie.
- **Nice to have,** schön zu haben: die Badges und die Sponsorships.

Ein privates Repository bekommt dazu den Schritt *GitHub Code Security on*, neutral ohne sie, da der Plan seines Eigentümers sie vielleicht nicht bietet, und sein Schritt der Social-Preview bleibt neutral, bis das Repository öffentlich ist, da GitHub die Social-Preview nur für ein öffentliches zeigt. Sobald die erste Gruppe ihre Haken hat, kümmert sich das Repository um sich selbst. Darauf musst du nicht warten: [die erste Änderung](#9-die-erste-änderung-und-das-erste-release) kann jetzt beginnen.

## 8. Die Settings-App (optional)

Die Release-App kann alles, was die Bots brauchen, auch die Verwaltung jedes Repositorys: seine Rulesets, Environments, Variablen und die Actions, die laufen dürfen. Eine zweite App, die **Settings-App**, kann die Verwaltung übernehmen, damit die Release-App, die die meisten Workflows nutzen, sie abgeben kann: Ein gestohlener Schlüssel der Release-App kann dann kein Ruleset mehr ändern und keine neue Action zulassen.

- **Der Settings-Bot** wendet die Einstellungen als Settings-App an, jede Woche und nach jeder Änderung an ihnen.
- **Der Release-Workflow** schließt jeden Tag und nach einem Push auf `main`, der eine `osv-scanner.toml` ändert, die Dependabot-Alerts der Advisories, die eine solche Datei akzeptiert, mit dem Grund und dem Ende der Akzeptanz, und öffnet jeden, den er geschlossen hat, wieder, sobald die Akzeptanz weg ist: Das Token eines Workflows kann die Dependabot-Alerts nicht lesen.
- **Der Blueprint-Bot** lässt die Actions eines neuen Releases des Blueprints starten, bevor er das Update pusht: Er ergänzt die Liste der erlaubten Actions auf GitHub um die Muster aus `[actions.selected]` des Releases und nimmt keines weg, sodass die Prüfungen des Update-Pull-Requests ohne ein `settings apply` von seinem Branch starten. Der Settings-Bot verengt die Liste nach dem Merge auf die Einstellungen.
- **Die Release-App** braucht dann kein *Administration*, *Pages*, *Variables*, *Environments* und *Secrets* mehr.

Ohne Settings-App funktioniert alles wie bisher: Die Release-App wendet die Einstellungen an und schließt die akzeptierten Dependabot-Alerts, und ein Update, das eine neue Action bringt, wartet auf `settings apply` von seinem Branch. Ist nur die Variable oder nur das Secret gesetzt, warnen beide Bots und machen mit der Release-App weiter.

1. **Registriere die App** auf deinem Konto, mit ausgefüllten Berechtigungen und ohne Webhook, über [diesen Link](https://github.com/settings/apps/new?description=Applies+the+settings+as+code+of+the+repositories+made+from+Repo+Blueprint.&public=false&webhook_active=false&administration=write&issues=write&pages=write&vulnerability_alerts=write&actions=read&contents=read&environments=read), oder für eine Organisation unter derselben Adresse mit `https://github.com/organizations/ORG/settings/apps/new`. Gib ihr einen Namen, etwa `octo-org-settings`, und diese Repository-Berechtigungen, keine anderen:

    | Berechtigung | Zugriff | Wofür |
    | --- | --- | --- |
    | Administration | Read and write | Rulesets, die Schalter der Sicherheit, die erlaubten Actions, Environments |
    | Issues | Read and write | die Labels |
    | Pages | Read and write | die Einstellungen der Website |
    | Dependabot alerts | Read and write | die Dependabot-Alerts der Advisories, die eine `osv-scanner.toml` akzeptiert, die der Release-Workflow schließt und wieder öffnet |
    | Variables | Read and write | die Variablen aus `[variables]`; von Hand setzen, der Link kann es nicht |
    | Actions | Read-only | die Einstellungen der Workflows |
    | Contents | Read-only | die Dateien des Community-Profils |
    | Environments | Read-only | die Environments, ihre Branch-Regeln und die Namen ihrer Secrets, nie ihre Werte |
    | Metadata | Read-only | das GitHub selbst verlangt |

    Lass *Where can this GitHub App be installed?* auf *Only on this account* und lege die App an.

2. **Notiere ihre Client ID** auf der Einstellungsseite der App und drück in ihrem Tab *Credentials* unter *Key pairs* auf *New key*; dein Browser speichert den Schlüssel als Datei, etwa `octo-org-settings.2026-10-25.private-key.pem`, die die Befehle unten `settings-private-key.pem` nennen.
3. **Installiere die App** auf jedem Repository aus dem Blueprint, denselben wie die Release-App: *Install App* auf der Einstellungsseite der App, dann *Only select repositories*.
4. **Nenne sie in jedem Repository,** mit ihrer Client ID als Variable und ihrem Schlüssel als Secret des Environments `release`, das nur `main` nutzen darf. Die GitHub CLI liest die Datei und zeigt den Schlüssel nirgends; lösch die Datei danach. In Git Bash oder einer anderen POSIX-Shell:

    ```sh
    for repo in octo-org/mein-projekt octo-org/another; do
      gh variable set SETTINGS_APP_CLIENT_ID --repo "$repo" --body CLIENT_ID
      gh secret set SETTINGS_APP_PRIVATE_KEY --env release --repo "$repo" < settings-private-key.pem
    done
    ```

    In PowerShell, die weder dieses `for` noch ein `<` kennt, das eine Datei liest:

    ```powershell
    foreach ($repo in 'octo-org/mein-projekt', 'octo-org/another') {
      gh variable set SETTINGS_APP_CLIENT_ID --repo $repo --body CLIENT_ID
      Get-Content -Raw settings-private-key.pem | gh secret set SETTINGS_APP_PRIVATE_KEY --env release --repo $repo
    }
    ```

    Die Variable kann auch in den Einstellungen als Code stehen, als `SETTINGS_APP_CLIENT_ID = "CLIENT_ID"` unter `[variables]` in `.github/repository.project.toml`, die der Settings-Bot zuerst noch mit der Release-App anwendet.

5. **Prüf es:** *Actions → Settings → Run workflow*. Der Lauf nimmt den Schritt *Create a token of the settings app* und überspringt *Check that the release app is set up*. Verweigert GitHub das Token, einer App, die nicht auf dem Repository installiert ist oder der eine Berechtigung fehlt, sagt es die Zusammenfassung des Laufs, und keine Einstellung ändert sich.
6. **Einer App, die vor dem Schließen der Dependabot-Alerts registriert wurde,** fehlt deren Berechtigung, und der Job *dependabot alerts* des Release-Workflows schlägt fehl oder hinterlässt, in einem Repository eines anderen Eigentümers als dem des Blueprints, einen Hinweis: auf der Einstellungsseite der App, die die Zusammenfassung des Laufs nennt, der Settings-App oder ohne sie der Release-App, unter *Permissions & events* → *Repository permissions* *Dependabot alerts* auf *Read and write* setzen und *Save changes* drücken. GitHub bittet dann darum, die neue Berechtigung auf der Installation zu akzeptieren: *Settings → Applications → Installed GitHub Apps*, *Configure* neben der App, *Review request*, *Accept new permissions*. Danach *Actions → Release → Run workflow*, oder auf seinen nächsten täglichen Lauf warten.
7. **Nimm der Release-App die Berechtigungen,** sobald der Settings-Bot in jedem Repository als Settings-App gelaufen ist: auf der Einstellungsseite der Release-App unter *Permissions & events* *Administration*, *Pages*, *Variables*, *Environments* und *Secrets* auf *No access* und *Dependabot alerts* auf *Read-only*. Ihre übrigen Berechtigungen bleiben, für den Release-Bot, Renovate, den Blueprint-Bot und die anderen.

`gh variable delete SETTINGS_APP_CLIENT_ID` gibt die Einstellungen an die Release-App zurück, die dann ihre Berechtigungen wieder braucht.

## 9. Die erste Änderung und das erste Release

Keiner der Schritte oben hält deine Arbeit auf: Die Prüfungen laufen ab dem ersten Pull Request, und nur ein Release wartet auf die Release-App.

1. **Richte die Werkzeuge ein,** wie es *Checks* in `CONTRIBUTING.md` deines Repositorys für seine Art zeigt, und führe einmal `bash scripts/check.sh` aus. In einem neuen Repository läuft es durch.
2. **Ersetze das Beispiel** auf einem Branch, etwa `git switch --create feat/first-steps`. Es zeigt, wo der Code und seine Tests hingehören, und jede Zeile des Codes braucht einen Test; eine Datei davon, die du löschst, bleibt gelöscht.
3. **Sag, was sich für Nutzer ändert,** in einer neuen Datei wie `changelog.d/first-steps.md`, mit einer Zeile `### Features` darüber.
4. **Öffne den Pull Request** und lass ihn sich selbst mergen, sobald seine Prüfungen bestehen:

    ```sh
    git add --all
    git commit --signoff --gpg-sign --message 'feat: the first steps'
    git push --set-upstream origin HEAD
    gh pr create --fill
    gh pr merge --auto --squash
    ```

    Fragt git beim Push nach einem Passwort, meldet `gh auth setup-git` es einmalig als GitHub CLI an.

    Der Titel des Pull Requests sagt, was das Release daraus macht: `feat: …` eine neue Minor-Version, `fix: …` einen Patch und `docs: …` oder `chore: …` keins. Scheitert eine Prüfung, sagt der Kommentar des PR-Coachs, warum und wie du es behebst, und der Fix-Bot committet, was ein Befehl beheben kann.

5. **Veröffentliche es.** Nach dem Merge öffnet der Release-Bot den Pull Request *chore: release 0.1.0* und hält ihn aktuell. Merge ihn, wenn deine Nutzer bekommen sollen, was er auflistet: Das signiert den Tag, baut das Release und liefert es aus, sobald die Schritte [deiner Art von Projekt](guide.md#arten-von-projekten) erledigt sind, etwa der Trusted Publisher.

Von hier an haben die Fragen und Antworten den Rest: [eine andere Antwort](faq.md#wie-ändere-ich-später-eine-antwort), [ein zweiter Maintainer](faq.md#wie-betreue-ich-das-repository-zu-zweit), [ein anderer Name oder Eigentümer](faq.md#wie-benenne-ich-das-repository-um-oder-gebe-es-einem-anderen-eigentümer) und [der Weg hinaus](faq.md#wie-verlasse-ich-den-blueprint).
