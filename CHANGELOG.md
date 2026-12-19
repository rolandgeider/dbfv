# Changelog

Alle nennenswerten Änderungen an diesem Projekt werden hier dokumentiert.

Format angelehnt an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/).

## [Unreleased]

REST-API für Landesverbände mit Antrags-, Zahlungs- und Abrechnungsflow,
Mailvorlagen und optionales Design 2.0. Beitrag des DBFV NRW; ersetzt die
PRs #157, #158 und #170. Update einer bestehenden Installation:
`MIGRATION.md`. Technische Doku: `API.md`, Überblick: `API-README.md`.

### Hinzugefügt

- REST-API unter `/api/v1/` (Django REST Framework) mit OpenAPI-Schema,
  Swagger-UI und ReDoc. Authentifizierung per API-Key (`ScopedAPIKey`), jedes
  Recht ein eigenes Flag: Landesverbände, Bundeszugriff, Antragsanlage je
  Lizenzart, Zahlungen, Lizenzprüfung, Export, Rohdaten, sensible Daten,
  generisches Schreiben, IP-Freigabe.
- Lizenzprüfung `POST /api/v1/licenses/lookup/` (zwei Identifikatoren, Antwort
  nur „gültig ja/nein“) und Export `GET /api/v1/licenses/valid/`.
- Anträge aller vier Lizenzarten über `POST /api/v1/submissions/<art>/`,
  idempotent über `external_reference`, mit optionalem Zahlungsvermerk und den
  bisherigen Benachrichtigungsmails; Zahlung nachträglich melden, Stand eigener
  Anträge abfragen.
- Abrechnung selbst kassierender Landesverbände: Meldung der Überweisung per
  API, Bestätigung durch den DBFV auf der Seite „Abrechnung Landesverbände“
  (Filter nach Zeitraum, CSV-Export). Schalter je Key, bezahlte Anträge
  sofort zu bewilligen (Standard aus).
- API-Key-Anträge über das Formular `/api-key/anfrage`; der Bundesverband
  bewilligt im Django-Admin, der Key geht einmalig per Mail raus.
  Schlüsselwechsel überträgt die Anträge auf den neuen Key.
- Statusmails an den Landesverband (Bewilligung, Ablehnung, Abrechnung,
  gesperrter Key).
- Mailvorlagen: Betreff und Text aller automatischen Mails im Menü
  „Mailvorlagen“ bearbeitbar, mit Vorschau, Testmail und Zurücksetzen. Nur
  Platzhalter, keine Template-Syntax. Solange nichts geändert ist, gehen die
  bisherigen Mails unverändert raus.
- Bankkonto für Starter- und Kampfrichterlizenzen je Bundesland einstellbar;
  die bisher fest programmierten Konten (NRW, Berlin) werden übernommen.
- Design 2.0 (`DBFV_UI_DESIGN = 'v2'`, Standard aus): mehrstufige
  Antragsformulare, Studioauswahl mit Suche, überarbeitete Listen und
  Detailseiten, mobil nutzbar.
- Django-Admin unter `/admin/`, für Staff und die Gruppe Bundesverband;
  Benutzer, Gruppen und Profile nur für Staff.
- Zugriffsverlauf der API (`APIAccessLog`) und Befehl
  `purge_api_access_log` zum Aufräumen (`API_ACCESS_LOG_DAYS`, Standard 180).

### Geändert

- Django 5.1 → 5.2 LTS (5.1 bekommt keine Sicherheitsupdates mehr). Zwei in
  5.2 geänderte deutsche Texte bleiben über `locale/de` wie bisher.
- Bezahlte API-Anträge sind löschgeschützt (Ablehnen statt Löschen);
  Bankkonten und Bundesländer lassen sich im Admin nicht löschen.
- „Email nochmal verschicken“ nur noch per POST mit CSRF-Token.
- HTTPS-Härtung (HSTS, sichere Cookies, Sicherheits-Header) als Opt-in über
  `DJANGO_SECURE=1`; ohne den Schalter bleiben die Header wie bisher.

### Behoben (auch auf `master`)

- Kampfrichteranträge waren für jeden angemeldeten Nutzer einsehbar (IDOR).
- CSV-/TSV-Exporte gegen Formel-Injection in Tabellenprogrammen geschützt.
- Schnellsuche in den Antragslisten seit jQuery 4 defekt (`jquery.tokeninput`).
- Studio-Antrag bearbeiten ergab Fehler 500 (doppeltes `get_absolute_url`).
- Kampfrichterantrag ohne E-Mail-Adresse ließ den Mailversand scheitern.
- Kampfrichter-PDF hieß `Starterlizenz-<Nr>.pdf`.
- `pip install .` brach ab (`[tool.setuptools] packages = []`).

### Unverändert

- Die Web-Abläufe des Bundesverbands (Prüfen, Bewilligen, PDF-Versand,
  Rechte) bleiben gleich; das bisherige Design ist Standard. Sichtbar neu sind
  nur die Menüpunkte „Abrechnung Landesverbände“, „Mailvorlagen“,
  „API-Key-Anträge“ und „API-Keys“, die Kontospalten bei den Bundesländern und
  bei API-Anträgen die Angaben zu Zahlung und Abrechnung.
- Keine Migration ändert Benutzerkonten. `DEBUG`- und `ALLOWED_HOSTS`-Standard
  unverändert.
