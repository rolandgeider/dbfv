# API für Landesverbände – Überblick

Diese Datei beschreibt ohne technische Details, was die REST-API kann, wie
ein Antrag über sie läuft und was Bundesverband und Landesverband dabei
einstellen. Die technische Dokumentation steht in `API.md`.

## Worum es geht

Die API verbindet das Lizenzsystem mit den Webseiten berechtigter
Landesverbände. Ein Antrag, der dort eingeht, wird im Lizenzsystem angelegt;
das Lizenzsystem bleibt das führende System. Anträge, Zahlungsvermerke und
die bekannten Benachrichtigungsmails laufen weiter hier zusammen.

Damit kann ein Landesverband

- Lizenzanträge seiner Mitglieder direkt anlegen, statt sie per Mail oder
  Liste weiterzugeben,
- eine bei ihm eingegangene Zahlung am Antrag vermerken, wenn der
  Bundesverband das für seinen Key freischaltet,
- bei der Wettkampfanmeldung prüfen, ob ein Athlet eine gültige Lizenz hat
  (Antwort nur „gültig ja/nein“, keine Personendaten).

Ohne ausgestellten API-Key ist keine dieser Funktionen nutzbar.

## Rechte je API-Key

Jeder Key bekommt einzeln die Rechte, die er braucht. Ein Key gibt keine
Generalvollmacht.

| Recht | Bedeutung |
|---|---|
| `allowed_states` | Landesverbände, deren Daten der Key sehen und anlegen darf |
| `federal_access` | Bundes-/Systemzugriff über alle Landesverbände |
| `allow_submit_starter` | Starterlizenz-Anträge anlegen |
| `allow_submit_international` | Internationale Anträge anlegen |
| `allow_submit_gym` | Studio-/Vereinsanträge anlegen |
| `allow_submit_judge` | Kampfrichter-Anträge anlegen |
| `allow_register_payments` | Zahlungen am Antrag vermerken und an den DBFV abrechnen |
| `auto_approve_paid` | Als bezahlt gemeldete Anträge sofort bewilligen (Standard: aus, der DBFV bewilligt wie bisher) |
| `allow_lookup_licenses` | Einzelne Lizenz gezielt prüfen |
| `allow_lookup_all_states` | Prüfung auch für Athleten anderer Landesverbände (Gaststarter), Antwort weiter nur „gültig ja/nein“ |
| `allow_export_licenses` | Gültige Lizenzen als Liste exportieren (zusätzlich `sensitive_access`) |
| `allow_read_submissions` | Rohdaten der Anträge lesen |
| `sensitive_access` | Zugriff auf personen- und finanzbezogene Daten |
| `write_allowed` | Generisches Schreiben auf erlaubten Stammdaten |
| `allowed_ips` | Optional: nur bestimmte Server-IPs zulassen |

Die Grenze zwischen Landesverbänden setzt der Server durch: Ein NRW-Key sieht
keine Anträge aus Hessen, auch nicht über eine bekannte URL. Bundesweite Daten
(gemeinsames Bankkonto, Verwalter-Adressen, Mailversand) sind für
Landesverbands-Keys unsichtbar und unveränderbar.

Wer die Gebühr entgegennimmt, regelt weiterhin das Lizenzsystem: Das Konto
je Bundesland stellt der Bundesverband auf der Seite „Bundesländer“ ein. Die
API vermerkt eine beim Landesverband eingegangene Zahlung nur am Antrag.

## Ablauf eines Antrags

1. Der Athlet gibt seine Daten auf der Webseite des Landesverbands ein.
2. Die Webseite sendet den Antrag über die API an das Lizenzsystem, mit einer
   eigenen Referenz (`external_reference`). Wird dieselbe Referenz erneut
   gesendet, etwa nach einem Timeout, entsteht kein zweiter Antrag.
3. Das Lizenzsystem prüft Landesverband, Pflichtdaten, aktives Studio und die
   Zustimmung zu Regeln und Datenschutz und legt einen normalen Antrag an.
   Die API antwortet mit der Antragsnummer (sie steht auch im
   Verwendungszweck, z. B. „Starterlizenz 42“).
4. Ist die Zahlung schon eingegangen und darf der Key Zahlungen vermerken,
   steht sie am Antrag; die Überweisungsaufforderung entfällt dann.
   Bei Zahlung auf Rechnung meldet der Landesverband sie später
   (`/api/v1/submissions/payment/`).
5. Die bekannten Mails gehen an Verwalter, Landesverband, Studio und
   Antragsteller. Die Antragsliste und die Detailseite zeigen bei API-Anträgen
   Herkunft, Zahlung und Abrechnung.

Den Stand eines eigenen Antrags fragt der Landesverband über seine Referenz
ab (`/api/v1/submissions/status/`).

## Wer erfährt was

| Ereignis | DBFV | Landesverband (Benachrichtigungsadresse des Keys) |
| --- | --- | --- |
| Antrag per API | Mail wie bei Web-Anträgen, mit Zahlungsblock | – |
| Antrag sofort bewilligt (`auto_approve_paid`) | Mail „nichts zu tun“ | – (steht in der API-Antwort) |
| Zahlung nachträglich gemeldet | Mail „Antrag bezahlt“ | – (steht in der API-Antwort) |
| DBFV bewilligt, lehnt ab, setzt zurück, löscht | – | Mail |
| Landesverband meldet Überweisung an den DBFV | Mail mit Summe und Link | – |
| DBFV bestätigt Geldeingang oder nimmt ihn zurück | – | Mail |
| Key gesperrt | – | Mail |

Die Texte dieser Mails passt der Bundesverband unter „Mailvorlagen“ an.

## Abrechnung mit dem DBFV

Kassiert ein Landesverband die Gebühren selbst, meldet er über die API, welche
bezahlten Anträge er an den DBFV überwiesen hat (einzeln oder als
Sammelüberweisung). Der Bundesverband bestätigt den Eingang auf der Seite
„Abrechnung Landesverbände“; dort lässt sich nach Zeitraum filtern und als CSV
exportieren.

Bezahlte API-Anträge lassen sich nicht löschen, weil Zahlung und Abrechnung
daran hängen; stattdessen werden sie abgelehnt.

## Verwaltung durch den Bundesverband

- **Key-Anträge:** Ein Landesverband beantragt einen Key über das Formular
  `/api-key/anfrage`. Der Bundesverband bewilligt oder lehnt im Admin unter
  „API-Key-Anträge“ ab; bei Bewilligung geht der Key einmalig per Mail an den
  Ansprechpartner.
- **Keys:** Unter „API-Keys“ lassen sich Rechte ändern und Keys sperren. Beim
  Schlüsselwechsel übernimmt der neue Key die Anträge des alten (alten Key
  sperren, beide auswählen, Aktion „Anträge vom gesperrten auf den neuen Key
  übertragen“).
- **Zugriffsverlauf:** Unter „API-Zugriffe“ stehen Zeit, Key-Prefix, IP,
  Route und Ergebnis jedes Zugriffs. Nicht gespeichert werden der geheime
  Key, Formularinhalte, Zahlungsdaten und Suchparameter.

Mitglieder der Gruppe Bundesverband melden sich dafür am Admin an, ohne
Staff-Konto. Benutzerkonten, Gruppen und Rechte bleiben dort Staff-Benutzern
vorbehalten.

## Beispiel: Key für die Webseite eines Landesverbands

- `allowed_states`: der eigene Landesverband
- `federal_access`: aus
- `allow_submit_starter`: an
- `allow_register_payments`: an, wenn der Landesverband selbst kassiert
- `allow_lookup_licenses`: an (Prüfung bei der Wettkampfanmeldung)
- `allow_lookup_all_states`: an, damit auch Gaststarter geprüft werden können
- `allow_submit_gym`, `allow_submit_judge`, `allow_submit_international`:
  nur bei Bedarf
- `allow_export_licenses`, `allow_read_submissions`, `sensitive_access`: aus
- `allowed_ips`: wenn möglich auf den Server des Landesverbands begrenzen

## Vor dem produktiven Start zu klären

- Welche Zahlungsreferenz und welche `external_reference` der Landesverband
  je Bestellung verwendet.
- Als bezahlt gilt nur der Betrag der im System hinterlegten Gebühr (Starter
  90 EUR, Studio 30 EUR, International und Kampfrichter 20 EUR). Ändert sich
  eine Gebühr, muss sie im Lizenzsystem angepasst werden.
- Ob bezahlte Anträge sofort bewilligt werden (`auto_approve_paid`) oder wie
  bisher vom DBFV.
- Welche Server-IP der Key bekommt und wie oft Keys gewechselt werden.
