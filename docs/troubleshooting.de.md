---
description: "Was zu tun ist, wenn in einem Repository von Repo Blueprint etwas nicht funktioniert: ein create, das bei seiner Vorabprüfung oder mittendrin anhält, ein Commit ohne verifizierte Signatur, ein Skript, das nicht ausführbar ist, ein Update mit Konflikten, eine Pflichtprüfung, die nie berichtet, settings apply ohne Administratorrechte, ein Settings-Bot, dessen Token die Release-App verweigert, ein Schalter der Sicherheit, den GitHub aus lässt, ein Release-Pull-Request ohne Prüfungen, Renovate, das keine Updates öffnet, und OSV-Scanner, der eine Version meldet, die ein anderes Paket festlegt."
---

# Fehlerbehebung

Die meisten Probleme erklären sich dort, wo sie auftreten: Eine Prüfung, die scheitert, sagt in ihrer Zusammenfassung und im Kommentar des PR-Coachs am Pull Request, was sie gefunden hat und wie man es behebt, ein Bot sagt in der Zusammenfassung seines Laufs, was fehlt, und der Bot-Health-Bot hält für jeden Bot, der auf `main` scheitert, ein Issue offen. Lies das zuerst. Diese Seite behandelt, was darüber hinaus eine Person braucht. Die häufigen Fragen stehen auf der Seite [Fragen und Antworten](faq.md).

**Ein neues Repository:**

- [create hält bei seiner Vorabprüfung an](#create-hält-bei-seiner-vorabprüfung-an) oder [hat mittendrin aufgehört](#create-hat-mittendrin-aufgehört)
- [app register geht nicht weiter](#app-register-geht-nicht-weiter)
- [Ein Skript oder der Hook ist nicht ausführbar](#ein-skript-oder-der-hook-ist-nicht-ausführbar)
- [Ein Workflow lässt sich nicht starten (404)](faq.md#ein-workflow-lässt-sich-nicht-starten-404)

**Ein Pull Request, der nicht gemergt wird:**

- [Ein Update des Blueprints hat Konflikte](#ein-update-des-blueprints-hat-konflikte)
- [Ein Commit hat keine verifizierte Signatur](#ein-commit-hat-keine-verifizierte-signatur)
- [Eine Pflichtprüfung berichtet nie](#eine-pflichtprüfung-berichtet-nie)
- [Der Release-Pull-Request hat keine Prüfungen](#der-release-pull-request-hat-keine-prüfungen)
- [Die Auffrischung der Lock-Dateien wartet](#die-auffrischung-der-lock-dateien-wartet)
- [Ein Release ändert eine Datei des Projekts](#ein-release-ändert-eine-datei-des-projekts)
- [Der Titel hat sich geändert, oder eine Datei ist in changelog.d aufgetaucht](#der-titel-eines-pull-requests-hat-sich-geändert-oder-eine-datei-ist-in-changelogd-aufgetaucht)

**Eine Prüfung, die rot bleibt:**

- [OSV-Scanner meldet eine Version, die ein anderes Paket festlegt](#osv-scanner-meldet-eine-version-die-ein-anderes-paket-festlegt)
- [Eine Lock-Datei passt nicht mehr zu ihrer Quelle](#eine-lock-datei-passt-nicht-mehr-zu-ihrer-quelle)
- [Die Prüfung renovate rules scheitert](#die-prüfung-renovate-rules-scheitert)
- [Kein Commit des Diagramm-Bots kommt](#kein-commit-des-diagramm-bots-kommt)
- [Die Website nennt ein Bild, das Git nicht verfolgt](#die-website-nennt-ein-bild-das-git-nicht-verfolgt)

**Ein Bot, der stehen bleibt:**

- [Ein Bot sagt, dass er die Release-App braucht](#ein-bot-sagt-dass-er-die-release-app-braucht)
- [Renovate öffnet keine Updates](#renovate-öffnet-keine-updates), [lässt einen Branch in Ruhe](#renovate-lässt-einen-branch-in-ruhe) oder [überspringt eine Lock-Datei](#renovate-überspringt-eine-lock-datei)
- [Der Settings-Bot scheitert an seinem Token](#der-settings-bot-scheitert-an-seinem-token) oder [nennt einen Schalter, den GitHub nicht umsetzt](#die-einstellungen-nennen-einen-schalter-den-github-nicht-umsetzt)
- [Die Einstellungen ohne Administratorrechte anwenden](#die-einstellungen-ohne-administratorrechte-anwenden)
- [Ein geplanter Workflow ist nicht gelaufen](#ein-geplanter-workflow-ist-nicht-gelaufen)

## create hält bei seiner Vorabprüfung an

**Was du siehst:** `python3 .github/blueprint.py create` zeigt *The preflight of OWNER/NAME* mit einer Zeile mit ✘ und darunter dem Befehl, der sie behebt, und endet mit *the preflight found 1 problem that would stop create, which made nothing*.

**Warum:** Vor seinem ersten Schritt prüft `create`, was seine Schritte brauchen, damit ein fehlendes Werkzeug oder Recht kein halb fertiges Repository hinterlässt. Die Vorabprüfung fragt git, gh und die Registry eines Pakets nur, und `create` macht nichts, solange ein Befund ein ✘ trägt. Ein Befund mit · ist einer, auf den GitHub nicht geantwortet hat, den die Vorabprüfung nicht erkennen kann oder der nur warnt, etwa ein Git, das keinen Commit signiert, und er hält nichts an. `python3 .github/blueprint.py doctor` führt die Vorabprüfung allein aus, und `create --dry-run` zeigt sie mit den Befehlen.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-create-checks-first-and-goes-on-where-it-stopped.de.dark.svg">
  <img src="images/diagrams/how-create-checks-first-and-goes-on-where-it-stopped.de.svg" alt="Wie create zuerst prüft und dort weitermacht, wo es aufgehört hat: python3 .github/blueprint.py create beginnt mit seiner Vorabprüfung, die nur fragt: Python, Git und die Identität des ersten Commits, die GitHub CLI und ihre Anmeldung mit den Scopes repo und workflow, den Eigentümer und den Namen. Ein Befund mit ✘ hält es an, bevor etwas entsteht, und nennt den Befehl, der ihn behebt; python3 .github/blueprint.py doctor zeigt dasselbe allein. Eine neue Kopie bekommt dann git init, ihren ersten Commit und gh repo create mit dem Push. Ein Ordner, dessen origin schon zum Repository auf GitHub pusht, von einem Lauf, der mittendrin aufgehört hat, bekommt nur den Push, wenn GitHub noch keinen Branch main hat. Beide enden mit settings apply und der Checkliste.">
</picture>

**Was zu tun ist:** Führe den Befehl unter dem Befund aus, dann noch einmal `create`.

- **Python vor 3.12:** Die Werkzeuge des neuen Repositorys, etwa seine Lock-Dateien, brauchen Python ab 3.12. Installiere es von [python.org](https://www.python.org/downloads/); unter Windows startet `py -3` es.
- **Git ist nicht installiert:** Installiere es von [git-scm.com](https://git-scm.com/downloads).
- **Git hat keinen Namen oder keine E-Mail-Adresse für den Commit:** `git config --global user.name "Dein Name"` und `git config --global user.email "du@example.com"`. Der Sign-off des ersten Commits nennt sie.
- **Git signiert keinen Commit oder nennt keinen Schlüssel dafür (·):** `create` macht weiter, denn sein erster Commit kommt vor den Regeln von `main` an, aber jeder Commit danach braucht eine Signatur: Richte einen Schlüssel ein, wie [Ein Commit hat keine verifizierte Signatur](#ein-commit-hat-keine-verifizierte-signatur) sagt. *Git signs a commit only with --gpg-sign* heißt, dass Git einen Schlüssel hat: `git config --global commit.gpgsign true` signiert jeden Commit damit.
- **Die GitHub CLI vor 2.48, oder keine:** Installiere oder aktualisiere sie, wie [ihre Installation](https://github.com/cli/cli#installation) es beschreibt.
- **gh ist nicht bei github.com angemeldet:** `gh auth login --hostname github.com --scopes workflow`. Mit einem Token in der Variable `GH_TOKEN` nutzt gh dieses: Gib ihm die Scopes, oder entferne die Variable.
- **Ohne die Scopes, die create braucht:** `gh auth refresh --hostname github.com --scopes workflow,read:org`, mit den Scopes, die der Befund nennt. `repo` legt das Repository an und pusht, `workflow` pusht die Dateien in `.github/workflows/` über HTTPS, die GitHub ohne ihn ablehnt (mit `ssh` als Git-Protokoll von gh pusht sie der Schlüssel, und die Vorabprüfung fragt nicht nach `workflow`), und `read:org` zeigt, ob dir die Organisation gehört. Ein Fine-grained Token nennt keine Scopes, deshalb kann die Vorabprüfung es nicht erkennen (·): Es muss Repositorys des Eigentümers anlegen dürfen, mit *Administration*, *Contents* und *Workflows* (Lesen und Schreiben).
- **GitHub hat kein Konto und keine Organisation dieses Namens:** Der Eigentümer in den Antworten ist falsch geschrieben. Nenne das Repository mit `python3 .github/blueprint.py --repo OWNER/NAME create`.
- **Ein eigenes Konto, während gh als ein anderes angemeldet ist:** Nur dieses Konto legt seine Repositorys an. `gh auth switch --user OWNER` wechselt zu ihm, wenn gh es kennt, `gh auth login` meldet es an.
- **Kein Mitglied der Organisation, oder eingeladen:** Ein Owner der Organisation nimmt dich auf, oder du nimmst die Einladung unter `https://github.com/orgs/OWNER/invitation` an.
- **Ein Mitglied der Organisation, kein Owner (·):** `gh repo create` klappt, wo die Organisation ihren Mitgliedern erlaubt, Repositorys anzulegen, und dann bist du Administrator des Repositorys, das du angelegt hast, was `settings apply` braucht. Sonst startet ein Owner `create`.
- **Der Name ist vergeben:** Wähle einen anderen mit `--repo OWNER/NAME`. Ist es das Repository, das ein früherer Lauf von `create` angelegt hat, verbinde den Ordner mit `git remote add origin https://github.com/OWNER/NAME.git` damit und starte `create` noch einmal, das dort weitermacht.
- **Der Name des Pakets ist auf PyPI oder npm vergeben (·):** `create` macht weiter, aber das erste Release würde dort scheitern, und bis dahin führt die Installation in der README zum Paket eines anderen. Ist es nicht dein Paket, gib diesem einen anderen Namen, als `name` in `pyproject.toml` oder `package.json` und in `README.md`; das Repository behält seinen.
- **origin pusht zu einem Repository, das GitHub nicht hat:** Es wurde gelöscht, oder die Adresse ist falsch. `git remote remove origin`, dann noch einmal `create`.

## create hat mittendrin aufgehört

**Was du siehst:** `create` hat nach `gh repo create` aufgehört, beim Push oder bei `settings apply`, etwa bei einer Verbindung, die abbrach, und der Ordner pusht jetzt zu `origin`.

**Warum:** `gh repo create` legt das Repository auf GitHub an und fügt `origin` hinzu, bevor es pusht, deshalb hinterlassen ein Push oder Einstellungen, die scheiterten, ein Repository, das da ist.

**Was zu tun ist:** Starte `python3 .github/blueprint.py create` noch einmal. Pusht `origin` zum Repository der Antworten, und GitHub hat es, macht `create` beim ersten Schritt weiter, der noch fehlt: dem Push von `main`, wenn GitHub noch keinen Branch `main` hat, angemeldet durch gh wie bei `gh repo create --push`, dann `settings apply` und die Checkliste, die nur ändern, was abweicht. Ein Ordner, der zu einem anderen Repository pusht, ist keine neue Kopie, und `create` lehnt ihn ab.

## Ein Commit hat keine verifizierte Signatur

**Was du siehst:** GitHub blockiert den Merge eines Pull Requests mit *Commits must have verified signatures*, und die Prüfung *signed commits* nennt einen Commit mit dem Grund von GitHub, etwa `unsigned`, `unknown_key` oder `bad_email`. Oder ein Commit bricht mit *gpg failed to sign the data* oder *user.signingkey needs to be set* ab, oder die Vorabprüfung von `create`, `doctor` oder `app register` zeigt *Git signs no commit, and main takes signed commits only*.

**Warum:** `settings apply` gibt `main` die Regel, dass jeder Commit eine Signatur trägt, die GitHub verifiziert, damit niemand einen Commit im Namen eines anderen pushen kann, und niemand mergt an ihr vorbei. Der erste Commit von `create` kommt vor der Regel an, und jeder Commit danach braucht eine Signatur: der von `app register`, deine eigenen und die eines Updates des Blueprints von Hand. `git commit -s` ergänzt nur das Sign-off des Developer Certificate of Origin, und `-S` signiert, also braucht ein Commit beides. GitHub verifiziert eine Signatur, wenn der Schlüssel auf deinem Konto als *Signing Key* liegt, eine eigene Art neben dem Schlüssel, der dich anmeldet, und wenn die E-Mail-Adresse des Commits auf deinem Konto verifiziert ist.

**Was zu tun ist:** Richte einmal einen Schlüssel ein, vor dem ersten Commit nach `create`. Mit SSH, mit dem Git ab 2.34 signiert, erzeugen diese Zeilen einen Schlüssel, wo du noch keinen hast, lassen Git jeden Commit damit signieren und legen ihn als Signing Key auf dein Konto, nachdem gh den Scope dafür bekommen hat:

```sh
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -C "du@example.com"
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519.pub
git config --global commit.gpgsign true
gh auth refresh --hostname github.com --scopes admin:ssh_signing_key
gh ssh-key add ~/.ssh/id_ed25519.pub --type signing --title "Signing key"
```

Lass die erste Zeile weg, wenn es `~/.ssh/id_ed25519` schon gibt, und lege den Schlüssel statt mit den letzten beiden in den Einstellungen deines Kontos auf GitHub an, unter *SSH and GPG keys → New SSH key* mit der Art *Signing Key*. Mit einem Schlüssel von GPG folge statt dieser Zeilen [der Anleitung von GitHub](https://docs.github.com/de/authentication/managing-commit-signature-verification). `python3 .github/blueprint.py doctor` zeigt dann *Git signs every commit*, und [der Leitfaden für Beiträge](https://github.com/Dennis-Otto/repo-blueprint/blob/main/CONTRIBUTING.md#requirements-for-changes) jedes Repositorys sagt dasselbe.

Ein Branch, dessen Commits keine Signatur haben, oder eine, die GitHub nicht verifiziert, bekommt sie neu signiert und gepusht: Der Rebase auf das neueste `main` von GitHub schreibt jeden Commit des Branches neu mit Signatur, auch wenn der Branch schon dort beginnt, wofür `--force-rebase` sorgt.

```sh
git fetch origin main
git rebase --force-rebase --gpg-sign FETCH_HEAD
git push --force-with-lease
```

`--force-with-lease` ersetzt den Branch auf GitHub nur, solange er der ist, den du neu aufgesetzt hast, und die Prüfungen des Pull Requests laufen noch einmal. Bei `unknown_key` lege den Schlüssel wie oben auf dein Konto; bei `bad_email` verifiziere die E-Mail-Adresse des Commits auf deinem Konto oder committe mit einer, die es ist, `git config --global user.email`, und signiere die Commits neu.

## Ein Skript oder der Hook ist nicht ausführbar

**Was du siehst:** Die Prüfung scheitert in ihrem Schritt *Git hooks* mit `.githooks/pre-push: is not executable, so git skips it`, oder `./scripts/check.sh` antwortet unter Linux, unter macOS oder im Dev-Container mit `Permission denied`.

**Warum:** Git führt einen Hook, und eine Shell ein Skript über seinen Pfad, nur aus, wenn seine Datei ausführbar ist, was Git als Modus `100755` festhält. Windows hat keinen solchen Modus, deshalb hält Git für Windows eine neue Datei als einfache fest, `100644`. `create` hält jede Datei, die die Vorlage als ausführbar markiert, vor dem ersten Commit als ausführbar fest, und Copier behält den Modus einer Datei, die Git schon hat, aber ein Repository, das `create` eines älteren Releases unter Windows angelegt hat, hat einfache Dateien, ebenso ein Skript, das `copier update` von Hand unter Windows als neue Datei hinzufügt. Der Blueprint-Bot aktualisiert unter Linux, wo der Modus mitkommt.

**Was zu tun ist:** Halte die Dateien auf einem Branch als ausführbar fest und merge das mit einem Pull Request, auf jeder Plattform, etwa für den Hook und die Skripte des Blueprints:

```sh
git fetch origin main
git switch --force-create executable-scripts FETCH_HEAD
chmod +x .githooks/pre-push .devcontainer/setup.sh .github/blueprint.py .github/*.sh scripts/*.sh
git update-index --chmod=+x .githooks/pre-push .devcontainer/setup.sh .github/blueprint.py .github/*.sh scripts/*.sh
git commit --signoff --message 'chore: make the hook and the scripts executable'
git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push --set-upstream origin HEAD
gh pr create --fill
```

`chmod +x` macht die Dateien auf der Platte ausführbar, unter Linux, macOS und im Dev-Container, und `git update-index --chmod=+x` sie im Commit, auch unter Windows. Die Regeln von `main` verlangen eine Signatur auf jedem Commit: Schalte `commit.gpgsign` ein oder ergänze `--gpg-sign` beim Commit, mit einem Schlüssel, wie ihn [Ein Commit hat keine verifizierte Signatur](#ein-commit-hat-keine-verifizierte-signatur) einrichtet, und die Prüfung *signed commits* nennt einen Commit ohne Signatur und wie du ihn neu signierst. Ein Container hat außerdem `app/entrypoint.sh`. `git ls-files --stage .githooks scripts` zeigt den Modus jeder Datei, `100755` für eine ausführbare. In Git Bash unter Windows nennt die Zeile mit `.github/*.sh scripts/*.sh` jedes Skript.

## Ein Update des Blueprints hat Konflikte

**Was du siehst:** Der Pull Request des Blueprint-Bots vom Branch `blueprint/update` hat das Label `merge-conflict`, und sein Auto-Merge ist aus. Seine Beschreibung enthält eine Checkliste der Dateien, die zu lösen sind.

**Warum:** Das Repository hat Zeilen einer Datei des Blueprints geändert, die auch das neue Release ändert. `copier update` führt beides Zeile für Zeile zusammen und hinterlässt Konfliktmarker (`<<<<<<<`, `=======`, `>>>>>>>`), wo es das nicht kann. Ein Konflikt nur um die Version eines Pins, etwa einer Action, die das eigene Renovate des Repositorys über das Release hinaus bewegt hat, landet nicht hier: Der Bot behält selbst die höhere Version ([Entscheidung 1430](decisions/1430-the-blueprint-bot-keeps-the-higher-version-of-a-pin-that-conflicts.md), englisch). Ein Pin, der ein Konflikt bleibt, nennt auf beiden Seiten dieselbe Version an zwei Commits, oder Git hat ihn mit einer anderen Änderung zusammengefasst, die weniger als drei Zeilen entfernt liegt; behalte die Seite, deren Commit du vertraust, oder die höhere Version und die Zeilen um sie herum, wie das Repository sie braucht.

**Was zu tun ist:** Löse die Marker auf dem Branch des Pull Requests und pushe:

```sh
git fetch origin && git switch blueprint/update
# Jede Datei der Checkliste bearbeiten: behalten, was das Repository von beiden Seiten braucht.
bash scripts/check.sh   # scheitert an einem Konfliktmarker, der übrig ist
git commit -s -am "Resolve the conflicts of the blueprint update"
git push
```

Sobald du auf seinen Branch committest, überlässt der Bot dir den Branch: Ist ein neueres Release da, sagt er es in einem Kommentar, und nachdem du den Pull Request gemergt oder geschlossen hast, bringt sein nächster Lauf den Rest. Um neu anzufangen oder die Konflikte erst auf deinem Rechner zu sehen, führe das Update mit demselben Copier wie der Bot aus, dessen Version und Hashes `.github/copier-requirements.txt` festlegt. Lege seine virtuelle Umgebung außerhalb des Checkouts an und starte von einem aktuellen `main` auf einem eigenen Branch: Copier bricht mit *Destination repository is dirty* ab, solange der Arbeitsbaum eine Änderung oder eine Datei enthält, die Git nicht ignoriert, und auf `blueprint/update` nennen die Antworten schon das neue Release.

```sh
python3 -m venv ~/.venvs/copier
~/.venvs/copier/bin/pip install --require-hashes -r .github/copier-requirements.txt
git switch main && git pull
git status --short   # muss leer bleiben: committe oder stashe, was es zeigt
git switch -c blueprint/local
~/.venvs/copier/bin/copier update --defaults --conflict inline
```

Unter Windows legst du die Umgebung mit `py -3 -m venv %USERPROFILE%\.venvs\copier` an und startest ihre Programme aus `%USERPROFILE%\.venvs\copier\Scripts\` statt aus `~/.venvs/copier/bin/`.

`--defaults` nimmt die Antworten aus `.copier-answers.yml`, und `--conflict inline` schreibt die Marker wie der Bot in die Dateien, statt Dateien mit abgelehnten Änderungen daneben. Copier schreibt jede Datei des Projekts neu, die fehlt, etwa die des Beispiels, die du gelöscht hast: Lösche sie vor dem Commit wieder, wie es der Bot tut. Eine Änderung, die ein Projekt in einer Datei des Blueprints behält, hat bei jedem Update, das dieselben Zeilen berührt, wieder Konflikte; verlege sie in eine Datei des Projekts, wo es eine gibt, wie die [Fragen und Antworten](faq.md#welche-dateien-darf-ein-projekt-ändern) zeigen.

## Eine Pflichtprüfung berichtet nie

**Was du siehst:** Ein Pull Request wartet auf eine Prüfung mit *Expected — Waiting for status to be reported*, und kein Lauf von ihr startet oder endet.

**Warum, und was zu tun ist:**

- **Ein Update hat eine Pflichtprüfung umbenannt.** Das Ruleset *Protect main* verlangt noch den alten Namen, den kein Workflow mehr meldet. Checke den Branch des Pull Requests aus und führe dort `python3 .github/blueprint.py settings apply` aus, gleich bevor du ihn mergst, damit das Ruleset die neuen Namen verlangt; der Settings-Bot wendet dasselbe nach dem Merge an.
- **Der Workflow ist nicht gestartet.** Sein Lauf unter *Actions* zeigt einen *startup failure*, wenn er eine Action nutzt, die in der Liste der erlaubten Actions fehlt. Die Prüfung *lint* des Pull Requests nennt jede schon, und ebenso `python3 .github/blueprint.py settings check`; trage ihr Muster für einen Workflow des Projekts in `[actions.selected]` von `.github/repository.project.toml` ein und wende die Einstellungen an. Ein Schritt mit `uses: docker://…` scheitert genauso, weil GitHub das Image als Action zählt, die kein Muster erlaubt: Starte es stattdessen in einem `run:`-Schritt mit dem `docker run --rm`, das die Prüfung nennt.
- **Der Pull Request kommt von einem Token, das keinen Workflow startet,** etwa dem Token eines Jobs: siehe [Der Release-Pull-Request hat keine Prüfungen](#der-release-pull-request-hat-keine-prüfungen).
- **Der Pull Request kommt aus dem Fork eines externen Beitragenden:** Seine Workflows warten auf einen Maintainer, der sie mit *Approve and run* am Pull Request startet. Der Branch-Bot startet sie selbst nur für einen Stand, den er auf Commits gemacht hat, die ein Maintainer freigegeben hat; die Zusammenfassung seines Laufs unter *Actions*, im Workflow *Update branches*, sagt, worauf ein solcher Pull Request wartet. Hat `main` einen Workflow geändert, seit der Branch des Forks abzweigte, verweigert GitHub dem Bot das Update, und sein Kommentar am Pull Request bittet einen Maintainer, *Update branch* zu drücken oder `gh pr update-branch <Nummer>` auszuführen.
- **Ein klassischer Branch-Schutz von `main`** aus der Zeit vor dem Blueprint verlangt noch die alten Namen der Prüfungen oder eine Freigabe, die kein Bot gibt. Die Rulesets zeigen ihn nicht, aber `python3 .github/blueprint.py settings check` und die Checkliste nennen ihn, mit dem, was er verlangt, und wie er geht: `gh api --method DELETE repos/OWNER/NAME/branches/main/protection` oder *Settings → Branches* auf GitHub. Die Einstellungen entfernen ihn nie selbst, da eine Person ihn mit Absicht gesetzt haben kann; die Rulesets schützen `main` auch ohne ihn.
- **Eine Prüfung allein dieses Projekts,** die `.github/repository.project.toml` verlangt, läuft in einem Workflow mit Pfadfilter, sodass ein Pull Request, der andere Dateien ändert, sie nie startet. Eine Pflichtprüfung läuft in jedem Pull Request: Entferne den Filter, oder lass den Job in seinen Schritten entscheiden, was er überspringt, damit er trotzdem Erfolg meldet.

## Die Einstellungen ohne Administratorrechte anwenden

**Was du siehst:** `python3 .github/blueprint.py settings apply` endet mit Zeilen wie *the rulesets could not be applied: … the token may lack the permission Administration (read and write)*.

**Warum:** Die meisten Einstellungen als Code, etwa die Rulesets, die Sicherheit und die Berechtigungen von Actions, brauchen einen Administrator des Repositorys. `blueprint.py` nutzt das Konto, mit dem `gh auth login` angemeldet ist, und wendet jeden Teil an, den GitHub annimmt; jeden Teil, den GitHub abgelehnt hat, nennt es mit der Berechtigung, die er braucht.

**Was zu tun ist:**

- **Lass den Settings-Bot sie anwenden:** Er läuft als die Release-App, die die Berechtigung *Administration* hat, nach jeder Änderung der Einstellungen als Code auf `main`, jede Woche und auf Wunsch unter *Actions → Settings → Run workflow*. Ändere `.github/repository.project.toml` in einem Pull Request, und die Einstellungen folgen seinem Merge.
- **Bitte einen Administrator,** `settings apply` einmal auszuführen, für ein neues Repository, dessen Release-App noch nicht eingerichtet ist.
- **Sieh nach, was abweicht,** mit `python3 .github/blueprint.py settings check`, das nichts ändert; manche Teile, etwa wer ein Ruleset umgehen darf, sieht nur ein Administrator.

## Der Settings-Bot scheitert an seinem Token

**Was du siehst:** Der Settings-Workflow scheitert am Schritt *Create a token of the release app*, und seine Zusammenfassung sagt *The release app refused the token of the settings bot*.

**Warum:** Der Settings-Bot bittet die Release-App um ein Token mit nur den Berechtigungen, die `settings apply` braucht: *Administration*, *Issues*, *Pages* und *Variables* (Lesen und Schreiben) sowie *Actions*, *Contents* und *Environments* (Lesen). GitHub verweigert das ganze Token, wenn der App eine davon fehlt, wie einer App, die registriert wurde, bevor der Bot darum bat, oder ohne *Variables*, das der Link der Checkliste nicht ausfüllen kann. Keine Einstellung hat sich geändert.

**Was zu tun ist:**

- **Erteile die fehlenden Berechtigungen** auf der Einstellungsseite der App, unter *Permissions & events*; das Log des Schritts nennt die Antwort von GitHub.
- **Nimm sie auf der Installation an:** GitHub bittet den Eigentümer jeder Installation, neue Berechtigungen anzunehmen, unter *Settings → Applications → Installed GitHub Apps*.
- **Starte den Workflow erneut** unter *Actions → Settings → Run workflow*.

## Die Einstellungen nennen einen Schalter, den GitHub nicht umsetzt

**Was du siehst:** Die Zusammenfassung des Settings-Workflows oder `python3 .github/blueprint.py settings apply` endet mit *GitHub doesn't do this for the repository, which fails nothing*, und darunter steht ein Schalter wie `security.secret_scanning_non_provider_patterns` mit der Zeile, mit der nicht mehr danach gefragt wird.

**Warum:** Manche Schalter der Sicherheit bietet GitHub nur mit manchen Plänen an, etwa die allgemeinen Muster des Secret Scannings, die private Schlüssel, Verbindungszeichenfolgen und Passwörter finden, die kein Anbieter ausgestellt hat. Auf einem Repository eines Benutzers nimmt GitHub das Einschalten an und lässt sie trotzdem aus, oder es lässt sie in seiner Antwort weg. Der Settings-Bot fragt in jedem Lauf wieder, damit ein Repository, dessen Plan den Schalter bekommt, ihn auch bekommt, und nennt, was GitHub gelassen hat, wie es war, ohne den Lauf fehlschlagen zu lassen ([Entscheidung 0055](decisions/0055-what-github-does-not-do-for-a-repository-fails-no-settings-run.md)).

**Was zu tun ist:**

- **Nichts,** wenn das Repository den Schalter bekommen soll, sobald sein Plan ihn hat: Der Hinweis bleibt in der Zusammenfassung jedes Laufs und lässt nichts fehlschlagen.
- **Frag nicht mehr danach** mit der Zeile, die der Hinweis nennt, etwa `secret_scanning_non_provider_patterns = false` unter `[security]` in `.github/repository.project.toml`, in einem Pull Request; mit seinem Merge endet der Hinweis.
- **Rechne damit, dass `settings check` ihn als Abweichung nennt:** Es schreibt nichts, und nur ein Schreiben zeigt, was GitHub behält.

## Der Release-Pull-Request hat keine Prüfungen

**Wenn alles in Ordnung ist:** Der Pull Request zeigt die Zeile *checks of the release*, die sagt, dass sie einmal laufen, vor dem Merge. Schalte Auto-Merge an, und sie starten binnen Minuten, siehe [Die Prüfungen laufen einmal, vor dem Merge](features/releases.md#die-prüfungen-laufen-einmal-vor-dem-merge).

**Was du siehst:** Es kommt kein Pull Request `chore: release x.y.z`, obwohl eine Funktion oder eine Korrektur gemergt ist, und die Zusammenfassung des Release-Workflows sagt *The release bot needs the release app of the owner*. In einem Repository, das seinen Release-Pull-Request schon vorher hatte, zeigt er keine Prüfungen und keine solche Zeile.

**Warum:** Nur die Release-App darf den Release-Pull-Request so öffnen, dass seine Prüfungen starten, und einen Release-Tag anlegen und signieren. Bis die App verbunden ist, sagt der Release-Workflow das in einer Warnung und besteht, und nichts geht verloren: Der erste Release-Pull-Request nimmt alles auf, was bis dahin gemergt ist.

**Was zu tun ist:**

1. Führe `python3 .github/blueprint.py app register` aus, wie die Seite [Dein eigenes Konto](own-account.md#3-die-release-app-registrieren) zeigt. Der Befehl registriert die Release-App, setzt ihren privaten Schlüssel und öffnet den Pull Request, der sie nennt; für eine App, die es schon gibt, tut das `app connect --key-file FILE`. Die Variable [`RELEASE_AUTOMATION_CLIENT_ID`](reference/variables.md#release_automation_client_id) nennt sie dann, und das Secret [`RELEASE_AUTOMATION_PRIVATE_KEY`](reference/variables.md#release_automation_private_key) des Environments `release` hält den Schlüssel.
2. Installiere die App im Repository und merge den Pull Request.
3. Starte den Release-Workflow unter *Actions → Release → Run workflow*, oder merge den nächsten Pull Request. Er öffnet oder aktualisiert den Release-Pull-Request als die App, und seine Prüfungen starten, sobald das Release kurz vor dem Merge steht.

Scheitert das Token der App, etwa bei einer App, die im Repository nicht installiert ist, oder einem Schlüssel, der nicht zu ihr gehört, scheitert der Schritt, der das Token anfordert, und der Bot-Health-Bot hält ein Issue offen, bis ein Lauf besteht. Ein anderer Pull Request, dessen Prüfungen nicht gestartet sind, startet sie, wenn eine Person ihn schließt und wieder öffnet; der Release-Pull-Request startet sie mit Auto-Merge.

## app register geht nicht weiter

**Was du siehst:** `python3 .github/blueprint.py app register` wartet bei *confirm the page at* oder endet mit *GitHub didn't come back*, *The page was cancelled* oder *Refused an answer whose state doesn't belong to this run*.

**Warum:** Der Befehl wartet darauf, dass GitHub zu einem Server auf einem freien Port von `127.0.0.1` zurückkommt, den nur dieser Rechner erreicht, und das höchstens zehn Minuten lang. Vorher setzt er nichts. GitHub schickt den Browser erst zurück, wenn du auf *Create GitHub App* drückst, und das Formular trägt einen zufälligen State, deshalb wird eine Antwort ohne ihn abgewiesen, und das Warten geht weiter.

**Was zu tun ist:**

- **Die Seite hat sich nicht geöffnet:** Öffne die Adresse, die der Befehl ausgegeben hat, in einem Browser auf demselben Rechner. Für einen Browser auf einem anderen Rechner starte ihn mit `--no-browser` und leite den Port weiter.
- **GitHub zeigt ein Formular ohne Name und Berechtigungen:** Das Manifest hat eine Anmeldung auf dem Weg vielleicht nicht überstanden. Melde dich zuerst bei GitHub an und starte den Befehl dann erneut.
- **Der Name ist vergeben:** Ändere ihn auf der Seite von GitHub; der Befehl nimmt den Namen, den GitHub vergeben hat.
- **Er sagt, dass GitHub die App auf einem anderen Konto angelegt hat:** Der Browser war als jemand anderes als der Eigentümer angemeldet, und eine private App lässt sich nur auf dem Konto installieren, dem sie gehört. Lösche diese App unter der Adresse, die der Befehl nennt, melde dich als Eigentümer an und starte ihn erneut.
- **GitHub hat den privaten Schlüssel abgewiesen:** Die App gibt es, und keine Datei hält ihren Schlüssel. Erzeuge auf der Einstellungsseite der App einen neuen Schlüssel und führe den Befehl `app connect` aus, den der Fehler zeigt.
- **Ein Schritt des Pull Requests ist gescheitert:** Der private Schlüssel ist gesetzt, und der Fehler listet die Befehle, die übrig sind, beginnend mit dem gescheiterten. Behebe seine Ursache und führe sie aus.

## Ein Bot sagt, dass er die Release-App braucht

**Was du siehst:** Ein Lauf eines Bots, etwa Settings, der Blueprint-Bot, der Branch-Bot oder der Fix-Bot, zeigt die Annotation *This repository names no release app in the variable RELEASE_AUTOMATION_CLIENT_ID* oder *has no private key of its release app*, und seine Zusammenfassung beginnt mit *… needs the release app of the owner*.

**Warum:** Jeder Bot, der als Release-App handelt, prüft die App, bevor er nach ihrem Token fragt, in seinem Schritt *Check that the release app is set up*, und nennt, was fehlt, statt am Token mit einem Fehler zu scheitern, der nichts über die Ursache sagt. Ein Bot, dessen Arbeit die der App ist, schlägt fehl: der Blueprint-Bot, der Settings-Bot in seinem wöchentlichen Lauf, der Upstream-Bot einer Nextcloud-App, Renovate in einem Workflow des Repositorys und das Rollout. Ein Bot, der einem Pull Request nur weiterhilft, warnt und macht ohne das Token weiter: der Fix-Bot, der Branch-Bot, der Diagramm- und der Screenshot-Bot, das Mergen der Updates von Dependabot und der Release-Bot, der bis dahin keinen Release-Pull-Request öffnet. Auch der Settings-Bot warnt nach einem Push nur, damit der erste Push eines neuen Repositorys grün ist.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/the-check-of-the-release-app.de.dark.svg">
  <img src="images/diagrams/the-check-of-the-release-app.de.svg" alt="Die Prüfung der Release-App: Bevor ein Bot nach einem Token der Release-App fragt, prüft er, dass das Repository die App in der Variablen RELEASE_AUTOMATION_CLIENT_ID nennt und ihren privaten Schlüssel im Environment release hat. Mit beidem fragt er nach dem Token und tut seine Arbeit. Fehlt eines, sagt er in einer Annotation und in seiner Zusammenfassung, was fehlt und dass die Checkliste es einrichtet. Ein Bot, dessen Arbeit die der App ist, wie der Blueprint-Bot, der Settings-Bot oder Renovate, schlägt dann fehl; einer, der einem Pull Request nur weiterhilft, wie der Fix-Bot oder der Branch-Bot, warnt und macht ohne das Token weiter.">
</picture>

**Was zu tun ist:** Führe `python3 .github/blueprint.py app register` aus, wie die Seite [Dein eigenes Konto](own-account.md#3-die-release-app-registrieren) zeigt, oder `app connect --key-file FILE` für eine App, die es schon gibt. Das setzt das Secret [`RELEASE_AUTOMATION_PRIVATE_KEY`](reference/variables.md#release_automation_private_key) des Environments `release` und öffnet den Pull Request, der die App in der Variable [`RELEASE_AUTOMATION_CLIENT_ID`](reference/variables.md#release_automation_client_id) nennt. Installiere die App im Repository und merge den Pull Request; `python3 .github/blueprint.py checklist` zeigt, was übrig ist. Der nächste Lauf jedes Bots tut seine Arbeit.

## Renovate öffnet keine Updates

**Was du siehst:** kein Pull Request von Renovate, und die Checkliste hakt Renovate nicht ab.

**Warum:** Die Regeln können ein Update mit Absicht zurückhalten, und nichts listet auf, was wartet ([Entscheidung 0057](decisions/0057-renovate-keeps-no-dependency-dashboard.md), englisch):

- **Ein Update** kommt eine Woche nach seinem Release, an einem Montag.
- **Die Behebung einer Schwachstelle** kommt sofort in einem Paket, das ein Manifest wie `package.json` nennt. In einem indirekten kommt sie mit der wöchentlichen Auffrischung der Lock-Dateien, ein bis zwei Wochen nach ihrem Release ([Entscheidung 1286](decisions/1286-the-fix-of-an-indirect-package-keeps-the-week-of-the-refresh.md), englisch).
- **Ein Image, für das seine Registry kein Datum seines Releases nennt,** etwa eines von ghcr.io, kommt beim nächsten Lauf am Montag ohne die Woche ([Entscheidung 0148](decisions/0148-an-image-without-a-date-comes-without-a-release-age-and-its-new-digest-in-a-branch-of-its-own.md), englisch). Der neue Digest eines bleibenden Tags kommt in einem eigenen Pull Request, *update the digests of …*.

**Was zu tun ist:** Ist ein Update fällig und fehlt trotzdem, hängt es davon ab, wer Renovate ausführt, nach der Antwort [`renovate_runner`](reference/questions.md#renovate_runner):

- **`self`, ein Workflow des Repositorys:** `.github/workflows/renovate.yml` läuft als die Release-App; ein Lauf ohne die App sagt in seiner Zusammenfassung, was fehlt. *Actions → Renovate → Run workflow* startet sofort einen, und ein Pull Request, der die Regeln oder eine Lock-Datei ändert, zeigt, ob Renovate sie noch annimmt und liest.
- **`mend`, die Mend-Renovate-App:** Installiere die [Mend-Renovate-App](https://github.com/apps/renovate) im Repository; sie kommt bei jedem Push.
- **`hub`, der Renovate-Workflow des Blueprints,** für die Repositorys des Eigentümers des Blueprints: Die Release-App muss im Repository installiert sein, das eine `.github/renovate.json5` braucht.

Wo ein Renovate-Workflow läuft, hält der Bot-Health-Bot ein Issue mit den Warnungen und Fehlern von Renovate offen.

## Renovate lässt einen Branch in Ruhe

**Was du siehst:** Ein Pull Request von Renovate fällt hinter `main` zurück oder bleibt auf einer alten Version, und ein Kommentar von Renovate, *Edited/Blocked Notification*, sagt, dass es den Pull Request nicht rebast, weil es den Autor des letzten Commits nicht erkennt.

**Warum:** Renovate rebast einen Branch nur, solange jeder Commit darauf als sein eigener gilt, und hält jeden anderen für Arbeit, die es nicht überschreiben darf. Die Bots des Repositorys gelten nicht als jemand anderes: Sie committen als die Release-App, und das ist die Adresse, unter der Renovate in einem Renovate-Workflow läuft und die die Regeln des Blueprints für die Mend-Renovate-App nennen ([Entscheidung 0104](decisions/0104-renovate-takes-the-commits-of-the-release-app-for-its-own.md)). Eine Person gilt als jemand anderes, auch mit *Update branch* auf der Seite des Pull Requests oder `gh pr update-branch`: GitHub macht diesen Merge in ihrem Namen, und Renovate kann ihn nicht von einer Bearbeitung unterscheiden.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/when-renovate-leaves-a-branch-alone.de.dark.svg">
  <img src="images/diagrams/when-renovate-leaves-a-branch-alone.de.svg" alt="Wann Renovate einen Branch in Ruhe lässt: Renovate vergleicht Autor und Committer jedes Commits auf seinem Branch mit seiner eigenen Adresse und seiner Regel gitIgnoredAuthors. Bei einem Commit von Renovate rebast es weiter, ebenso bei einem des Fix-Bots, des Branch-Bots oder eines anderen Bots, die als Release-App committen: Wo Renovate als Release-App läuft, ist das seine eigene Adresse, und für die Mend-Renovate-App nennen sie die Regeln des Blueprints. Ein Commit von jemand anderem, auch ein Merge, den eine Person mit Update branch startet, zählt als Bearbeitung, und Renovate lässt den Branch in Ruhe, bis eine Person das Kästchen im Pull Request ankreuzt, was den Branch ohne diesen Commit neu baut.">
</picture>

**Was zu tun ist:** Nichts, wo die Commits, die nicht von Renovate sind, Merges von `main` oder Commits von Bots sind: Der nächtliche Blick des Bot-Health-Bots kreuzt in der Beschreibung des Pull Requests das Kästchen *If you want to rebase/retry this PR, check this box* an, und Renovate baut den Branch in seinem nächsten Lauf neu ([Entscheidung 0144](decisions/0144-the-bot-health-bot-brings-back-a-pull-request-of-renovate-that-a-merge-by-hand-parked.md)). Wo eine Person etwas auf dem Branch geändert hat, nennt der Blick den Pull Request stattdessen im Issue *Renovate leaves pull requests alone*: Verschiebe alles, was bleiben muss, in einen eigenen Pull Request und kreuze dann das Kästchen selbst an, denn der neue Branch verwirft den Commit der Person. Um einen Branch von Renovate auf den Stand von `main` zu bringen, überlass das Renovate und dem Branch-Bot statt *Update branch*.

## OSV-Scanner meldet eine Version, die ein anderes Paket festlegt

**Was du siehst:** Die Prüfung *osv-scanner* scheitert, und Code Scanning hat offene Alerts von OSV-Scanner für eine Lock-Datei, deren Abhängigkeit kein Update bewegen kann, sodass auch der Findings-Workflow auf `main` scheitert. Renovate öffnet keinen Pull Request für sie, und das Issue *Renovate logs problems* nennt `Detected empty commit - aborting git push` für einen Branch wie `renovate/pypi-pillow-vulnerability`. Home Assistant zum Beispiel legt das Pillow und das uv fest, die die Tests einer Integration installieren.

**Warum:** Das Paket, das die Version festlegt, etwa das Test-Plugin von Home Assistant, hält sie bis zu seinem nächsten Release, also bleibt die Lock-Datei, wie sie ist: Renovates Behebung der Schwachstelle ist ein leerer Commit, in jedem Lauf.

**Was zu tun ist:** Akzeptiere jedes Advisory dieser Version in der `osv-scanner.toml` neben der Lock-Datei, mit dem Grund und dem Datum, an dem eine Person wieder hinsieht, als Eintrag von `[[PackageOverrides]]`; OSV-Scanner liest die Datei im Ordner jeder Lock-Datei. Eine neue Home-Assistant-Integration hat die Einträge für ihre Testwerkzeuge schon.

```toml
[[PackageOverrides]]
name = "pillow"
version = "12.3.0"
ecosystem = "PyPI"
vulnerability.ignore = true
effectiveUntil = 2026-11-22
reason = "Home Assistant pins Pillow 12.3.0 for the tests; its next release moves it."
```

Dann lass `blueprint.py` die Regel von Renovate dafür schreiben, und committe beide Dateien:

```sh
python3 .github/blueprint.py advisories --fix
```

`.github/renovate-accepted.json5` hat dann eine Regel für jede solche Version, die `.github/renovate-blueprint.json5` einbindet: Renovate macht kein Update dieser Version in den Lock-Dateien dieses Ordners, die nur das Paket bewegt, das sie festlegt ([Entscheidung 0059](decisions/0059-accept-a-pinned-version-and-tell-renovate.md), englisch).

- **Die Prüfung:** Der Schritt *Accepted advisories* von `scripts/check.sh` scheitert, solange die Regeln und die `osv-scanner.toml`-Dateien sich widersprechen, und wenn OSV-Scanner eine Datei nicht verwenden kann: Er ignoriert eine ganze Datei mit einem Schlüssel, den er nicht kennt.
- **Das Ende:** Nach `effectiveUntil` meldet OSV-Scanner die Advisories wieder. Sobald das Paket, das die Version festlegt, sie bewegt, lösche den Eintrag.
- **Die Warnung davor:** Zwei Wochen vor dem Datum öffnet der Job *dependabot alerts* des Release-Workflows das Issue *An acceptance of advisories in osv-scanner.toml ends soon*, das die Datei, das Paket, die Version und das Datum nennt, auch die eines `ignoreUntil` von `[[IgnoredVulns]]`. Übernimm das Update, das die Version bewegt, oder sieh dir die Advisories noch einmal an und verschiebe das Datum mit einem Grund, der noch gilt. Das Issue schließt sich von selbst, sobald keine Akzeptanz innerhalb von zwei Wochen endet.
- **Ein Advisory, das das Projekt nicht betrifft,** in einer Version, die ein Update bewegen könnte, gehört allein in `[[IgnoredVulns]]`, mit seiner `id` und dem Grund. Das OpenVEX-Dokument jedes Releases nennt die der `osv-scanner.toml` im Wurzelordner.

Auch Dependabot liest die `osv-scanner.toml` nicht. Nach dem Merge und jeden Tag schließt der Job *dependabot alerts* des Release-Workflows jeden Dependabot-Alert, den ein Eintrag abdeckt, als tolerierbares Risiko mit einem Kommentar, der mit *Accepted in* beginnt und die Datei, das Ende und den Grund nennt; ein Eintrag in `[[IgnoredVulns]]` schließt die Alerts seines Advisorys, sobald er `ignoreUntil` und `reason` hat. Er öffnet sie wieder, sobald das Datum vorbei ist, der Eintrag fehlt oder ein Update die Version bewegt hat. Schlägt der Job fehl, weil GitHub das Token verweigert, fehlt der App die Berechtigung *Dependabot alerts* (Read and write), wie [dein eigenes Konto](own-account.md#8-die-settings-app-optional) zeigt ([Entscheidung 0086](decisions/0086-accepted-advisories-close-their-dependabot-alerts.md), englisch). Was er tun würde, zeigt:

```sh
python3 .github/blueprint.py advisories --dependabot --dry-run
```

## Renovate überspringt eine Lock-Datei

**Was du siehst:** Eine Lock-Datei wie `requirements-test.txt` bekommt kein Update, auch keins, das eine Schwachstelle behebt, und das Issue *Renovate logs problems* nennt `pip-compile error` für das Repository. Der Schritt *Lock files* von `scripts/check.sh` scheitert und nennt die Datei und das, woran Renovate hängen bleibt, etwa `--python-version without = before its value`.

**Warum:** Renovate kompiliert jede Lock-Datei von pip-compile neu, mit dem Befehl in ihrem Kopf, der Zeile, die `pip-compile` oder `uv pip compile` darüber geschrieben hat. Es liest nur die Optionen, die es kennt, die mit einem Wert nur mit einem `=` davor, und überspringt eine Datei, deren Befehl es nicht lesen kann, in jedem Lauf und mit nicht mehr als einer Warnung in seinem Log. `uv pip compile --python-version 3.12` schreibt den Kopf genau so, ohne das `=`, also liest Renovate `3.12` als eine weitere Datei zum Kompilieren.

**Was zu tun ist:** Lass `blueprint.py` das `=` zwischen jede Option und ihren Wert setzen, und committe die Lock-Datei:

```sh
python3 .github/blueprint.py locks --fix
```

Der Kopf lautet dann `uv pip compile --generate-hashes --python-version=3.12 --output-file=requirements-test.txt requirements-test.in`, und Renovate behält ihn so, wenn es die Datei kompiliert. Eine Option, die Renovate nicht kennt, etwa `--python-platform`, `--no-header`, eine andere Ausgabedatei oder eine Quelldatei, die es nicht gibt, braucht eine Person: Kompiliere die Datei in ihrem Ordner neu, mit den Optionen, die Renovate kennt, wie im Beispiel. In einem Pull Request eines Branches des Repositorys führt der Fix-Bot `locks --fix` selbst aus.

Eine `requirements*.txt`, die keine Lock-Datei ist, etwa `docs/requirements.txt` für Read the Docs, braucht keinen Befehl im Kopf: Trage sie in `ignorePaths` von `.github/renovate.json5` ein, etwa `ignorePaths: ["docs/requirements.txt"]`, dann lassen Renovate und der Schritt *Lock files* sie beide aus. Ein Name, auf den das Muster `requirements*.txt` nicht passt, tut dasselbe.

## Kein Commit des Diagramm-Bots kommt

**Was du siehst:** Die Prüfung *diagrams* eines Pull Requests scheitert mit *Diagrams that not every reader sees* und sagt, dass der Diagramm-Bot die Dateien auf den Branch committet, aber eine Weile kommt kein Commit *docs: draw the diagrams anew*.

**Warum:** Der Bot läuft im Job *commit the diagrams* des Workflows After the checks, der startet, wenn die Prüfung *diagrams* gescheitert ist, und dann wie jeder Job auf einen Runner wartet. Hat Actions eine Warteschlange, etwa wenn die Jobs aller Repositorys eines Kontos zugleich laufen, kann das viele Minuten dauern. Ein Push in der Zwischenzeit bringt den Branch weiter, und der Bot lässt ihn dann in Ruhe: Die Prüfungen des neuen Stands zeichnen die Diagramme noch einmal. Wo der Bot nicht committen kann, sagt er es in einem Kommentar am Pull Request: wenn sein Lauf scheitert, oder wenn das Repository die Release-App in [`RELEASE_AUTOMATION_CLIENT_ID`](reference/variables.md#release_automation_client_id) nennt, aber ihren privaten Schlüssel nicht in der Umgebung `release` hat. Ohne die Release-App und in einem Pull Request aus einem Fork sagt schon die Prüfung, dass kein Bot committet.

**Was zu tun ist:** Warte auf den Lauf von After the checks, dessen Job *commit the diagrams* in seiner Zusammenfassung sagt, was er getan hat. Oder nimm die Dateien gleich aus dem Artefakt `diagrams` der Prüfung, oder zeichne sie mit Docker, und committe, was sich ändert:

```sh
bash scripts/diagrams.sh --extract
```

Nach einem Kommentar, dass der Bot nicht committen konnte, nennt die Zusammenfassung seines Laufs, was fehlt, und [Ein Bot sagt, dass er die Release-App braucht](#ein-bot-sagt-dass-er-die-release-app-braucht), wie du es einrichtest.

## Die GitHub-App zeigt kein Diagramm eines privaten Repositorys

**Was du siehst:** In der GitHub-App auf dem Handy hat die README eines privaten Repositorys ein kaputtes Bild, wo ein Diagramm hingehört. Auf github.com zeigt dieselbe Seite es, und in einem öffentlichen Repository zeigt es auch die App.

**Warum:** Der Blueprint zeigt ein Diagramm mit einem `<picture>`, dessen `srcset` das Bild für das dunkle Design mit einem Pfad des Repositorys nennt. In einem privaten Repository braucht ein Bild die Rechte des Lesers. Einfache Bilder in Markdown zeigte die App dort, jedes `<picture>` blieb kaputt, so gesehen auf einem iPhone im dunklen Design im Januar 2027. GitHub gibt der App beide Pfade so, wie sie in der Datei stehen. Was die App daraus macht, ist also ihre Sache, und keine Einstellung des Repositorys ändert es.

**Was zu tun ist:** Zeige nur das helle Bild, das eine weiße Karte hat und in beiden Designs lesbar ist, als einfaches Markdown statt des `<picture>`:

```markdown
![Der Titel des Diagramms: seine Beschreibung](docs/images/diagrams/<name>.svg)
```

`scripts/diagrams.sh`, die Prüfung *diagrams* und der Diagramm-Bot zeichnen es weiter, denn sie finden es an seinem Pfad. Den `alt`-Text schreiben sie nur in ein `<picture>`, ändere diesen Text also mit dem Diagramm. Die einfachen Bilder, die die App zeigte, waren WebP; bleibt auch ein SVG kaputt, zeige eines als WebP oder PNG. Sobald das Repository öffentlich ist, funktioniert das `<picture>` überall.

## Der Titel eines Pull Requests hat sich geändert, oder eine Datei ist in changelog.d aufgetaucht

**Was du siehst:** Die Timeline des Pull Requests zeigt, dass die Release-App seinen Titel geändert hat, oder ein Commit *docs: draft the entry of the changelog from the title* hat eine Datei in `changelog.d/` hinzugefügt.

**Warum:** Die Prüfung des Titels ist gescheitert, und der Fix-Bot hat behoben, was er aus dem Titel beheben konnte: seine Form, wenn der Titel seinen Typ selbst nennt, und einen Entwurf des Eintrags, den ein `feat`, `fix` oder `perf` braucht. Siehe [den Fix-Bot](features/self-healing.de.md#pull-requests-reparieren-sich-selbst) und [Entscheidung 0110](decisions/0110-the-fix-bot-corrects-the-form-of-a-title-and-drafts-one-entry.md).

**Was zu tun ist:** Hole den Branch, bevor du wieder pushst, lies den Entwurf und sage an seiner Stelle, was sich für die Nutzer ändert. Um den Bot von einem Pull Request fernzuhalten, gib ihm das Label `no-bot-fixes`. Ein Entwurf, den du löschst, bleibt gelöscht: Die Prüfung verlangt dann wieder einen Eintrag und erklärt, wie du ihn schreibst.

## Die Auffrischung der Lock-Dateien wartet

**Was du siehst:** Ein Pull Request der wöchentlichen Auffrischung von Renovate, etwa `chore(deps): lock file maintenance` oder `chore(deps): refresh pip-compile outputs`, mergt sich nicht: Die Prüfung dependency-review scheitert an ihrem Schritt *Check the age of what the refresh of the lock files brings*, der jede Version nennt, die jünger als eine Woche ist, oder jede Version von `main`, die die Auffrischung zurücknimmt, oder ein Branch der Auffrischung beginnt mit `renovate/review-`.

**Warum:** Die Auffrischung mergt sich nur aus Versionen selbst, die mindestens eine Woche alt sind, so wie jedes andere Update eine Woche nach seinem Release wartet ([Entscheidung 0137](decisions/0137-the-refresh-of-the-lock-files-merges-by-itself-from-versions-a-week-old.md), englisch). Bei den Lock-Dateien von npm und pip-compile hält sich `python3 .github/blueprint.py locks --refresh` nach Renovate daran und lässt eine Version von `main`, die jünger als die Woche ist, wie sie ist. Die Auffrischung wartet, wenn:

- **Sie eine jüngere Version bringt.** Das Projekt verlangt nach einer, etwa nach der Behebung einer Schwachstelle der letzten Tage in `package.json`, oder das Kompilieren von `locks --refresh` ist gescheitert, was der Pull Request als Artefakt-Fehler von Renovate zeigt.
- **Sie eine junge Version von `main` zurücknimmt,** etwa die Behebung einer Schwachstelle, weil npm die `package-lock.json` nicht erneut bauen konnte, was das Log der Aufgabe von Renovate nennt. Die Prüfung hält die Auffrischung an, solange sie das tut, damit sie die Behebung nicht zurücknimmt ([Entscheidung 0172](decisions/0172-a-young-version-of-main-stays-in-the-refresh-and-a-refresh-that-takes-one-back-holds.md), englisch).
- **Sie eine `package.json` ändert,** außer um Einträge von `overrides` herauszunehmen, die sie überflüssig gemacht hat ([Entscheidung 1297](decisions/1297-a-refresh-that-takes-out-a-needless-override-of-npm-passes-the-check-of-its-age.md), englisch).
- **Sie eine ist, die auf dich wartet:** die von pip-compile mit der Mend-Renovate-App, die keinen Befehl des Blueprints ausführt, und die jedes anderen Paketmanagers, auf einem Branch wie `renovate/review-lock-file-maintenance`.

Die Auffrischung von Composer wartet nie auf das Alter: Nichts datiert ihre Versionen, also nennt der Schritt jede und lässt sie durch ([Entscheidung 0174](decisions/0174-the-refresh-of-composer-merges-by-itself-with-versions-of-any-age.md), englisch). Ein Paket, das `package.json` oder `composer.json` selbst nennt, kommt mit einem eigenen Update, nicht mit der Auffrischung ([Entscheidung 1399](decisions/1399-the-refresh-moves-only-what-no-update-of-its-own-moves.md), englisch).

**Was zu tun ist:** Nichts, bei einer Auffrischung, die nur ihr Alter aufhält. Der Hinweis *When the refresh may pass* des Schritts nennt die Minute, ab der jede Version eine Woche alt ist, und der nächtliche Blick des Bot-Health-Bots kreuzt dann das Kästchen für einen Rebase des Pull Requests an, höchstens einmal am Tag: Renovate baut die Auffrischung neu aus `main`, und jede Prüfung beurteilt sie wieder ([Entscheidung 1398](decisions/1398-the-bot-health-bot-asks-for-a-new-build-of-a-refresh-that-only-its-age-held.md), englisch).

- **Schneller geht es,** wenn du das Kästchen selbst ankreuzt. Die Prüfung erneut auszuführen hilft nur bei einer jungen Version, die die Auffrischung hinzufügt, nie bei einer Version von `main`, die sie zurücknimmt.
- **Eine Auffrischung auf `renovate/review-…`** wartet auf dein Review: Merge sie, wenn ihre Versionen in Ordnung sind.
- **Eine Lock-Datei, deren Versionen die Prüfung nicht datieren kann,** etwa eine `yarn.lock`, bekommt eine Regel in `.github/renovate.json5`, mit der ihre Auffrischung wartet, nach dem Namen der Datei, da `yarn.lock` wie `package-lock.json` zum Manager `npm` von Renovate gehört:

```json5
{
  matchFileNames: ["**/yarn.lock"],
  matchUpdateTypes: ["lockFileMaintenance"],
  additionalBranchPrefix: "review-",
  automerge: false,
},
```

## Eine Lock-Datei passt nicht mehr zu ihrer Quelle

**Was du siehst:** Der Schritt *Lock files match their sources* von `scripts/check.sh` scheitert und nennt jede Datei und jede Festlegung, etwa `requirements-dev.txt: no longer matches its sources: they ask for ruff==0.15.1; they no longer ask for ruff==0.14.0.`

**Warum:** pip installiert eine Lock-Datei, wie sie ist. Ein Paket, das du in `requirements-dev.in` ergänzt, oder eine Grenze, die du dort verschiebst, erreicht keine Installation, bis die Datei neu kompiliert ist, und ein Paket, das du entfernst, bleibt installiert. Der Schritt lässt uv jede Lock-Datei mit dem Befehl in ihrem Kopf neu kompilieren, auf einer Kopie: für das Python des Kopfs, für Linux, außer die Datei ist `--universal`, und auf den Versionen, die die Datei festlegt. Ein neues Release ändert also nichts, ebenso wenig die Hashes einer festgelegten Version: Nur eine Änderung der Quellen verschiebt eine Festlegung.

**Was zu tun ist:** In einem Pull Request von einem Branch des Repositorys nichts: Der Fix-Bot committet die Datei, und in einem aus einem Fork schlägt er die Änderung vor. Auf deinem Rechner kompilierst du jede solche Datei und committest sie:

```sh
python3 .github/blueprint.py locks --compile --fix
```

Der Kopf der Datei bleibt, wie er ist, mit ihrem Python und ihrem Werkzeug, und jede Festlegung, die die Quellen noch erlauben, bleibt auch. Findet uv keine Lösung, zeigt das Protokoll seine Antwort, und nichts ändert sich: Die Quellen widersprechen sich oder einem Paket, das sie festlegen. Korrigiere sie zuerst.

Der Schritt sagt es und besteht bei dem, was er nicht vergleicht: einem Link, einem Befehl, den Renovate nicht lesen kann, was der Schritt *Lock files* erklärt, einer Zeile, die keine Festlegung ist, etwa `--index-url`, die eine Behebung verlieren würde, einem Kopf von uv ohne `--python-version=`, und jeder Datei, wenn uv fehlt oder keinen Paketindex erreicht. Die CI jeder Art von Projekt installiert uv, wenn das Repository eine `requirements*.txt` hat.

## Die Prüfung renovate rules scheitert

**Was du siehst:** In einem Pull Request, der die Regeln von Renovate oder eine Lock-Datei ändert, scheitert die Prüfung *renovate rules* des Renovate-Workflows, in einem Repository, das Renovate selbst ausführt (die Antwort `renovate_runner` `self`), und im Blueprint. Ihre Annotationen nennen jedes Problem, etwa `Invalid configuration option` für eine Regel, `pip-compile error` für eine Lock-Datei oder `Renovate doesn't read the lock file requirements-test.txt.`; ihre Zusammenfassung und der Kommentar des PR-Coachs sagen, wie du es behebst.

**Warum:** Renovate lehnt jede Regel ab, die es nicht kennt, und aktualisiert dann nichts mehr im Repository, und eine Datei, die es nicht lesen kann, überspringt es in jedem Lauf, mit nicht mehr als einer Warnung in seinem Log. Deshalb führt die Prüfung den Validator von Renovate auf `.github/renovate.json5`, `.github/renovate-blueprint.json5`, `.github/renovate-accepted.json5` und den Einstellungen des Bots in `.github/renovate-global.json5` aus und danach Renovate selbst, das jede committete Datei der Abhängigkeiten liest, ohne Token und ohne etwas nachzuschlagen. Eine Warnung oder eine Lock-Datei, die es nicht liest, lässt die Prüfung scheitern.

**Was zu tun ist:** Korrigiere die Regel oder die Datei, die die Annotationen nennen; bei einer Lock-Datei schreibt `python3 .github/blueprint.py locks --fix` ihren Kopf so, wie Renovate ihn liest, wie [Renovate überspringt eine Lock-Datei](#renovate-überspringt-eine-lock-datei) zeigt. Mit Docker laufen dieselben Prüfungen auf deinem Rechner, die letzte auf den Dateien deines letzten Commits; die Prüfung selbst führt das Renovate aus, das `.github/workflows/renovate.yml` festlegt:

```sh
docker run --rm -v "$PWD:/usr/src/app" -w /usr/src/app ghcr.io/renovatebot/renovate:latest renovate-config-validator --strict .github/renovate.json5 .github/renovate-blueprint.json5 .github/renovate-accepted.json5
docker run --rm -v "$PWD:/usr/src/app" -w /usr/src/app -e RENOVATE_CONFIG_FILE=/usr/src/app/.github/renovate-global.json5 ghcr.io/renovatebot/renovate:latest renovate-config-validator --strict
git archive HEAD | docker run --rm -i -e LOG_LEVEL=info -e RENOVATE_GITHUB_TOKEN_WARN=false -e RENOVATE_CONFIG_FILE=/tmp/repository/.github/renovate-blueprint.json5 ghcr.io/renovatebot/renovate:latest bash -c 'mkdir /tmp/repository && cd /tmp/repository && tar -xf - && sed -i "s#\"local>[^\"]*\",\{0,1\}##" .github/renovate.json5 .github/renovate-blueprint.json5 && renovate --platform=local --dry-run=extract'
```

Der letzte Befehl nimmt die Presets des Blueprints aus den Regeln, da Renovate auf deinem Rechner keine Plattform hat, von der es sie holen könnte; die Regeln des Blueprints kommen als die des Bots hinein. Seine Zeile `Extracted dependencies` listet jede Datei, die Renovate liest, mit den Lock-Dateien jeder Quelle von pip-compile unter `lockFiles`; eine Zeile mit `WARN` oder `ERROR` nennt ein Problem, und nach einem Fehler endet Renovate mit dem Exit-Code 1. Unter Windows führe die Befehle in Git Bash mit `MSYS_NO_PATHCONV=1` vor `docker` aus, damit Git Bash die Pfade im Container in Ruhe lässt.

## Die Website nennt ein Bild, das Git nicht verfolgt

**Was du siehst:** Die Prüfung *docs*, oder `scripts/check.sh` mit den Werkzeugen der Website, scheitert mit einer Warnung wie `index.md shows https://github.com/OWNER/NAME/raw/main/screenshots/settings.png, a file that git doesn't track in the repository, so that the picture would be missing on main`.

**Warum:** Eine README zeigt ihre Bilder von `main` ihres eigenen Repositorys, damit sie überall zu sehen sind, wo die README es ist, etwa auf PyPI oder im Store einer App. Die Website liefert ein solches Bild aus dem Checkout aus, damit der Pull Request, der einen Screenshot hinzufügt, ihn auch auf seiner Website zeigt, bevor `main` ihn hat ([Entscheidung 0062](decisions/0062-the-website-shows-the-pictures-of-its-repository-from-the-checkout.md), englisch). Ein Bild, das Git nicht verfolgt, würde auf `main` fehlen, sobald der Pull Request gemergt ist: ein neuer Screenshot, der noch nicht committet ist, einer, den der Pull Request löscht oder verschiebt, oder ein Tippfehler in seiner Adresse.

**Was zu tun ist:** Committe das Bild, etwa mit `git add screenshots/settings.png`, oder korrigiere seine Adresse in der README. Ohne Git, etwa in einem Ordner ohne seine Historie, lädt die Website das Bild wie bisher von `main` herunter.

## Ein Release ändert eine Datei des Projekts

**Was du siehst:** Der Schritt *Files of the project* von `scripts/check.sh` scheitert, meist am Pull Request eines Blueprint-Updates, und nennt die Datei und die Änderung, etwa `.github/labels.toml: the labels good first issue and help wanted move to the group contribution` oder `.github/issue-assistant/config.toml: the hosts and the files that this project added to the issue assistant move to .github/issue-assistant/config.project.toml`.

**Warum:** Ein Update überschreibt nie eine Datei des Projekts. Ein Release, das so eine Datei ändern muss, bringt die Änderung deshalb als Migration von `blueprint.py` mit, die dieser Schritt prüft. Auf einem Branch des Repositorys committet der Fix-Bot die Änderung innerhalb von Minuten selbst.

**Was zu tun ist:** Wo kein Fix-Bot läuft, etwa mit dem Label `no-bot-fixes`, führe den Befehl aus und committe, was sich ändert:

```sh
python3 .github/blueprint.py migrate --fix
```

**Eine Datei, die Code ausführt,** etwa `mkdocs.yml`, deren Hooks, Plugins und Erweiterungen bei jedem Build laufen, committet kein Bot ungelesen ([Entscheidung 0142](decisions/0142-the-fix-bot-commits-nothing-that-runs-with-rights-where-nobody-reads-its-commit.md)). Der Schritt nennt ihre Änderung mit `migrate --fix --by-hand` und scheitert auch nach dem Commit des Fix-Bots, bis du diesen Befehl ausführst, liest, was er geschrieben hat, und es committest:

```sh
python3 .github/blueprint.py migrate --fix --by-hand
```

**Um die Änderung eines Labels abzulehnen,** schreibe einen Kommentar hinter seine Zeile, etwa `group = "decision" # keine Kandidaten des Issue-Assistenten`, dann lässt der Schritt dieses Label in Ruhe. Ein Label, das die Datei nicht hat, ändert sich ebenfalls nicht.

**Eine Datei, die ein Release des Blueprints entfernt hat,** ist nach dem Update weg, aber eine Datei des Projekts kann sie noch nennen, etwa das Badge eines Workflows in der README: `README.md:9: names .github/workflows/secret-scan.yml, which a release of the blueprint removed: .github/workflows/quick-checks.yml takes its place`. In einer Markdown-Seite außerhalb von `.github/` scheitert der Schritt, und `migrate --fix` ändert nur den Pfad oder den Namen des Workflows in der Adresse seiner Seite und seines Badges; die Worte der Zeile bleiben deine. Ein Link auf ein Tag, einen Commit oder ein anderes Repository bleibt, ebenso ein Pfad, dessen Datei das Projekt hat, und `CHANGELOG.md`, `changelog.d/` und `docs/decisions/` werden nie durchsucht. Jede andere Zeile, etwa ein Kommentar von `.github/dependency-review.yml`, ein Workflow oder ein Skript, ist eine Warnung, die nichts scheitern lässt, und `python3 .github/blueprint.py checklist` führt sie auf, bis du sie änderst ([Entscheidung 1051](decisions/1051-a-release-that-removes-a-file-of-the-blueprint-names-it-in-moved.md), englisch).

**Um den alten Namen in einer Zeile zu behalten,** etwa auf einer Seite über die Geschichte des Projekts, schreibe `blueprint: keep` in einen Kommentar dieser Zeile, etwa `<!-- blueprint: keep -->`, dann lässt der Schritt sie in Ruhe.

**Die Hosts und Dateien des Issue-Assistenten,** die ein Projekt in `config.toml` ergänzt hat, einer Datei des Blueprints, wandern ans Ende der Listen in `config.project.toml`, der Datei des Projekts, jede einmal. `config.toml` behält die Vorgaben seiner Art, damit das nächste Update sie ohne Konflikt ändert. Der Issue-Assistent ergänzt die Listen beider Dateien, also verlinken seine Kommentare dieselben Hosts wie vorher und seine Fußzeilen dieselbe Datei ([Entscheidung 0162](decisions/0162-the-hosts-and-files-of-the-issue-assistant-of-a-project-have-a-file-of-their-own.md), englisch).

## Ein geplanter Workflow ist nicht gelaufen

GitHub führt Zeitpläne aus, wie es kann, oft Stunden zu spät und manchmal gar nicht; deshalb startet der Blueprint seine Bots durch Ereignisse, etwa einen Merge in `main` oder das Ende einer Prüfung, und behält die Zeitpläne nur als Sicherheitsnetz ([Entscheidung 0033](decisions/0033-schedules-are-only-a-safety-net.md), englisch). Jede Nacht sieht der Bot-Health-Bot den neuesten Lauf jedes Workflows an und startet einen, dessen Zeitplan GitHub verpasst oder abgeschaltet hat, auch wenn ihn seitdem ein Push ausgeführt hat, denn nur ein Lauf seines Zeitplans oder einer von Hand zählt. Wie spät GitHub die geplanten Läufe jedes Repositorys in den letzten 7 Tagen im Median startete, zeigt die Spalte *Schedule delay* des [Dashboards](https://dennis-otto.github.io/repo-blueprint/dashboard/). Ein Workflow mit *Run workflow* unter *Actions* startet von Hand sofort.
