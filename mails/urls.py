# Django
from django.urls import path

# dbfv
from mails.views import (
    mail_edit,
    mail_list,
)


urlpatterns = [
    path('', mail_list, name='mail-templates'),
    path('<slug:key>/', mail_edit, name='mail-template-edit'),
]
