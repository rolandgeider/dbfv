"""API error handling: out-of-range dates and protected deletes are client
errors, not a 500."""
# Django
from django.db.models import ProtectedError

# Third Party
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler


def handler(exc, context):
    response = exception_handler(exc, context)
    if response is None and isinstance(exc, ProtectedError):
        # e.g. deleting a gym that paid API applications belong to
        return Response({'detail': str(exc.args[0])}, status=status.HTTP_403_FORBIDDEN)
    if response is None and isinstance(exc, OverflowError):
        # e.g. received_at=0001-01-01T00:00:00 or ?payment_received_at=0001-...:
        # converting to UTC leaves the supported date range.
        return Response({'detail': 'Wert außerhalb des gültigen Bereichs (z. B. Datum).'},
                        status=status.HTTP_400_BAD_REQUEST)
    return response
