# Update auf den Stand mit REST-API

Diese Anleitung beschreibt das Update einer laufenden Installation vom
bisherigen `master` auf diesen Stand. Die Abläufe des Bundesverbands
(Anträge prüfen, bewilligen, PDFs) bleiben gleich, und ohne ausgestellten
API-Key nimmt die API nichts an. Sofort nach dem Update sichtbar sind:

- der Django-Admin unter `/admin/` (Staff-Konten und Gruppe Bundesverband),
- das öffentliche Antragsformular für API-Keys unter `/api-key/anfrage`
  (Mail an die Verwalter-Adressen),
- die API-Dokumentation unter `/api/v1/docs/`,
- neue Menüpunkte für den Bundesverband: „Abrechnung Landesverbände“,
  „Mailvorlagen“ und die Admin-Seiten für API-Keys,
- zwei Kontospalten in der Liste der Bundesländer.

Was sich im Detail ändert, steht im `CHANGELOG.md`.

Dauer: etwa 15 Minuten, davon wenige Sekunden Ausfall beim Neustart.

## 1. Vorher

Datenbank sichern. MySQL/MariaDB führt Schemaänderungen nicht in einer
Transaktion aus; bricht eine Migration mittendrin ab, hilft nur das Backup.

```
mysqldump --single-transaction -u <user> -p <datenbank> > dbfv-vor-update.sql
```

Bei SQLite reicht eine Kopie der Datenbankdatei.

Den aktuellen Stand notieren, um notfalls zurückzukehren:

```
git rev-parse HEAD > ../dbfv-vor-update.commit
```

## 2. Code und Pakete

```
git pull
pip install .          # oder: uv sync --group prod
```

Bei `uv sync` unbedingt `--group prod` angeben: `mysqlclient` steht nur in
dieser Gruppe, ein einfaches `uv sync` entfernt es, und die Anwendung kommt
nicht mehr an MySQL/MariaDB.

Neu dazu kommen `djangorestframework`, `djangorestframework-api-key`,
`django-filter` und `drf-spectacular`. Django geht von 5.1 auf 5.2 (LTS);
5.1 bekommt seit Dezember 2025 keine Sicherheitsupdates mehr.

Die JavaScript-Pakete (`submission/static/package.json`) ändern sich nicht,
`yarn install` ist nicht nötig.

## 3. Datenbank

```
python manage.py migrate
```

Die Migrationen legen nur neue Tabellen und Felder an (API-Keys,
Key-Anträge, Zugriffsverlauf, Zahlungs- und Abrechnungsfelder an den
Anträgen, alle mit Standardwerten). Bestehende Daten und Benutzerkonten
werden nicht verändert. Die bisher fest programmierten Bankkonten (NRW und
Berlin) werden in die neuen Felder der Bundesländer übernommen, danach sind
sie unter „Bundesländer“ änderbar; jeder Antrag zeigt dasselbe Konto wie
vorher. Zusätzlich entsteht die Gruppe „API“, und die
Gruppe „Bundesverband“ bekommt das Recht, die neuen Seiten „Abrechnung
Landesverbände“ und „Mailvorlagen“ zu nutzen. Die Mailvorlagen-Tabelle startet
leer: alle Mails gehen wie bisher raus, bis jemand einen Text ändert.

Getestet auf MariaDB 10.11, auch mit einer älteren `utf8`-Datenbank (Django 5.2 verbindet sich standardmäßig mit `utf8mb4`).

## 4. Statische Dateien

Nur wenn in der lokalen `settings.py` ein `STATIC_ROOT` gesetzt ist:

```
python manage.py collectstatic --no-input
```

Ohne `STATIC_ROOT` (Vorgabe in `settings_global.py` ist `''`) bricht der
Befehl ab; dann den Schritt überspringen. Geändert hat sich
`jquery.tokeninput.js` (die Schnellsuche in den Antragslisten war seit dem
Update auf jQuery 4 kaputt); die Datei kommt mit `git pull` und wird so
ausgeliefert wie die übrigen statischen Dateien bisher.

Neu sind die Dateien des Django-Admins (CSS/JS aus dem Django-Paket). Die
Anwendung selbst liefert unter gunicorn keine Dateien unter `/static/` aus
(nur `runserver` mit `DEBUG = True` tut das). Ohne `collectstatic` bzw. einen
Webserver, der diese Dateien bereitstellt, funktioniert `/admin/`, erscheint
aber ohne Gestaltung. Die Swagger-UI unter `/api/v1/docs/` lädt ihre Dateien
standardmäßig vom CDN (jsDelivr) und ist davon nicht betroffen.

## 5. Einstellungen

An der lokalen `settings.py` muss nichts geändert werden. Optional, je nach
Betrieb:

| Einstellung | Wann |
| --- | --- |
| `DBFV_TRUSTED_PROXY_COUNT=1` (Umgebungsvariable) | Wenn ein Reverse-Proxy (Caddy, nginx, Traefik) vor der Anwendung steht. Sonst sieht die API nur die IP des Proxys, und IP-Freigaben an API-Keys greifen nie. |
| `CACHES` mit gemeinsamem Backend, z. B. `DatabaseCache` | Bei mehreren gunicorn-Workern, damit die Rate-Limits für alle Worker gemeinsam gelten. |
| `DBFV_UI_DESIGN = 'v2'` | Nur wenn das neue Design gewünscht ist. Standard ist das bisherige. |
| `DJANGO_SECURE=1` (Umgebungsvariable) | Nur wenn HTTPS vor der Anwendung sicher terminiert wird; schaltet HSTS, sichere Cookies, HTTPS-Weiterleitung und zusätzliche Sicherheits-Header (u. a. `X-Frame-Options`) ein. Ohne den Schalter sind die Header wie bisher. |

Für den Versand der API-Keys per Mail werden die vorhandenen
Mail-Einstellungen genutzt.

Der Zugriffsverlauf der API (`APIAccessLog`) wird nicht von selbst kleiner.
Einmal täglich per Cron aufrufen:

```
python manage.py purge_api_access_log
```

Der Befehl löscht Einträge, die älter als `API_ACCESS_LOG_DAYS` (Standard 180)
Tage sind.

## 6. Neustart und kurzer Test

Anwendung neu starten (gunicorn, Apache o. ä.). Danach:

1. Unter „Bundesländer“ prüfen, ob NRW und Berlin die erwarteten Konten
   zeigen.
2. Als Bundesverband anmelden: Antragslisten, ein Antrag, Bewilligen wie
   gewohnt. Unter „Administration“ gibt es den neuen Punkt „Abrechnung
   Landesverbände“ (leer, solange kein Verband per API abrechnet) und unter
   „Emails“ den Punkt „Mailvorlagen“ (alle Mails auf „Standard“).
3. In einer Antragsliste die Schnellsuche ausprobieren.
4. `/admin/` aufrufen. Der Admin war bisher nicht eingebunden. Konten der
   Gruppe Bundesverband kommen ohne weitere Einstellung hinein und sehen
   dort API-Key-Anträge, API-Keys, Zugriffe, Abrechnung, Bundesländer und
   Bankverbindungen (auch über das Menü „Administration“). Benutzer, Gruppen
   und Profile bleiben dort Staff-Konten vorbehalten.
5. `python manage.py check` meldet keine Fehler.

## 7. Erster API-Key

Ein Landesverband beantragt den Zugang unter `/api-key/anfrage`. Im
bisherigen Design ist die Seite nirgends verlinkt (damit die Oberfläche
gleich bleibt); die Adresse bekommt der Verband direkt vom DBFV. Im neuen
Design steht der Link im Footer. Der DBFV bekommt eine Mail, der Antrag
steht unter Administration → „API-Key-Anträge“. Die Aktion „Bewilligen“
legt den Key an und schickt ihn einmalig per Mail an den
Ansprechpartner. Alternativ lässt sich ein Key direkt im Admin unter
„API-Keys“ anlegen. Details: `API-README.md` (für Verband und
Geschäftsstelle), `API.md` (technisch).

## Zurück zum alten Stand

Die Migrationen lassen sich zurückdrehen, solange der neue Code noch
ausgecheckt ist:

```
python manage.py migrate mails zero
python manage.py migrate api zero
python manage.py migrate rest_framework_api_key zero
python manage.py migrate submission 0015
git checkout $(cat ../dbfv-vor-update.commit)
```

Danach die Pakete des alten Stands installieren. `pip install .` scheitert
dort (der alten `pyproject.toml` fehlt `[tool.setuptools] packages = []`),
eine `requirements.txt` gibt es nicht. Stattdessen:

```
uv sync --group prod
```

oder mit pip die Abhängigkeiten direkt aus der `pyproject.toml`:

```
python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > ../alt-requirements.txt
pip install -r ../alt-requirements.txt
pip uninstall -y djangorestframework djangorestframework-api-key django-filter drf-spectacular
```

`collectstatic` wie in Schritt 4 nur, wenn `STATIC_ROOT` gesetzt ist. Danach
die Anwendung neu starten.

Dabei geht verloren:

- alle API-Daten (Keys, Key-Anträge, Zugriffsverlauf, Zahlungs- und
  Abrechnungsvermerke an den Anträgen),
- alle geänderten Mailvorlagen (die Tabelle wird gelöscht, der alte Code
  verschickt wieder die fest eingebauten Texte),
- die Bankkonten-Zuordnung der Bundesländer: die Felder werden gelöscht, der
  alte Code nutzt wieder die fest programmierten Konten für NRW und Berlin.
  Nach dem Update unter „Bundesländer“ geänderte oder neu zugeordnete Konten
  gelten also nicht mehr.

Alle übrigen Daten bleiben unverändert. Im Zweifel das Backup aus Schritt 1
einspielen.
