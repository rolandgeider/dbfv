"""
Page "Abrechnung Landesverbände" for the Bundesverband: paid API applications
of state associations that collect fees themselves (e.g. NRW), with what the
association reported (transferred to the DBFV) and the DBFV's confirmation of
receipt. Needs only the permissions, no admin access (no is_staff).
"""
# Standard Library
import csv
import datetime
import re
from urllib.parse import urlencode

# Django
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import (
    redirect,
    render,
)
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_http_methods

# dbfv
from api.settlements import (
    MODELS,
    NONE,
    RECEIVED,
    TRANSFERRED,
    amount_cents,
    confirm_received,
    reset_received,
    settlement_queryset,
)
from submission.views.generic_views import csv_safe


TYPE_LABELS = {
    'starter': 'Starterlizenzen',
    'international': 'Internationale Starts',
    'gym': 'Studiolizenzen',
    'judge': 'Kampfrichterlizenzen',
}
STATUS_LABELS = {
    TRANSFERRED: 'An DBFV überwiesen',
    RECEIVED: 'Beim DBFV eingegangen',
    NONE: 'Nicht abgerechnet',
}


def _euro(cents):
    euro, rest = divmod(cents, 100)
    return f'{euro:,}'.replace(',', '.') + f',{rest:02d} €'


def _date(value):
    try:
        day = parse_date(value or '')
    except ValueError:
        return None
    # The upper bound adds a day (date.max would overflow), and the first
    # days of year 1 cannot be converted to UTC.
    return day if day and 1 < day.year < 9999 else None


def _midnight(day):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def _half_years(today, count=4):
    """The last half years (newest first) as (label, first day, last day)."""
    year, half = today.year, 1 if today.month <= 6 else 2
    result = []
    for _ in range(count):
        start = datetime.date(year, 1 if half == 1 else 7, 1)
        end = datetime.date(year, 6, 30) if half == 1 else datetime.date(year, 12, 31)
        result.append((f'{half}. Halbjahr {year}', start, end))
        year, half = (year, 1) if half == 2 else (year - 1, 2)
    return result


def _csv_amount(cents):
    euro, rest = divmod(cents, 100)
    return f'{euro},{rest:02d}'


def _export(rows, license_type, start, end):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    period = f"{start or 'anfang'}_bis_{end or timezone.localdate()}"
    response['Content-Disposition'] = (
        f'attachment; filename=Abrechnung-{license_type}-{period}.csv')
    response.write('\ufeff')  # Excel opens UTF-8 with umlauts correctly
    writer = csv.writer(response, delimiter=';', quoting=csv.QUOTE_MINIMAL)
    writer.writerow(['Nr.', 'Lizenzart', 'Antragsteller', 'Bundesland', 'Referenz LV',
                     'Betrag (EUR)', 'Bezahlt am', 'Zahlungsreferenz',
                     'Überweisung an DBFV', 'Überwiesen am', 'Eingang DBFV', 'Stand'])
    for row in rows:
        s = row['submission']
        writer.writerow([
            s.pk, TYPE_LABELS[license_type], csv_safe(s.get_name), row['state'],
            csv_safe(s.external_reference), _csv_amount(amount_cents(s)),
            timezone.localtime(s.payment_received_at).date().isoformat() if s.payment_received_at else '',
            csv_safe(s.payment_reference), csv_safe(s.settlement_reference),
            s.settlement_transferred_at.isoformat() if s.settlement_transferred_at else '',
            s.settlement_received_at.isoformat() if s.settlement_received_at else '',
            row['status_label'],
        ])
    writer.writerow([])
    writer.writerow(['Summe', '', '', '', '',
                     _csv_amount(sum(amount_cents(r['submission']) for r in rows))])
    return response


def _state(submission):
    state = getattr(submission, 'state', None) or getattr(
        getattr(submission, 'gym', None), 'state', None)
    return state.short_name if state else ''


@login_required
@require_http_methods(['GET', 'POST'])
def settlement_overview(request):
    # Only the licence types the user may see (the group Bundesverband: all).
    allowed = [key for key in TYPE_LABELS
               if request.user.has_perm(f'api.view_settlement{key}')]
    if not allowed:
        raise PermissionDenied
    license_type = request.GET.get('typ')
    if license_type not in MODELS:
        license_type = allowed[0]
    wanted = request.GET.get('status', TRANSFERRED)
    if wanted not in STATUS_LABELS and wanted != 'alle':
        wanted = TRANSFERRED
    model = MODELS[license_type]
    # Rights per licence type, as in the admin.
    if not request.user.has_perm(f'api.view_settlement{license_type}'):
        raise PermissionDenied
    can_change = request.user.has_perm(f'api.change_settlement{license_type}')
    # Period: the day the association received the payment (licence sold).
    start, end = _date(request.GET.get('von')), _date(request.GET.get('bis'))
    base = settlement_queryset(model)
    # Datetime bounds instead of __date: MySQL needs no time zone tables.
    if start:
        base = base.filter(payment_received_at__gte=_midnight(start))
    if end:
        base = base.filter(payment_received_at__lt=_midnight(end + datetime.timedelta(days=1)))
    period = {key: value.isoformat() for key, value in (('von', start), ('bis', end)) if value}

    if request.method == 'POST':
        if not can_change:
            messages.error(request, 'Sie dürfen Eingänge nicht bestätigen.')
        else:
            ids = [i for i in request.POST.getlist('ids') if re.fullmatch(r'[0-9]{1,10}', i)]
            selected = base.filter(pk__in=ids)
            if not selected.exists():
                messages.warning(request, 'Bitte mindestens einen Antrag auswählen.')
            elif request.POST.get('action') not in ('confirm', 'reset'):
                messages.error(request, 'Unbekannte Aktion.')
            elif request.POST.get('action') == 'reset':
                count = reset_received(selected)
                messages.info(request, f'Eingangsbestätigung für {count} Anträge zurückgenommen.')
            else:
                count = confirm_received(selected)
                messages.success(request, f'Eingang für {count} Anträge bestätigt.')
        query = urlencode({'typ': license_type, 'status': wanted, **period})
        return redirect(f"{reverse('settlement-overview')}?{query}")

    queryset = base if wanted == 'alle' else base.filter(settlement_status=wanted)
    rows = [{
        'submission': s,
        'state': _state(s),
        'amount': _euro(amount_cents(s)),
        'status_label': STATUS_LABELS.get(s.settlement_status, s.settlement_status),
    } for s in queryset.order_by('settlement_transferred_at', 'pk')]
    if request.GET.get('export') == 'csv':
        return _export(rows, license_type, start, end)
    counts = {key: base.filter(settlement_status=key).count() for key in STATUS_LABELS}
    return render(request, 'api/settlement_overview.html', {
        'rows': rows,
        'total': _euro(sum(amount_cents(r['submission']) for r in rows)),
        'license_type': license_type,
        'types': [(key, label) for key, label in TYPE_LABELS.items() if key in allowed],
        'wanted': wanted,
        'statuses': [(key, label, counts[key]) for key, label in STATUS_LABELS.items()],
        'can_change': can_change,
        'RECEIVED': RECEIVED,
        'start': start,
        'end': end,
        'period_query': ('&' + urlencode(period)) if period else '',
        'half_years': _half_years(timezone.localdate()),
    })
