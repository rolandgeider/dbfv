"""
Text of an automatic mail as edited online by the Bundesverband.

A row exists only for a mail whose text was changed; without a row the mail
is sent exactly as before (see mails.render.compose).
"""
# Django
from django.conf import settings
from django.db import models


class MailTemplate(models.Model):
    key = models.CharField('Mail', max_length=60, unique=True)
    subject = models.CharField('Betreff', max_length=200)
    body = models.TextField('Text')
    updated_at = models.DateTimeField('Geändert am', auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name='Geändert von',
                                   null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')

    class Meta:
        verbose_name = 'Mailvorlage'
        verbose_name_plural = 'Mailvorlagen'
        ordering = ['key']

    def __str__(self):
        return self.key
