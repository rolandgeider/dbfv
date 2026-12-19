"""
All automatic mails of the system, as shown in the editor "Mailvorlagen".

Each mail: who gets it and when, its placeholders (with an example for the
preview) and its standard text. For mails that existed before the editor
the standard text reproduces the old mail exactly (tested in mails.tests);
the API mails were written new.
"""
# Standard Library
from dataclasses import (
    dataclass,
    field,
)


GROUP_SUBMISSIONS = 'Neue Anträge'
GROUP_PDF = 'Lizenz-PDF'
GROUP_HINTS = 'Hinweise an den DBFV'
GROUP_ACCOUNT = 'Benutzerkonto'
GROUP_KEYS = 'API-Zugang'
GROUP_ASSOCIATIONS = 'Landesverbände (API)'
GROUPS = [GROUP_SUBMISSIONS, GROUP_PDF, GROUP_HINTS, GROUP_ACCOUNT, GROUP_KEYS,
          GROUP_ASSOCIATIONS]


@dataclass
class Mail:
    key: str
    group: str
    label: str
    recipients: str
    trigger: str
    subject: str
    body: str
    placeholders: dict = field(default_factory=dict)  # name -> (description, example)
    required: tuple = ()

    def examples(self):
        return {name: example for name, (_, example) in self.placeholders.items()}


# --- Placeholders used by several mails -------------------------------------

P_NUMBER = ('Antragsnummer', '4711')
P_NAME = ('Name des Antragstellers (Nachname, Vorname)', 'Mustermann, Max')
P_FIRST = ('Vorname', 'Max')
P_LAST = ('Nachname', 'Mustermann')
P_YEAR = ('Kalenderjahr der Lizenz', '2027')
P_FEE = ('Gebühr in Euro', '90')
P_PAYMENT = ('Zahlungsangaben, nur wenn eine Zahlung registriert ist (API-Anträge), sonst leer',
             '\n\nZahlung:\n* Status:           Bezahlt\n* Betrag:           90,00 €\n'
             '* Methode:          stripe\n* Referenz:         NRW-ORDER-1\n'
             '* Registriert am:   16. Dezember 2026 10:00\n* Hinweis:          -\n')
P_SEAL = ('Gruß am Ende', 'Ihr DBFV e. V.')

BANK_EXAMPLE = (
    '\nBitte überweisen Sie den Teilnahmebeitrag innerhalb von 5 Tagen\n'
    'an das folgende Konto:\n\n'
    '* Betrag:           90EUR\n'
    '* Verwendungszweck: Starterlizenz 4711\n'
    '                    Mustermann, Max\n'
    '* Begünstigter:     DBFV e. V.\n'
    '* IBAN:             DE00 0000 0000 0000 0000 00\n'
    '* BIC:              XXXXDEXX (Beispielbank)\n'
    '                    Nur bei Auslandsüberweisung nötig!\n')
P_BANK = ('Bankverbindung mit Betrag und Verwendungszweck. Nur in der Mail an den '
          'Antragsteller und nur, solange nicht bezahlt; sonst leer', BANK_EXAMPLE)


def _details(example):
    return ('Alle Angaben des Antrags als Liste (Name, Adresse, Studio …)', example)


# --- Neue Anträge (bisherige Texte) -----------------------------------------

def _new_submission(key, label, heading, details_example, bank=True, gap='\n\n'):
    placeholders = {
        'antragsnummer': P_NUMBER,
        'lizenzart': ('Art der Lizenz', label),
        'name': P_NAME,
        'gebuehr': P_FEE,
        'antragsdaten': _details(details_example),
        'zahlung': P_PAYMENT,
    }
    body = f'{heading}\n{"-" * len(heading)}\n\n{{antragsdaten}}{{zahlung}}\n'
    if bank:
        placeholders['ueberweisung'] = P_BANK
        body = f'{heading}\n{"-" * len(heading)}\n\n{{antragsdaten}}{{zahlung}}{gap}{{ueberweisung}}'
        body += '' if key == 'judge_new' else '\n'
    return Mail(
        key=key, group=GROUP_SUBMISSIONS, label=label,
        recipients='Geschäftsstelle (Manager-Adressen), Studio bzw. Landesverband, Antragsteller',
        trigger='Ein Antrag wird gestellt (Webformular oder API).',
        subject='Neue {lizenzart} beantragt von {name}',
        body=body, placeholders=placeholders,
    )


STARTER_DETAILS = ('Details:\n* Antragsnummer:         4711\n* Name:                  Mustermann\n'
                   '* Vorname:               Max\n* Geburtsdatum:          1. Mai 1990\n'
                   '* Adresse:               Musterweg 1, Köln, 50667\n…')

MAILS_LIST = [
    _new_submission('starter_new', 'Starterlizenz', 'Eine neue Starterlizenz wurde beantragt',
                    STARTER_DETAILS),
    _new_submission('international_new', 'Internationaler Start',
                    'Internationaler Start wurde beantragt', STARTER_DETAILS),
    _new_submission('gym_new', 'Studiolizenz', 'Eine neue Studiolizenz wurde beantragt',
                    'Details:\n* Antragsnummer: 4711\n* Name:          Studio Muster\n…',
                    bank=False),
    _new_submission('judge_new', 'Kampfrichterlizenz',
                    'Eine neue Kampfrichterlizenz wurde beantragt',
                    'Details:\n* Antragsnummer: 4711\n* Name:          Mustermann\n…',
                    gap='\n\n\n'),
]

# --- Lizenz-PDF (bisherige Texte, inklusive Schreibweise) -------------------

PDF_PLACEHOLDERS = {
    'nachname': P_LAST, 'vorname': P_FIRST, 'name': P_NAME, 'jahr': P_YEAR,
    'antragsnummer': P_NUMBER,
}


def _pdf_mail(key, label, blank_line):
    return Mail(
        key=key, group=GROUP_PDF, label=label,
        recipients='Antragsteller (bei API-Anträgen die im Antrag angegebene Adresse)',
        trigger='Der Antrag wird bewilligt; die Lizenz hängt als PDF an.',
        subject=f'{label} {{jahr}}',
        body=('Sehr geeehrte Dame, sehr geehrter Herr {nachname},\n'
              f'{blank_line}\n'
              f'mit dieser E-Mail erhalten Sie ihre beantragte {label} des DBFV e. V. für\n'
              'das Kalenderjahr {jahr}.\n\n'
              'Wir wünschen Ihnen eine gute Vorbereitung und viel Spaß und Erfolg bei der\n'
              'Teilnahme an unseren Meisterschaften.\n\n'
              'Ihr DBFV e. V.\n        '),
        placeholders=PDF_PLACEHOLDERS,
    )


MAILS_LIST += [
    _pdf_mail('starter_pdf', 'Starterlizenz', '        '),
    _pdf_mail('judge_pdf', 'Kampfrichterlizenz', ''),
]

# --- Hinweise an den DBFV (bisherige Texte) ---------------------------------

GYM_PLACEHOLDERS = {
    'studio_nr': ('Nummer des Studios', '12'),
    'studio_name': ('Name des Studios', 'Studio Muster'),
    'bundesland': ('Bundesland des Studios', 'Nordrhein-Westfalen'),
    'antragsnummer': P_NUMBER,
    'name': P_NAME,
}


def _no_gym_mail(key, label, what):
    return Mail(
        key=key, group=GROUP_HINTS, label=f'Studio ohne E-Mail ({label})',
        recipients='Geschäftsstelle (Manager-Adressen)',
        trigger=f'Eine {label} wird für ein Studio ohne E-Mail-Adresse beantragt.',
        subject='Studio hat keine Emailadresse',
        body=(f'{what} wurde für ein Studio beantragt, dass\n'
              'keine Emailadresse im System hinterlegt hat.\n\n'
              '* Nr.:        {studio_nr}\n'
              '* Name:       {studio_name}\n'
              '* Bundesland: {bundesland}\n'),
        placeholders=GYM_PLACEHOLDERS,
    )


MAILS_LIST += [
    _no_gym_mail('starter_no_gym_email', 'Starterlizenz', 'Eine Starterlizenz'),
    _no_gym_mail('international_no_gym_email', 'internationale Lizenz',
                 'Eine internationale Lizenz'),
]

# --- Benutzerkonto (Django-Standardtext) ------------------------------------

MAILS_LIST.append(Mail(
    key='password_reset', group=GROUP_ACCOUNT, label='Passwort zurücksetzen',
    recipients='Benutzer, der das Zurücksetzen angefordert hat',
    trigger='Jemand fordert auf der Anmeldeseite ein neues Passwort an.',
    subject='Passwort auf {seite} zurücksetzen',
    body=('\nDiese E-Mail wurde aufgrund einer Anfrage zum Zurücksetzen des Passworts auf '
          'der Website {seite} versendet.\n\n'
          'Bitte öffnen Sie folgende Seite, um Ihr neues Passwort einzugeben:\n\n'
          '{link}\n\n'
          'Der Benutzername, falls vergessen: {benutzername}\n\n'
          'Vielen Dank, dass Sie unsere Website benutzen!\n\n'
          'Das Team von {seite}\n\n\n'),
    placeholders={
        'seite': ('Name der Website', 'lizenzen.dbfv.de'),
        'link': ('Link zum Festlegen des neuen Passworts (Pflicht)',
                 'https://lizenzen.dbfv.de/user/password/reset/check/MQ/abc123/'),
        'benutzername': ('Benutzername', 'maxmuster'),
    },
    required=('link',),
))

# --- API-Zugang (neu geschrieben) -------------------------------------------

REQUEST_PLACEHOLDERS = {
    'antragsnummer': ('Nummer des Key-Antrags', '7'),
    'organisation': ('Organisation', 'DBFV NRW e. V.'),
    'ansprechpartner': ('Ansprechpartner', 'Erika Muster'),
    'email': ('E-Mail des Ansprechpartners', 'it@nrw.example'),
    'benachrichtigung': ('Adresse für Statusmails', 'geschaeftsstelle@nrw.example'),
    'telefon': ('Telefon', '0221 123456'),
    'landesverbaende': ('Beantragte Landesverbände', 'Nordrhein-Westfalen'),
    'server_ips': ('Erlaubte Server-IPs', '203.0.113.10'),
    'rechte': ('Beantragte Rechte als Liste',
               '  - Starterlizenzen anlegen\n  - Zahlungen registrieren'),
    'verwendungszweck': ('Verwendungszweck laut Antrag', 'Lizenzverkauf im NRW-Shop'),
}
SIGNATURE = 'Mit freundlichen Grüßen\nDBFV e. V.\n'
AUTOMATIC = 'Diese Nachricht wurde automatisch vom Antragssystem des DBFV verschickt.\n'

MAILS_LIST += [
    Mail(
        key='api_key_request', group=GROUP_KEYS, label='Neuer Key-Antrag (an den DBFV)',
        recipients='Geschäftsstelle (Manager-Adressen)',
        trigger='Ein Verband stellt unter /api-key/anfrage einen Antrag auf einen API-Key.',
        subject='Neuer API-Key-Antrag: {organisation}',
        body=('Guten Tag,\n\n'
              'über das Antragssystem ist ein Antrag auf einen API-Zugang eingegangen '
              '(Nr. {antragsnummer}).\n\n'
              'Organisation:     {organisation}\n'
              'Ansprechpartner:  {ansprechpartner}\n'
              'E-Mail:           {email}\n'
              'Benachrichtigung: {benachrichtigung}\n'
              'Telefon:          {telefon}\n'
              'Landesverbände:   {landesverbaende}\n'
              'Server-IPs:       {server_ips}\n\n'
              'Beantragte Rechte:\n{rechte}\n\n'
              'Verwendungszweck:\n{verwendungszweck}\n\n'
              'Bitte prüfen und entscheiden Sie den Antrag unter '
              '„Administration > API-Key-Anträge“.\n\n' + AUTOMATIC),
        placeholders=REQUEST_PLACEHOLDERS,
    ),
    Mail(
        key='api_key_request_confirmation', group=GROUP_KEYS,
        label='Eingangsbestätigung Key-Antrag',
        recipients='Ansprechpartner aus dem Antrag',
        trigger='Direkt nach dem Absenden des Key-Antrags.',
        subject='Ihr API-Key-Antrag Nr. {antragsnummer} ist eingegangen',
        body=('Guten Tag {ansprechpartner},\n\n'
              'vielen Dank für Ihren Antrag auf einen Zugang zur API des '
              'DBFV-Antragssystems. Er ist unter der Nummer {antragsnummer} bei uns '
              'eingegangen.\n\n'
              'Organisation:   {organisation}\n'
              'Landesverbände: {landesverbaende}\n\n'
              'Beantragte Rechte:\n{rechte}\n\n'
              'Wir prüfen den Antrag. Nach der Bewilligung erhalten Sie den API-Key in '
              'einer separaten E-Mail an diese Adresse.\n\n' + SIGNATURE),
        placeholders=REQUEST_PLACEHOLDERS,
    ),
    Mail(
        key='api_key_request_rejected', group=GROUP_KEYS, label='Key-Antrag abgelehnt',
        recipients='Ansprechpartner aus dem Antrag',
        trigger='Der DBFV lehnt einen Key-Antrag ab.',
        subject='Ihr API-Key-Antrag Nr. {antragsnummer}',
        body=('Guten Tag {ansprechpartner},\n\n'
              'Ihr Antrag auf einen API-Zugang (Nr. {antragsnummer}, {organisation}) wurde '
              'leider nicht bewilligt.\n\n'
              'Bei Fragen wenden Sie sich bitte direkt an den DBFV.\n\n' + SIGNATURE),
        placeholders=REQUEST_PLACEHOLDERS,
    ),
]

KEY_PLACEHOLDERS = {
    'anrede': ('„Guten Tag“ mit Name des Ansprechpartners, falls bekannt',
               'Guten Tag Erika Muster'),
    'bezeichnung': ('Bezeichnung des Keys', 'DBFV NRW e. V. (Antrag 7)'),
    'praefix': ('Präfix des Keys (erkennt den Key, ohne ihn zu verraten)', 'AbCd1234'),
    'landesverbaende': ('Landesverbände des Keys', 'Nordrhein-Westfalen'),
}

MAILS_LIST += [
    Mail(
        key='api_key_issued', group=GROUP_KEYS, label='API-Key ausgestellt',
        recipients='Ansprechpartner des Keys',
        trigger='Der DBFV bewilligt einen Key-Antrag oder legt im Admin einen Key an.',
        subject='Ihr API-Zugang zum DBFV-Antragssystem ({praefix})',
        body=('{anrede},\n\n'
              'Ihr Zugang zur API des DBFV-Antragssystems ist eingerichtet.\n\n'
              'API-Key:              {api_key}\n'
              'Bezeichnung:          {bezeichnung}\n'
              'Präfix:               {praefix}\n'
              'Landesverbände:       {landesverbaende}\n'
              'Gültig bis:           {gueltig_bis}\n'
              'Erlaubte IPs:         {erlaubte_ips}\n'
              'Benachrichtigungen an: {benachrichtigung}\n\n'
              'Rechte:\n{rechte}\n\n'
              'Senden Sie bei jeder Anfrage den Header\n'
              'Authorization: Api-Key <Ihr Key>\n'
              'Die Dokumentation finden Sie im Antragssystem unter /api/v1/docs/.\n\n'
              'Wichtig: Diese E-Mail ist die einzige Stelle, an der der Key im Klartext '
              'steht. Bitte bewahren Sie ihn sicher auf und geben Sie ihn nicht weiter. '
              'Bei Verlust oder Verdacht auf Missbrauch sperren wir ihn und stellen einen '
              'neuen aus.\n\n' + SIGNATURE),
        placeholders={
            **KEY_PLACEHOLDERS,
            'api_key': ('Der Key im Klartext (Pflicht: steht nur in dieser Mail)',
                        'AbCd1234.XyZ…'),
            'gueltig_bis': ('Ablaufdatum oder „unbegrenzt“', '31.12.2027 23:59'),
            'erlaubte_ips': ('Erlaubte IPs oder „alle“', '203.0.113.10'),
            'benachrichtigung': ('Adresse für Statusmails', 'geschaeftsstelle@nrw.example'),
            'rechte': ('Rechte als Liste', '  - Starterlizenzen anlegen\n'
                                          '  - Zahlungen registrieren'),
        },
        required=('api_key',),
    ),
    Mail(
        key='api_key_revoked', group=GROUP_KEYS, label='API-Key gesperrt',
        recipients='Benachrichtigungsadresse des Keys',
        trigger='Der DBFV sperrt einen Key.',
        subject='DBFV-Antragssystem: API-Key {praefix} gesperrt',
        body=('{anrede},\n\n'
              'der DBFV hat Ihren API-Key {praefix} ({bezeichnung}) gesperrt. Anfragen mit '
              'diesem Key werden ab sofort abgelehnt.\n\n'
              'Wenn Sie den Zugang weiter benötigen, wenden Sie sich bitte an den DBFV oder '
              'beantragen Sie unter /api-key/anfrage einen neuen Key.\n\n' + AUTOMATIC),
        placeholders=KEY_PLACEHOLDERS,
    ),
]

# --- Landesverbände (neu geschrieben) ---------------------------------------

MAILS_LIST += [
    Mail(
        key='api_status', group=GROUP_ASSOCIATIONS, label='Stand eines API-Antrags geändert',
        recipients='Benachrichtigungsadresse des Keys (Verband)',
        trigger='Der DBFV bewilligt, lehnt ab, setzt zurück oder löscht einen API-Antrag, '
                'bestätigt einen Geldeingang oder nimmt ihn zurück.',
        subject='DBFV-Antragssystem: {anzahl} – {ereignis_kurz}',
        body=('Guten Tag,\n\n'
              'am {datum} hat sich im DBFV-Antragssystem der Stand Ihrer API-Anträge '
              'geändert (Key {praefix}, {bezeichnung}):\n\n'
              '{ereignis}\n\n'
              '{antraege}\n\n'
              'Den aktuellen Stand können Sie jederzeit über die API abfragen:\n'
              'GET /api/v1/submissions/status/?license_type=…&external_reference=…\n\n'
              + AUTOMATIC),
        placeholders={
            'anzahl': ('„Antrag“ oder „3 Anträge“', 'Antrag'),
            'ereignis_kurz': ('Was passiert ist, kurz', 'Bewilligt'),
            'ereignis': ('Was passiert ist, ausführlich',
                         'Bewilligt: die Lizenz ist gültig.'),
            'antraege': ('Betroffene Anträge als Liste (ohne Personendaten)',
                         '* Nr. 4711, Starterlizenz, Ihre Referenz NRW-ORDER-1'),
            'datum': ('Datum', '16.12.2026'),
            'praefix': KEY_PLACEHOLDERS['praefix'],
            'bezeichnung': KEY_PLACEHOLDERS['bezeichnung'],
        },
    ),
    Mail(
        key='settlement_reported', group=GROUP_ASSOCIATIONS,
        label='Überweisung an den DBFV gemeldet',
        recipients='Geschäftsstelle (Manager-Adressen)',
        trigger='Ein Verband meldet per API, dass er Gebühren an den DBFV überwiesen hat.',
        subject='{verband}: Überweisung an den DBFV für {anzahl} ({lizenzart})',
        body=('Guten Tag,\n\n'
              '{verband} hat eine Überweisung an den DBFV gemeldet.\n\n'
              'Verwendungszweck: {verwendungszweck}\n'
              'Datum:            {datum}\n'
              'Lizenzart:        {lizenzart}\n'
              'Anzahl:           {anzahl}\n'
              'Summe:            {summe}\n\n'
              'Enthaltene Anträge:\n{antraege}\n\n'
              'Bitte gleichen Sie den Eingang mit dem Kontoauszug ab und bestätigen Sie ihn '
              'hier:\n{link}\n\n' + AUTOMATIC),
        placeholders={
            'verband': ('Name des Keys (Verband)', 'DBFV NRW e. V. (Antrag 7)'),
            'verwendungszweck': ('Verwendungszweck der Überweisung',
                                 'NRW Sammelüberweisung 12/2026'),
            'datum': ('Datum der Überweisung', '15.12.2026'),
            'lizenzart': ('Lizenzart', 'Starterlizenzen'),
            'anzahl': ('„1 Antrag“ oder „2 Anträge“', '2 Anträge'),
            'summe': ('Summe', '180,00 €'),
            'antraege': ('Enthaltene Anträge als Liste',
                         '* Nr. 4711, Mustermann, Max (Referenz NRW-ORDER-1)\n'
                         '* Nr. 4712, Musterfrau, Erika (Referenz NRW-ORDER-2)'),
            'link': ('Link zur Seite „Abrechnung Landesverbände“',
                     'https://lizenzen.dbfv.de/abrechnung/?typ=starter&status=transferred'),
        },
    ),
    Mail(
        key='payment_registered', group=GROUP_ASSOCIATIONS,
        label='Zahlung nachträglich gemeldet',
        recipients='Geschäftsstelle (Manager-Adressen)',
        trigger='Ein Verband meldet per API die Zahlung für einen schon gestellten Antrag.',
        subject='{verband}: Antrag Nr. {antragsnummer} bezahlt',
        body=('Guten Tag,\n\n'
              '{verband} hat die Zahlung für einen Antrag gemeldet. Das Geld ist beim '
              'Verband eingegangen, nicht beim DBFV.\n\n'
              'Antrag:   Nr. {antragsnummer}, {name} ({lizenzart})\n'
              'Referenz: {referenz}\n'
              'Zahlung:  {zahlungsreferenz}, {datum}\n\n'
              '{naechster_schritt}\n{link}\n\n'
              'Die Überweisung an den DBFV meldet der Verband gesondert.\n\n' + AUTOMATIC),
        placeholders={
            'verband': ('Name des Keys (Verband)', 'DBFV NRW e. V. (Antrag 7)'),
            'antragsnummer': P_NUMBER,
            'name': P_NAME,
            'lizenzart': ('Lizenzart', 'Starterlizenzen'),
            'referenz': ('Referenz des Verbands', 'NRW-ORDER-1'),
            'zahlungsreferenz': ('Referenz der Zahlung', 'RE-2026-001'),
            'datum': ('Tag der Zahlung', '16.12.2026'),
            'naechster_schritt': (
                'Ob der Antrag automatisch bewilligt wurde oder noch bewilligt werden muss',
                'Der Antrag kann jetzt bewilligt werden:'),
            'link': ('Link zum Antrag', 'https://lizenzen.dbfv.de/starter/4711/'),
        },
    ),
]

MAILS = {mail.key: mail for mail in MAILS_LIST}
