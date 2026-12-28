# Bots, ihre Kosten und das Dashboard

Die Bots der Issues und Pull Requests, was sie startet und was sie kosten, und das Dashboard aller Repositorys.

## Issues

Eine erste Analyse jedes neuen Issues durch eine KI, die nur liest, Labels, Duplikate, Erinnerungen und das Schließen mit dem Release, das den Fix enthält. Mit der KI zeigt die README eines neuen Repositorys das Badge *issues: triaged by issue assistant*, das auf die Website des Issue-Assistenten verlinkt, wie sein README es anbietet.

**Womit:** Der [Issue-Assistent](https://github.com/Dennis-Otto/issue-assistant).

## Willkommen

Der erste Pull Request einer Person bekommt einen Kommentar mit dem, was ihm weiterhilft: ein Titel, der ein Conventional Commit ist, der Sign-off und die Signatur jedes Commits und `scripts/check.sh`; neue Issues bekommen stattdessen die Analyse des Issue-Assistenten.

**Womit:** `welcome.yml`.

## Bereichs-Labels

Jeder Pull Request bekommt die Labels der Bereiche, deren Dateien er ändert, nach den Pfaden in `.github/labeler.yml`, die dem Projekt gehört.

**Womit:** `area-labels.yml`.

## Die Bots der Pull Requests aus Forks

GitHub startet einen Workflow mit `pull_request_target` so, wie `main` ihn hat, mit einem Token, das schreiben darf, auch für einen Pull Request aus einem Fork und bevor ein Maintainer seine Läufe freigegeben hat; ein Workflow mit `pull_request` bekommt für den Pull Request eines Forks ein Token, das nur liest, und wartet auf diese Freigabe. Deshalb starten sechs Workflows mit `pull_request_target`: die Prüfung des Titels mit ihrem Label und dem Job *signed commits*, die Bereichs-Labels, die Begrüßung, der Branch-Bot, das Auto-Merge der Updates von Dependabot und der Lebenszyklus der Issues. Keiner von ihnen checkt etwas aus dem Pull Request aus oder führt es aus. Jede andere Prüfung startet mit `pull_request`, und die Bots nach den Prüfungen, etwa der Fix-Bot und der PR-Coach, mit `workflow_run`.

Ab dem 2. Dezember 2026 blockiert GitHub `pull_request_target` in jedem öffentlichen Repository, außer eine Actions-Richtlinie für Events erlaubt es. Der Settings-Bot hält in jedem Repository die Richtlinie *Allow pull_request_target*, die genau diese sechs damit starten lässt ([Einstellungen als Code](settings.md)), sodass ein Pull Request aus einem Fork weitergeht wie bisher: Seine Prüfung des Titels, seine Labels und die Begrüßung kommen sofort, seine übrigen Prüfungen nach der Freigabe eines Maintainers, und der Fix-Bot schlägt seine Korrekturen vor. Ohne die Richtlinie starteten diese Workflows nicht mehr, darunter die Pflichtprüfung *conventional title*, und kein Pull Request könnte mergen; bis der Settings-Bot sie angelegt hat, tut es `python3 .github/blueprint.py settings apply` eines Administrators (Entscheidung 0138).

**Womit:** `pull_request_target` in `[actions]` von `.github/repository.toml`.

## Branches

Der Branch-Bot stellt die Pull Requests, die auf Auto-Merge warten, in eine Reihe, auch die von Renovate, und bringt einen nach dem anderen auf den Stand von `main`, gleich nach einem Merge und wenn Auto-Merge angeschaltet wird, damit jeder nach grünen Prüfungen mergt und keine Prüfung für einen Pull Request läuft, der nicht als Nächster mergen kann.

**Womit:** `update-branches.yml`, `blueprint.py next-branch`.

## Pull Requests, die auf Auto-Merge warten

`main` nimmt einen Pull Request nur, wenn er auf dem neuesten Stand ist, also kann von den Pull Requests, die auf Auto-Merge warten, nur einer als Nächster mergen, und jeder Merge lässt die anderen wieder zurückfallen. Sie alle nach jedem Merge auf den neuesten Stand zu bringen, ließ jede Prüfung jedes einzelnen für den einen laufen, der mergt: etwa n²/2 Läufe der Prüfungen für n Pull Requests, die die Runner des Kontos belegten und jeden Pull Request länger warten ließen. Der Branch-Bot stellt sie stattdessen in eine Reihe, wie Kodiak und Bulldozer, in der Reihenfolge, in der ihr Auto-Merge angeschaltet wurde, mit Renovates Behebung einer Schwachstelle an der Spitze, und bringt nur den ersten auf den neuesten Stand, der mergen kann:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-line-of-the-branch-bot.de.dark.svg">
  <img src="../images/diagrams/the-line-of-the-branch-bot.de.svg" alt="Die Reihe des Branch-Bots: Ein Merge in main, ein an- oder ausgeschaltetes Auto-Merge oder eine Pflichtprüfung eines Pull Requests, die scheitert, startet den Branch-Bot. Er nimmt die Pull Requests, die auf Auto-Merge warten, in der Reihenfolge, in der es angeschaltet wurde. Einer mit Konflikten zu main verlässt die Reihe. Einen eigenen Branch baut Renovate neu. Der Branch eines Bots, der ihn neu baut, etwa bot/screenshots, bekommt das Label merge-conflict, und der Branch-Bot startet diesen Bot, der ihn neu aus main baut, ohne Kommentar, da niemand handeln muss. Jeder andere bekommt das Label merge-conflict und einen Kommentar und wartet auf eine Person, die main in ihn mergt. Einer aus einem Fork bleibt außerhalb der Reihe, solange sein Autor keine Änderungen durch Maintainer erlaubt, ein Commit keine geprüfte Signatur hat oder seine Läufe auf eine Person warten; der Bot gibt sie nur für einen Stand frei, den er selbst auf Commits gemacht hat, die eine Person freigegeben hat. Solange die Prüfungen eines aktuellen laufen, warten die anderen in der Reihe. Sonst wartet einer, dessen Pflichtprüfung gescheitert ist, auf eine Korrektur, und der Bot bringt den ersten anderen, der zurückliegt, als Release-App auf den neuesten Stand. Seine Prüfungen laufen, und sobald sie grün sind, mergt er, was den Bot für den nächsten erneut startet.">
</picture>

- **Einer nach dem anderen:** Solange die Prüfungen des Pull Requests vorne in der Reihe laufen, bringt der Bot keinen anderen auf den neuesten Stand. Sein Merge startet den nächsten Lauf des Bots, der den nächsten auf den neuesten Stand bringt; so mergen sie nacheinander, ohne dass jemand eingreift. Jeder Pull Request musste seine Prüfungen nach dem Merge vor ihm ohnehin neu laufen lassen; die Reihe verzögert einen Merge also nur, wenn der Pull Request vor ihm scheitert, um einen Lauf der Prüfungen.
- **Eine Prüfung, die noch nicht berichtet hat:** GitHub führt die Prüfung eines Jobs erst auf, wenn die Jobs davor geendet haben, etwa das Gate hinter einer Matrix. Solange eine Pflichtprüfung fehlt, sieht der Bot nach, ob noch ein Workflow des Pull Requests läuft, und nimmt ihn dann als laufend.
- **Sofort:** Das hier startet den Bot, sodass ein Pull Request, der zurückliegt und vorne in der Reihe steht, in etwa einer Minute auf den neuesten Stand kommt:
  - ein Merge in `main`
  - Auto-Merge, das an- oder ausgeschaltet wird
  - eine Pflichtprüfung, die scheitert, ein gescheiterter Test erst, wenn er wieder scheitert, denn die Bots nach den Prüfungen lassen ihn noch einmal laufen
  - eine Prüfung, die für einen Pull Request bestanden hat, den Renovate selbst mergt
  - der Bot selbst, nachdem er den Branch eines Forks aktualisiert oder dessen Läufe freigegeben hat, denn ein Lauf, den GitHub zurückhält, löst kein Ereignis aus
  - der Zeitplan alle sechs Stunden, nur als Sicherheitsnetz
- **Ein Merge, der nichts gestartet hat:** In jedem seiner Läufe sieht der Bot auch nach, ob der letzte Merge in `main` einen Lauf von *Release* hatte. Gibt es bei GitHub zehn Minuten danach keinen, startet der Bot ihn, damit ein gemergtes Release trotzdem veröffentlicht wird ([Entscheidung 1482](../decisions/1482-a-release-merges-as-one-commit-of-the-bot.md), englisch).
- **Eine gescheiterte Prüfung macht Platz:** Ein Pull Request, dessen Pflichtprüfung gescheitert ist, wartet auf eine Korrektur, und der nächste rückt auf. Ebenso einer, dessen Prüfungen geendet haben, den aber etwas anderes aufhält, etwa eine Unterhaltung, die noch zu klären ist, oder eine Pflichtprüfung, die nie berichtet hat, was die Zusammenfassung nennt. Einer, der auf ein Review wartet oder eine offene Unterhaltung hat, wo die Regeln von `main` sie geklärt verlangen, kommt auch nicht auf den neuesten Stand. Eine Prüfung, die keine Pflicht ist, hält nichts auf. Nach einer Korrektur nimmt der Pull Request seinen Platz wieder ein.
- **Konflikte:** Ein Pull Request mit Konflikten zu `main` bekommt das Label `merge-conflict` und einen Kommentar, und der nächste rückt auf. Einen eigenen Branch baut Renovate neu, und für einen des Screenshot-Bots, des Bilder-Bots oder des Sync-Bots des Issue-Assistenten startet der Branch-Bot diesen Bot, mit dem Label und ohne Kommentar ([Entscheidung 0118](../decisions/0118-a-bot-whose-pull-request-conflicts-builds-it-anew-at-once.md), englisch).
- **Was GitHub ablehnt,** ist eine Warnung zu diesem Pull Request, und der Bot macht mit dem nächsten weiter; der Lauf scheitert dann, damit der Bot-Health-Bot davon erfährt. Auto-Merge, das an- oder ausgeschaltet wird, startet den Bot nur in einem eigenen Lauf, damit ein Lauf, den der nächste ersetzt, keine gescheiterte Prüfung dieses Pull Requests ist. Ein Fehler von GitHub selbst, ein 5xx oder keine Antwort nach drei weiteren Versuchen, ist ein Hinweis, und die Reihe bleibt, wie sie ist ([Entscheidung 0136](../decisions/0136-an-outage-of-github-starts-no-bot-failure.md), englisch).
- **Der Release-Pull-Request** nimmt keinen Platz in der Reihe ein, und der Bot aktualisiert seinen Branch nie, den nur der Release-Bot baut, auf `main`.
  - Er geht vor, sobald du sein Auto-Merge anschaltest: Der Bot bringt keinen anderen Pull Request auf den neuesten Stand, denn ein Merge vor dem Release ließe ihn neu bauen ([Entscheidung 1518](../decisions/1518-the-release-goes-first-and-a-person-turns-auto-merge-off-for-good.md), englisch). Die Korrektur einer Schwachstelle kommt weiterhin dazwischen, solange der Release noch gebaut wird.
  - Auch ein Update von Renovate, das auf dem neuesten Stand ist und ihn überholen könnte, wartet: Der Bot schaltet sein Auto-Merge aus und gibt ihm das Label `stop-updating`, mit dem Renovate es in Ruhe lässt, und nimmt danach beides zurück. Ein Update, das auf dem neuesten Stand ist und dessen Auto-Merge du nach dem des Releases anschaltest, wartet nicht und kann vor ihm mergen; eines hinter `main` wartet in der Reihe.
  - Die anderen machen mit dem nächsten Lauf des Bots weiter, sobald der Release gemergt oder geschlossen ist, sobald er auf einen Menschen wartet oder sobald sein Auto-Merge seit drei Stunden an ist. Auf einen Menschen wartet er, wenn eine Pflichtprüfung von ihm gescheitert ist, abgebrochen wurde oder nie berichtet hat oder wenn ihm ein Review fehlt oder eine Unterhaltung zu klären ist. Der nächste Lauf des Bots kommt mit dem nächsten Merge oder der nächsten gescheiterten Prüfung oder nach dem Zeitplan, alle sechs Stunden. Drei weitere Stunden bekommt ein Release, wenn du sein Auto-Merge aus- und wieder anschaltest.
  - Wird Auto-Merge für ihn angeschaltet, startet der Bot den Release-Bot, der ihn neu baut, falls er hinter `main` liegt ([Entscheidung 0175](../decisions/0175-the-release-pull-request-is-rebuilt-once-before-it-merges.md), englisch), und seine Prüfungen startet, die darauf warteten ([Entscheidung 1472](../decisions/1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md), englisch).
- **Neue Bilder lassen den Vortritt** ([Entscheidung 1476](../decisions/1476-a-bot-turns-auto-merge-on-once-and-new-pictures-give-way.md), englisch): Auf den Pull Request des Screenshot-Bots wartet niemand, aber sein Merge schickt jeden anderen noch einmal durch seine Prüfungen. Deshalb steht er einen Tag lang am Ende der Reihe.
  - Solange die Prüfungen eines anderen Pull Requests oder des Releases laufen, schaltet der Bot das Auto-Merge der Bilder aus, damit sie ihn nicht überholen, und wieder an, wenn sie an der Reihe sind.
  - Nach einem Tag nehmen sie ihren Platz nach dem Zeitpunkt ein, zu dem der Pull Request geöffnet wurde.
  - Bilder, deren Auto-Merge du selbst angeschaltet hast, lassen niemandem den Vortritt.
- **Ein Auto-Merge, das du ausschaltest, bleibt aus:** Ein Bot schaltet es für den Pull Request, den er offen hält, einmal an, etwa für den der Screenshots, der Diagramme oder des Issue-Assistenten. Hast du es ausgeschaltet, bringt der Bot weiter seine Updates, aber nur du schaltest es wieder an. Der nächste Pull Request des Bots beginnt von vorn.
  - Dasselbe gilt für ein Update von Dependabot und eines von Renovate ([Entscheidung 1518](../decisions/1518-the-release-goes-first-and-a-person-turns-auto-merge-off-for-good.md), englisch). Renovate würde es mit der nächsten Version wieder anschalten und ein grünes Update selbst mergen, deshalb gibt der Bot dem Update das Label `stop-updating` und nimmt es weg, sobald du Auto-Merge wieder anschaltest.
  - Ein Update, das auf dich wartet, bekommt solange keine neue Version, außer du setzt den Haken in seiner Beschreibung.
  - Ein Label `stop-updating`, das du selbst gesetzt hast, bleibt, bis du es wegnimmst, und der Bot mergt kein Update, das es hat, an Renovates Stelle.

### Was Renovate selbst mergt

Eine Regel von Renovate mit `platformAutomerge: false`, etwa für ein Image, dessen Test keine Pflichtprüfung ist, lässt das Auto-Merge von GitHub aus, und Renovate mergt den Pull Request selbst, sobald jede Prüfung seines Heads grün ist. Das tat es nur, wenn einer seiner Läufe den Pull Request zugleich auf dem neuesten Stand fand, und jeder Merge eines anderen ließ ihn wieder zurückfallen; so wartete er tagelang.

Der Branch-Bot nimmt einen solchen Pull Request ebenfalls in seine Reihe, in der Reihenfolge, in der er geöffnet wurde. Steht er vorne, bringt der Bot ihn wie jeden anderen auf den neuesten Stand und mergt ihn als Release-App, sobald all das gilt ([Entscheidung 1400](../decisions/1400-the-branch-bot-merges-what-renovate-merges-itself.md), englisch):

- Jede Prüfung seines Heads hat bestanden, auch die, die keine Regel verlangt, und kein Workflow seines Heads läuft mehr. Eine gescheiterte Prüfung macht dem nächsten Platz.
- Kein Lauf von ihm hat Korrekturen behalten, die ein Bot auf seinen Branch committet, etwa neue Fixtures der Vertragstests.
- Jeder Commit von ihm ist ein signierter Commit der Bots, denn Renovate mergt keinen Branch, den jemand anderes geändert hat.

Dasselbe gilt für einen Pull Request von Renovate, dessen Auto-Merge GitHub selbst ausgeschaltet hat, als eine Regel von `main` seinen Merge ablehnte.

### Pull Requests aus Forks

Ein Pull Request aus einem Fork nimmt seinen Platz in der Reihe ein, sobald sein Autor Änderungen durch Maintainer erlaubt; ohne das kann der Bot seinen Branch nicht aktualisieren, und die Zusammenfassung des Laufs sagt es. Einer mit einem Commit ohne geprüfte Signatur, wo die Regeln von `main` sie verlangen, wartet außerhalb der Reihe, bis er signiert ist.

- **Seine Läufe warten auf eine Freigabe:** GitHub hält die Läufe jedes neuen Stands eines Forks zurück, bis eine Person sie freigibt. Ein solcher Stand macht dem nächsten Platz, und der Bot aktualisiert ihn vorher nicht wieder, denn sonst starteten nur seine Läufe von vorn.
- **Ein Push während eines Updates** ist sicher, denn das Update nennt den Stand, den es erwartet.
- **Ein geänderter Workflow:** GitHub lässt keine App einen Workflow in den Branch eines Forks schreiben. Hat `main` einen Workflow geändert, seit der Branch abzweigte, sagt der Bot das in einem Kommentar, einmal für jeden Stand, und ein Maintainer bringt ihn mit dem Button *Update branch* oder `gh pr update-branch <Nummer>` auf den neuesten Stand.
- **Was der Bot selbst freigibt:** nur die Läufe eines Stands, den er auf Commits gemacht hat, die eine Person freigegeben hat, in einem Pull Request, der nichts in `.github/` ändert und nichts anderes, was bestimmt, was ein Workflow ausführt. Dann läuft nichts Neues aus dem Fork, und die Zusammenfassung nennt jeden Lauf. Alles Unklare überlässt die Freigabe einer Person, wie [die Entscheidung](../decisions/0099-the-branch-bot-takes-forks-into-its-line-and-approves-only-its-own-heads.md) (englisch) darlegt.

### Workflows und die Zusammenfassung

- **Auch über Änderungen an Workflows hinweg:** Einen Pull Request auf den neuesten Stand zu bringen, mergt `main` in seinen Branch, und hat `main` seitdem einen Workflow geändert, nimmt GitHub diesen Merge nur von einem Token an, das Workflows ändern darf. Das Token der Release-App des Bots darf es, wie das von Renovate, also kommt ein solcher Pull Request, etwa einer von Renovate, der die Actions aktualisiert, wie jeder andere auf den neuesten Stand statt mit einer Warnung in jedem Lauf.
- **Die Zusammenfassung jedes Laufs** zeigt die Reihe: welchen Pull Request der Bot auf den neuesten Stand gebracht hat oder dessen Prüfungen laufen, und warum jeder andere wartet. `blueprint.py next-branch` enthält die Logik, und der Workflow checkt dafür nur `main` aus, auch wenn Auto-Merge angeschaltet wird.

## Overrides von npm

Ein Override in `package.json` hebt ein Paket an, das eine Abhängigkeit in einer Version mit einer Schwachstelle verlangt, etwa minimatch unter ESLint. Sobald ein Update dieser Abhängigkeit die behobene Version selbst verlangt, ist der Override überflüssig, und der Pull Request von Renovate entfernt ihn im selben Commit: Nach jedem Update von npm führt Renovate in seinem Checkout `python3 .github/blueprint.py npm-overrides --fix` aus ([Entscheidung 1112](../decisions/1112-renovate-removes-an-override-of-npm-that-an-update-made-needless.md), englisch).

Für jeden Override jeder `package.json`, die Git mit einer `package-lock.json` daneben führt, nimmt der Befehl den Eintrag heraus und lässt npm die Lock-Datei neu schreiben, mit `--package-lock-only --ignore-scripts`, sodass kein Code eines Pakets läuft. Er behält das Entfernen nur, wenn beides gilt, und legt sonst beide Dateien Byte für Byte zurück:

- Jede Kopie des Pakets bleibt auf oder über der niedrigsten Version, die der Override erlaubte, oder lag schon mit dem Override am selben Pfad in derselben Version darunter.
- npm bringt keine Version, die die Lock-Datei nicht hatte, denn nur Renovates eigener Aufruf von npm hält sich an Versionen, die eine Woche alt sind.

Was er dabei in Ruhe lässt oder geraderückt:

- **Ein Override, der ein Paket deckelt,** mit `<`, `<=` oder einem Bereich wie `1.2.3 - 1.4.0`, bleibt, ohne npm zu fragen, denn er hält eine Version zurück, die keine Lock-Datei von heute zeigt.
- **Eine Datei, die er nicht zurückschreiben kann,** etwa eine `package.json` mit einem Schlüssel doppelt, nennt er und macht mit den anderen weiter. Eine Notiz `//` neben `overrides`, die von dem Override sprechen kann, nennt er und lässt sie stehen.
- **Eine `package.json`, die sich nicht ändern sollte:** Bei einem Update, das nur die Lock-Datei bewegt, speichert npm die neue Version auch in `package.json`. Der Befehl setzt eine solche Datei auf den Stand zurück, den Git führt, nach der Liste der Updates, die Renovate ihm gibt.
- **Eine Lock-Datei, deren Wurzel sich von ihrer `package.json` unterscheidet,** in `dependencies`, `devDependencies`, `optionalDependencies` oder `peerDependencies`, wird neu geschrieben und nur behalten, wenn sie keine Version bringt, die der Lock-Datei des Updates fehlte. Sonst scheitert der Befehl mit einer Meldung, und das Update mit ihm.

Ohne `--fix` nennt der Befehl nur die Overrides, die npm nicht mehr braucht, und die Lock-Dateien, deren Wurzel sich unterscheidet. Macht die wöchentliche Auffrischung der Lock-Dateien einen Override überflüssig, lässt die Prüfung ihres Alters die `package.json` durch, die nur ihn verliert ([Entscheidung 1297](../decisions/1297-a-refresh-that-takes-out-a-needless-override-of-npm-passes-the-check-of-its-age.md), englisch). Renovate committet jede `package.json` und `package-lock.json`, die Git als neu oder geändert zeigt; ein Ordner, den ein Paketmanager füllt, etwa der `vendor/` einer `composer.json`, gehört deshalb in `.gitignore`.

Einen Override bewegt Renovate selbst nur, wenn eine neue Version seinen Bereich verlässt, etwa eine Hauptversion, und ersetzt dann den Bereich; eine Version darin kommt mit der wöchentlichen Auffrischung der Lock-Dateien, eine Woche alt. Ein Update nur der Lock-Datei riefe `npm install <name>@<version>` auf, was npm für ein Paket ablehnt, das ein Override nennt (`EOVERRIDE`).

**Wie:** die Regel für npm in `.github/renovate-blueprint.json5`, `blueprint.py npm-overrides`.

## Ersetzte Commits

Ein Lauf einer Prüfung sagt nur etwas über seinen Commit. Sobald ein neuerer Push diesen Commit ersetzt hat oder sein Pull Request gemergt oder geschlossen wurde, liest niemand mehr die Antwort, doch der Lauf wartet weiter auf einen Runner des Kontos, den sich alle Repositorys eines Eigentümers teilen, 20 zugleich bei GitHub Free. Die Concurrency der meisten Prüfungen bricht den Lauf für denselben Pull Request ab. Die schnellen Prüfungen dürfen sich nicht gegenseitig abbrechen, denn ein verspäteter Lauf für einen älteren Commit bräche den Lauf für den Head ab, und keine Prüfung bricht einen Lauf ab, wenn ihr Pull Request gemergt wird. Darum kümmert sich der Bot für ersetzte Commits:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-runs-of-a-replaced-commit.de.dark.svg">
  <img src="../images/diagrams/the-runs-of-a-replaced-commit.de.svg" alt="Die Läufe eines ersetzten Commits: Ein neuer Commit in einem Pull Request startet den Job signed commits, und ein Merge oder eine Aktualisierung eines Branches startet den Branch-Bot, die beide ohnehin laufen. Jeder nimmt die Läufe, die warten oder laufen, und danach die Heads der offenen Pull Requests. Der Head eines offenen Pull Requests, ein Lauf von main, ein Release, ein Workflow, der keine Prüfung ist, ein zweiter Versuch und ein Lauf, der jünger als 20 Sekunden ist, bleiben. Eine zweite Liste von GitHub prüft den Commit jedes anderen Laufs, und wenn sie zustimmt, bricht der Bot den Lauf ab, der damit seinen Runner freigibt. Nach den Prüfungen startet für ihn kein Job, denn das Ereignis nennt die Heads der offenen Pull Requests.">
</picture>

- **Was bleibt:** der Head jedes offenen Pull Requests, auch eines Forks mit einem gleichnamigen Branch; ein Lauf von `main`, ein Zeitplan und ein Release; ein Workflow, der keine der Prüfungen in `after-checks.yml` ist, etwa einer, der etwas tut, wenn ein Pull Request geschlossen wird; ein Lauf, den jemand neu gestartet hat, denn er will dessen Antwort; und ein Lauf, der jünger als 20 Sekunden ist, dessen Head eine Liste von GitHub vielleicht noch nicht kennt.
- **Im Zweifel geht nichts:** Eine Liste, die GitHub verweigert, bricht nichts ab, und eine zweite Liste, für den Commit, muss direkt vor dem Abbruch zustimmen. Ein Lauf, der bleibt, kostet nur einen Runner, und der nächste Blick nimmt ihn mit.
- **Kein eigener Runner:** Der Bot ist ein Schritt von *signed commits*, das ohnehin bei jedem Push läuft, und ein Teil des Branch-Bots, der bei jedem Merge läuft. Er verlängert sie um wenige Sekunden, wo ein eigener Job an einem vollen Tag 467 Jobs mehr gewesen wären. Er lässt keinen von beiden scheitern: Was GitHub verweigert, ist eine Annotation.
- **Für einen abgebrochenen Lauf startet nichts:** Jeder Lauf, der endet, startet *After the checks*, dessen Bot für wackelige Tests, Bot für abgebrochene Prüfungen und PR-Coach je einen Runner nähmen, nur um festzustellen, dass der Commit nicht mehr der Head ist. Das Ereignis nennt die Heads der offenen Pull Requests und von `main`, also entfallen sie ohne Runner, auch nach einem Lauf, der von selbst endete. Ein Lauf aus einem Fork nennt keine, und seine Jobs fragen GitHub.
- **Was es spart:** Am 1. November 2026 liefen in sieben Repositorys 547 Läufe weiter, nachdem ihr Commit ersetzt war; der Bot hätte 520 davon abgebrochen, etwa 740 Jobs und 900 Minuten an Runnern, wie [die Entscheidung](../decisions/0108-the-runs-of-a-replaced-commit-give-their-runner-back.md) darlegt.
- **Selbst nachsehen:** `python3 .github/blueprint.py stale-runs --dry-run` sagt, was der Bot gerade abbräche, und die Zusammenfassung jedes Laufs des Jobs sagt, was er getan hat.

**Womit:** `pull-request-title.yml`, `after-checks.yml`, `blueprint.py stale-runs`.

## Aufräumen

Jede Woche verschwinden die Branches, die `main` enthält, und die Caches geschlossener Pull Requests; ein Branch mit eigener Arbeit bleibt und wird nach einem Monat aufgelistet, und einer, von dem ein offener Pull Request kommt oder in den er mergt, bleibt ebenfalls, etwa ein Branch für die Fixes einer älteren Version. Ein Branch ohne eigenen Commit verschwindet erst, wenn `main` vor mindestens einem Tag über ihn hinausgegangen ist, also bleibt einer, den jemand gerade von `main` angelegt hat, etwa mit *Create a branch* an einem Issue, wie alt der letzte Commit von `main` auch ist. Jeder Name, den Git erlaubt, funktioniert, auch einer mit `#` oder `%`, und ein Branch, den GitHub ablehnt, ist eine Warnung: Der Bot macht mit dem nächsten weiter und sieht ihn sich in der nächsten Woche wieder an.

**Womit:** `cleanup.yml`.

## Der Eintrag auf bestpractices.dev

bestpractices.dev schlägt die Antworten aus `.bestpractices.json` nur für die Fragen vor, die sein Eintrag offen lässt: *Save (and continue) 🤖* ersetzt nie eine Antwort, die der Eintrag gibt, und so erreicht eine Antwort, die ein Update der Datei ändert, etwa der Link auf einen verschobenen Workflow, den Eintrag nie von selbst. Als Release 1.22.0 zwei Workflows zu *Quick checks* zusammenlegte, verlinkten die Einträge aller acht Repositorys weiter `secret-scan.yml`, das es nicht mehr gab.

- **Einmal pro Woche:** Ein Job des wöchentlichen Laufs von *Links* liest den öffentlichen Eintrag des Projekts, dessen Nummer das Badge in der README nennt, einmal und ohne Anmeldung, und vergleicht jede Antwort der Datei mit ihm, auch jeden Link des Eintrags ins Repository mit den Dateien des Checkouts. Ein Repository ohne das Badge fragt nichts.
- **Ein Issue:** *The entry on bestpractices.dev differs from the answers of the repository* nennt jede Antwort, die abweicht oder auf eine verschwundene Datei verlinkt, mit dem Text zum Eintragen, und schließt sich, sobald der Eintrag jede Antwort gibt. Eine Seite, die nicht antwortet, lässt es, wie es ist.
- **Wenige Klicks:** Für jede Stufe gibt das Issue einen Link ihrer Bearbeitungsseite, der die Antworten der Datei vorschlägt und genau die erzwingt, die der Eintrag anders beantwortet (`overrides=`), in Teile unter 8.000 Zeichen geteilt, die längste Adresse, die die Seite annimmt. Öffne jeden angemeldet, prüfe die hervorgehobenen Felder und speichere.
- **Die Worte jeder Art:** Die Datei beantwortet in den Worten jeder Art von Projekt, was ihre Dateien wahr machen, etwa das Zertifikat, das das Paket einer Nextcloud-App signiert, hassfest und HACS für eine Home-Assistant-Integration, den Commit-Hash, der eine GitHub Action festlegt, und die Signatur des Chrome Web Store, sodass die Links einem Eintrag nichts nehmen, was für jedes Repository seiner Art gilt.
- **Die Antworten nur dieses Repositorys:** Was nur ein Repository sagen kann, etwa seine End-to-End-Tests oder sein Security-Review, gehört in `.github/bestpractices.project.toml`, eine Datei des Projekts, die kein Update anfasst, nie in `.bestpractices.json`. Eine Tabelle je Kriterium, benannt wie in `.bestpractices.json`, gibt für ein Kriterium, das die Datei beantwortet, nur die Begründung, die dann die der Datei ersetzt, und für jedes andere Status und Begründung. Der Bot vergleicht den Eintrag mit beiden Dateien und kennzeichnet die Antworten der Projektdatei in seinem Issue. *Save (and continue) 🤖* liest nur `.bestpractices.json`, und so erreicht eine solche Antwort den Eintrag über die Links des Issues, die sie auch über eine Änderung auf der Seite hinweg wieder erzwingen: Ändere sie in der Datei, nicht auf bestpractices.dev.
- **Geprüft, bevor sie öffentlich wird:** Der Schritt *Answers for bestpractices.dev* von `scripts/check.sh`, `blueprint.py best-practices --verify`, scheitert ohne Netz an einem Kriterium, das die Seite nicht kennt, einem Status, wo `.bestpractices.json` einen gibt, einem eigenen Kriterium ohne beides, einem anderen Status als Met, Unmet oder N/A, einem N/A, das das Kriterium nicht erlaubt, Met ohne den Link, den es braucht, einem Link, der nicht https nutzt, einem Link auf eine Datei oder Überschrift, die der Checkout nicht hat, einer Begründung, die für einen Link zu lang ist, und einer Kopie der Worte von `.bestpractices.json`. `--verify --fix` entfernt einen Status Met und eine Kopie, was der Fix-Bot committet; Worte, die nicht mehr stimmen, bemerkt er nicht ([Entscheidung 1088](../decisions/1088-a-repository-keeps-its-own-answers-of-bestpractices-dev-in-a-file-of-the-project.md)).
- **Die Lizenz:** Die `license` des Eintrags ist die eine Antwort, die keine der beiden Dateien gibt und die der Bot doch vergleicht: mit dem `SPDX-License-Identifier` der Annotation aller Dateien, `path = "**"`, in `REUSE.toml`, gleich in welcher Schreibung. Weicht sie ab, gibt ihr das Issue eine eigene Zeile, die `REUSE.toml` nennt, und der Link von passing schlägt sie vor und erzwingt sie mit `overrides=license`. Ohne diese Annotation wird die Lizenz nicht verglichen.
- **Nur lesend:** Der Bot schreibt den Eintrag nie und braucht kein Secret; die übrigen Antworten, die keine der beiden Dateien gibt, bleiben, wie die Seite sie hat, und werden nie verglichen ([Entscheidung 1046](../decisions/1046-a-bot-notices-a-stale-entry-on-bestpractices-dev.md)).

**Wie:** `links.yml`, `blueprint.py best-practices`, `.github/bestpractices.project.toml`.

## Was die Bots kosten

Jeder Bot startet von einem Ereignis, etwa einem Merge in `main`, einem Pull Request oder dem Ende einer Prüfung. Ein Merge, den Auto-Merge mit dem Token eines Workflows macht, startet keinen Workflow, also mergen Renovate, die Updates von Dependabot für den Dev-Container, der Release-Bot und der Branch-Bot als Release-App, und jeder Merge in `main` ist ein Push, der den Release-Bot und den Branch-Bot sofort startet:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/what-starts-the-bots.de.dark.svg">
  <img src="../images/diagrams/what-starts-the-bots.de.svg" alt="Was die Bots startet: Renovate, die Updates von Dependabot, der Release-Bot und der Branch-Bot mergen als Release-App, und eine Person als sie selbst, denn ein Merge mit dem Token eines Workflows startete keinen Workflow. So ist jeder Merge in main ein Push, der den Release-Bot und den Branch-Bot sofort startet; sie halten den Release-Pull-Request aktuell und bringen den nächsten Pull Request auf den neuesten Stand. Nur ein Ereignis, das GitHub verloren hat, wartet auf die Zeitpläne, wenige Läufe am Tag, die GitHub ausführt, wie es kann, oft Stunden zu spät, und jede Nacht startet der Bot-Health-Bot einen Workflow, dessen Zeitplan GitHub verpasst hat.">
</picture>

- **Zeitpläne sind nur ein Sicherheitsnetz:** GitHub führt sie aus, wie es kann, oft Stunden zu spät und manchmal gar nicht. Vom 7. bis 12. Oktober 2026 führte es den stündlichen Zeitplan des Release-Bots des Blueprints 21-mal statt etwa 117-mal aus, und keiner von 279 geplanten Läufen dieses Bots machte ein Release. Vom 8. bis 21. Dezember führte es das Renovate des Blueprints 35-mal aus, von 168 Malen, die fällig waren.
- **Darum so wenige:** Der Release-Bot sieht nach seinem Zeitplan einmal am Tag nach und der Branch-Bot alle sechs Stunden, und der Bot-Health-Bot startet einen Workflow, dessen Zeitplan GitHub verpasst hat. Kein Zeitplan startet zur vollen Stunde, wenn GitHub am meisten zu starten hat, und kein Kommentar eines Workflows verspricht eine Zeit ([Entscheidung 0033](../decisions/0033-schedules-are-only-a-safety-net.md), englisch).
- **Läufe pro Woche:** Die Zeitpläne eines Projekts starten 72 bis 84 Läufe pro Woche, zehn bis zwölf am Tag, wo sie vorher etwa 540 starteten. Ein Test hält jede Art von Projekt bei höchstens zwölf am Tag. In einem Repository eines anderen Eigentümers als dem des Blueprints kommt Renovate dazu, als eigener Workflow oder, ganz ohne diese Läufe, als Mend-Renovate-App.

| Workflow | Zeitplan, in UTC | Läufe pro Woche |
| --- | --- | --- |
| Update branches | alle sechs Stunden | 28, vorher 336 |
| Release | jeden Tag, zwischen 02:00 und 03:00 | 7, vorher 168 |
| Bot health, Findings, Issue lifecycle | jeden Tag | 21 |
| Property tests, in Python- und Home-Assistant-Projekten | jeden Tag | 7 |
| Chrome Web Store, in einer Chrome-Erweiterung | jeden Tag | 7 |
| Das neueste Python, Node oder PHP | dreimal pro Woche | 3 |
| Die Scanner, das Aufräumen, die Einstellungen, der Blueprint-Bot und die anderen wöchentlichen Läufe | je einmal pro Woche | 16 bis 18 |
| Zusammen | | 72 bis 84, vorher etwa 540 |
| Renovate, mit `renovate_runner` als `self` | alle zwei Stunden | 84 zusätzlich |

- **Eigene Zeiten:** Die Repositorys eines Eigentümers teilen sich die Runner des Kontos, 20 auf einmal mit GitHub Free. Mit den Zeiten des Blueprints in jedem kamen die wöchentlichen Jobs aller zusammen an: Am 24. Oktober 2026 starteten die Mutationstests von fünf Repositorys innerhalb von sieben Minuten, und die Pull Requests jedes Repositorys warteten bis zu 41 Minuten auf einen Runner.
- **Ein Platz für jedes:** Jedes Repository hat einen eigenen Platz: der Blueprint 0, jedes Repository [des Verzeichnisses](https://github.com/Dennis-Otto/repo-blueprint/blob/main/.github/fleet.toml) seinen Platz im Rollout und jedes andere einen Platz aus dem Hash seines Namens.
- **Nach seinem Platz verschoben:** Die Vorlage verschiebt jeden wöchentlichen Zeitplan der Workflows des Blueprints um so viele Tage und jeden Zeitplan um 8 Minuten für jeden, innerhalb seiner Stunde. So laufen die schweren wöchentlichen Jobs zweier Repositorys, deren Plätze innerhalb einer Woche liegen, nie in derselben Stunde eines Tages: CodeQL, die SBOM, die Mutationstests, die Links, OSV-Scanner und die Scorecard. Jeder Job behält seine Stunde, sodass die Scanner weiter vor der täglichen Durchsicht der Befunde fertig sind.
- **Ab Platz 7 wiederholen sich die Tage:** Das siebte Repository des Verzeichnisses, repo-pager, hat die Tage des Blueprints 56 Minuten später, und das achte, promptline, die von dennis-otto.github.io 3 Minuten früher. Keines der beiden hat Mutationstests.
- **Runner:** Der wöchentliche Lauf der Mutationstests nimmt zwei Runner auf einmal, ein Pull Request vier. Die Templates des Issue-Assistenten behalten ihre Zeiten, die sich im Issue-Assistenten ändern (Entscheidung 0083).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/when-the-schedules-of-a-repository-run.de.dark.svg">
  <img src="../images/diagrams/when-the-schedules-of-a-repository-run.de.svg" alt="Wann die Zeitpläne eines Repositorys laufen: Der Blueprint hat Platz 0, ein Repository des Verzeichnisses seinen Platz im Rollout, jedes andere Repository einen Platz aus dem Hash seines Eigentümers und Namens. Jeder wöchentliche Zeitplan verschiebt sich um so viele Tage, jeder Zeitplan um 8 Minuten für jeden innerhalb seiner Stunde, sodass die schweren wöchentlichen Jobs zweier Repositorys auf den Plätzen 0 bis 6 nie eine Stunde eines Tages teilen.">
</picture>

- **Der Blueprint:** Seine eigenen Zeitpläne kommen auf 424 Läufe pro Woche, mit dem stündlichen Blick des Sync-Bots des Issue-Assistenten (168), Renovate für jedes Repository (84) und dem Dashboard (84), die in einem öffentlichen Repository nichts kosten.
- **Private Repositorys:** Ein privates Repository mit GitHub Free hat 2.000 Minuten Actions im Monat, und GitHub rundet jeden Job auf eine ganze Minute auf.
  - Die Zeitpläne eines Projekts und die Läufe, die sie starten, kommen auf etwa 20 Läufe am Tag, etwa 600 im Monat. Jeder Lauf eines geplanten Bots auf `main` startet danach einen kurzen Lauf des Bot-Health-Bots; ein Lauf nach einem Push oder einem anderen Workflow und ein Bot von Ereignissen nur nach einem Fehlschlag ([Entscheidung 1456](../decisions/1456-a-pass-after-a-push-waits-for-the-nightly-look.md), [Entscheidung 0176](../decisions/0176-the-bots-of-events-start-the-bot-health-bot-after-a-failure.md), englisch).
  - Renovate als Workflow des Repositorys ist zwölfmal am Tag fällig, jedes Mal ein bis zwei Minuten, dazu sein Lauf des Bot-Health-Bots: bis zu etwa 1.000 Minuten im Monat, wenn GitHub alle startete. Die Mend-Renovate-App, die Antwort `mend`, verbraucht keine.
  - Jeder erfolgreiche Lauf von Issue lifecycle startet einen kurzen Job von Unreleased fixes, der die erledigten Issues schließt, deren Fix kein Release ergibt ([Entscheidung 1234](../decisions/1234-an-issue-whose-every-fix-makes-no-release-closes-at-once.md), englisch).
  - Die Prüfungen der Pull Requests kosten mehr als all das; die Entscheidungen [0009](../decisions/0009-run-a-check-only-where-it-can-change-a-result.md) und [0027](../decisions/0027-few-jobs-that-each-run-several-checks.md) (englisch) halten die Zahl ihrer Jobs klein.

## Dashboard

![Das Dashboard: eine Tabelle mit jedem öffentlichen Repository des Eigentümers, seiner Art, dem Release des Blueprints, auf dem es steht, seinem Release, seinem nächsten Release, seinen Pull Requests und dem Zustand von CI, CodeQL, Release, Prüfung, Website, Einstellungen, Findings, Links, Mutationstests und Renovate mit seinem Scorecard, und eine zweite Tabelle mit der Gesundheit jedes Repositorys: Abdeckung, gefangene Mutanten, Releases in 90 Tagen, die erste Antwort eines Menschen, die Dauer der CI und die Verspätung der geplanten Läufe](../images/dashboard.png)

[Das Dashboard](https://dennis-otto.github.io/repo-blueprint/dashboard/) zeigt jedes öffentliche Repository des Eigentümers auf einen Blick:

- **Der Blueprint:** das Release des Blueprints, auf dem es steht, und den Pull Request des Blueprint-Bots, der es aktualisiert, in der Farbe seiner Prüfungen.
- **Releases:** sein letztes Release und den Pull Request des nächsten.
- **Pull Requests:** seine offenen Pull Requests und die mit Konflikten.
- **Workflows:** den letzten Lauf seiner wichtigsten Workflows auf `main`, darunter den Docs-Workflow, der die Website baut und, außer im Blueprint, veröffentlicht, die Mutationstests und im Blueprint Renovate, wobei ein Lauf, den GitHub übersprungen hat, nicht zählt und die Prüfung des Releases die neuere aus ihrem wöchentlichen Lauf und ihrem Job im Lauf ist, der das letzte Release gemacht hat.
- **Scorecard:** sein OpenSSF Scorecard.
- **Zustand:** Eine zweite Tabelle zeigt, jeweils mit einem Pfeil, wenn sich der Wert seit einer Woche bewegt hat:
  - die Zeilenabdeckung und den Anteil der Mutanten, die die Tests fangen, oder ✘ mit dem Lauf, wo keiner bekannt ist und der letzte Lauf scheiterte
  - über 90 Tage die stabilen Releases und im Median die Zeit bis zur ersten Antwort eines Menschen, nicht eines Bots, auf ein Issue von jemand anderem
  - im Median die Dauer der CI
  - über 7 Tage im Median die Verspätung, mit der GitHub die geplanten Läufe startete, nur für Zeitpläne, deren Zeiten 12 Stunden oder mehr auseinanderliegen: Von einem häufigeren lässt GitHub die meisten Läufe aus, sodass sich ein Lauf seiner Zeit nicht zuordnen lässt
- **Gebaut und veröffentlicht:** Der Dashboard-Workflow baut es alle zwei Stunden und nach einer Änderung des Changelogs mit `dashboard.py` und veröffentlicht es auf GitHub Pages, unter der Website des Blueprints, die diese Dokumentation ist. Lässt sich der Verlauf des veröffentlichten Dashboards nicht lesen, scheitert der Lauf, und die Website behält ihre Seite und ihre Trends statt eines Verlaufs von einem Tag; ein Bericht eines Repositorys, der sich nicht lesen lässt, lässt nur diesen einen Wert aus. Es zeigt nur, was ohnehin öffentlich ist, keine Findings des Code Scannings und keine Alerts von Dependabot.

**Das Dashboard führt zurück zur Website:** Seine erste Zeile verlinkt die Startseite der Website und diesen Abschnitt, der seine Spalten erklärt, und der Name jedes Repositorys bleibt sichtbar, während eine Tabelle auf dem Handy seitlich scrollt. Sein Kopf gibt Suchmaschinen und der Vorschau eines geteilten Links eine Beschreibung, seinen Titel und das Bild oben, nennt seine Adresse als die kanonische und übernimmt das Icon der Website; der Dashboard-Workflow fügt `dashboard/` der `sitemap.xml` der Website hinzu, mit `dashboard.py --sitemap site/sitemap.xml`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/how-the-dashboard-reaches-its-readers.de.dark.svg">
  <img src="../images/diagrams/how-the-dashboard-reaches-its-readers.de.svg" alt="Wie das Dashboard seine Leser erreicht: Alle zwei Stunden, nach einer Änderung des Changelogs und auf Abruf führt der Dashboard-Workflow dashboard.py aus, das liest, was GitHub von jedem öffentlichen Repository des Eigentümers zeigt: seine Releases, Pull Requests, Läufe und Berichte und sein Scorecard, und einmal in der Woche fragt es die Codesuche von GitHub nach den öffentlichen Repositorys anderer Eigentümer, die mit dem Blueprint gebaut sind. Es schreibt die Seite und daneben dieselben Daten als repos.json, die Gesundheit jedes Tages als history.json, die 30 neuesten Releases als Atom-Feed releases.atom und die Repositorys anderer Eigentümer als made-with.json. GitHub Pages veröffentlicht sie unter Adressen, die bleiben, und ein Job nach der Veröffentlichung fragt jede Datei ab. Menschen lesen die Seite, die Website des Eigentümers liest repos.json, und Feedreader folgen releases.atom.">
</picture>

**Die Daten des Dashboards bleiben unter ihren Adressen,** für die Website des Eigentümers, die daraus die Version und die Zahlen jedes Projekts zeigt, für Feedreader und für eigene Skripte, auch wenn sich die Seite ändert. GitHub Pages liefert sie von der Website des Blueprints aus, ohne Token und ohne ein Limit der API von GitHub:

- [`dashboard/`](https://dennis-otto.github.io/repo-blueprint/dashboard/) oder `dashboard/index.html`: die Seite.
- [`dashboard/repos.json`](https://dennis-otto.github.io/repo-blueprint/dashboard/repos.json): was die Seite zeigt, als JSON. Ein Wert, der nicht bekannt oder nicht da ist, ist `null`.
  - Oben: sein `schema`, jetzt `1`, das eine Änderung erhöht, die ein Feld wegnimmt oder seine Bedeutung ändert; wann es entstand, `generated`; der Eigentümer, `owner`; das letzte Release des Blueprints, `blueprint`; und `repos`, die Repositorys nach Namen.
  - Jedes Repository: sein `name`, sein voller Name `repo` (Eigentümer/Name), `url`, `description`, `homepage` und `stars`, seine Art, `kind`, und das Release des Blueprints, auf dem es steht, `blueprint`.
  - Sein offenes Update des Blueprint-Bots, `update`: `target`, `number`, `url` und der Zustand seiner Prüfungen, `state`.
  - Sein `release`, der Tag, an dem es erschien, `released`, und seine `release_url`, sein `next_release` und die Adresse seines Release-Pull-Requests, `next_url`, seine `pulls` und `conflicts`.
  - Die Datei seines CI-Workflows, `ci`, und die letzten Läufe seiner Workflows, `runs`, nach den Namen der Spalten, jeder mit `state`, `url` und seinem Start, `started`; seine `scorecard`.
  - Sein Zustand, `health`: die Abdeckung, `coverage`, und der Mutation-Score, `mutation`, in Prozent, die Zahl der Releases der letzten 90 Tage, `releases`, im Median die Stunden bis zur ersten Antwort auf ein Issue von jemand anderem, `answer_hours`, die Minuten seiner CI, `ci_minutes`, und die Minuten, um die GitHub seine geplanten Läufe zu spät startete, `schedule_minutes`.
- [`dashboard/history.json`](https://dennis-otto.github.io/repo-blueprint/dashboard/history.json): die Gesundheit, `health`, jedes Repositorys für jeden der letzten 120 Tage, mit der die Pfeile der Seite vergleichen.
- [`dashboard/releases.atom`](https://dennis-otto.github.io/repo-blueprint/dashboard/releases.atom): die 30 neuesten Releases aller Repositorys, ohne Vorabversionen, als Atom-Feed, jedes mit den ersten 500 Zeichen seiner Notes; die Seite nennt ihn in ihrem Kopf, sodass ein Feedreader ihn über die Adresse der Seite findet.
- [`dashboard/made-with.json`](https://dennis-otto.github.io/repo-blueprint/dashboard/made-with.json): die Liste *Also made with the blueprint*: ihr `schema`, jetzt `1`; wann sie entstand, `generated`; wann die Codesuche lief, die sie fand, `searched`; das Topic `opt_out`, das ein Repository von ihr fernhält; und in `repos`, nach Namen, jedes Repository mit `name`, seinem vollen Namen `repo` (Eigentümer/Name), `url`, seiner Art `kind` und dem Release des Blueprints, auf dem es steht, `blueprint`, `null`, wo es nicht bekannt ist.

Nach jeder Bereitstellung fragt der Job *ask the published website*, der kein Token hat, jede der fünf ab und scheitert, wenn eine fehlt oder etwas anderes enthält.

**Auch mit dem Blueprint gebaut:** Das Dashboard listet auch die öffentlichen Repositorys anderer Eigentümer, die mit dem Blueprint gebaut sind, jedes mit seiner Art und dem Release des Blueprints, auf dem es steht.

- **Von einer Suche gefunden:** Der erste Lauf nach sieben Tagen fragt die Codesuche von GitHub nach der `.copier-answers.yml` im Wurzelverzeichnis eines Repositorys, die den Blueprint nennt, und behält ein Repository nur, wo seine Antworten sagen, dass es vom Blueprint stammt, über `gh:`, HTTPS oder SSH, und GitHub es als öffentlich zeigt, als keinen Fork und nicht archiviert.
- **Bei jedem Lauf geprüft:** Jeder Lauf dazwischen prüft jedes Repository der Liste erneut, sodass eines, das das Topic `repo-blueprint-unlisted` bekommt, privat oder archiviert wird, die Liste binnen zwei Stunden verlässt, und nach einer Umbenennung zeigt sie den neuen Namen.
- **Rate-Limits:** Das eigene Token des Jobs durchsucht ganz GitHub ohne eine Berechtigung dafür; nach einer oder zwei Suchen in einer Minute antwortet GitHub mit 429 und den Sekunden, die zu warten sind, und die Anfrage wartet so lange, bis zu 90 Sekunden, bevor sie es noch einmal versucht. Lehnt GitHub die Suche trotzdem ab, prüft der Lauf stattdessen die bisherige Liste, und der nächste Lauf sucht erneut.
- **Einzeln beurteilt:** Jedes Repository wird für sich beurteilt: Eines, über das GitHub nichts sagt, verlässt die Liste, bis eine Suche es wieder findet, und nur ein Rate-Limit behält seinen alten Eintrag; die Seite sagt es, und der Lauf warnt. Eine Liste des veröffentlichten Dashboards, die sich nicht lesen lässt, lässt den Lauf scheitern, wie seine Historie, damit eine gescheiterte Suche keine leere Liste veröffentlicht. Die Liste hält höchstens 100 Repositorys, eine Seite der Suche ([Entscheidung 0121](../decisions/0121-the-dashboard-lists-other-owners-repositories-with-an-opt-out-topic.md)).

Jeden Montag veröffentlicht der Workflow Weekly report in den [Discussions](https://github.com/Dennis-Otto/repo-blueprint/discussions), was die öffentlichen Repositorys des Eigentümers in der letzten Kalenderwoche in UTC, von Montag 00:00 bis zum nächsten Montag 00:00, veröffentlicht, gemergt und behoben haben, mit den Summen der Suche von GitHub: ihre Releases, gemergten Pull Requests und die Updates darunter, geöffnete und geschlossene Issues, fehlgeschlagene Läufe auf `main` und die mittlere Dauer ihrer CI (`weekly.py`). Zu welcher Stunde GitHub den Lauf auch startet, und ob Bot health oder ein Mensch ihn später in der Woche noch einmal startet, die Woche bleibt dieselbe: Zwei Berichte nacheinander schließen genau aneinander an, ohne doppelt gezählte und ohne fehlende Stunde, und ein zweiter Lauf findet den Bericht der Woche unter den Discussions von General und veröffentlicht nichts. Wie das Dashboard berichtet er nur, was öffentlich ist.
