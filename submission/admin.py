# This file is part of the DBFV submission site
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License

# Django
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User

# dbfv
from submission.models import BankAccount, State, UserProfile


admin.site.register(UserProfile)


@admin.register(State)
class StateAdmin(admin.ModelAdmin):
    list_display = ('name', 'short_name', 'bank_account', 'starter_bank_account',
                    'judge_bank_account')
    list_editable = ('starter_bank_account', 'judge_bank_account')
    ordering = ('name',)

    def has_delete_permission(self, request, obj=None):
        # Deleting a state deletes its gyms and applications (CASCADE); the
        # classic interface has no delete either.
        return False


@admin.register(BankAccount)
class BankAccountAdmin(admin.ModelAdmin):
    list_display = ('pk', 'owner_name', 'iban', 'bank_name')

    def has_delete_permission(self, request, obj=None):
        # Deleting an account deletes every state using it and with them gyms
        # and applications (CASCADE); the classic interface has no delete either.
        return False

