"""Turns the delete protection of paid API applications into a message.

Paid API applications cannot be deleted (payment and settlement belong to
them), also not as a side effect of deleting a gym, a state or a technical
user. Without this, those delete pages would end in an error page."""
# Django
from django.contrib import messages
from django.db.models import ProtectedError
from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme

# dbfv
from submission.models import DELETE_PROTECTED_MESSAGE


class DeleteProtectionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not (isinstance(exception, ProtectedError)
                and exception.args and exception.args[0] == DELETE_PROTECTED_MESSAGE):
            return None
        messages.error(request, DELETE_PROTECTED_MESSAGE)
        back = request.META.get('HTTP_REFERER', '')
        if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
            back = '/'
        return HttpResponseRedirect(back)
