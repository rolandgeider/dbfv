from django.db import migrations

CODENAMES = ['view_mailtemplate', 'change_mailtemplate', 'delete_mailtemplate']


def grant(apps, schema_editor):
    """Bundesverband edits the mail texts. User accounts are not touched."""
    from django.contrib.auth.management import create_permissions

    # Permissions of a new model normally appear only after migrate.
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    group = Group.objects.filter(name='Bundesverband').first()
    if group is None:  # fresh install: the groups fixture carries the rights
        return
    group.permissions.add(*Permission.objects.filter(
        content_type__app_label='mails', codename__in=CODENAMES))


def revoke(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    group = Group.objects.filter(name='Bundesverband').first()
    if group is not None:
        group.permissions.remove(*Permission.objects.filter(
            content_type__app_label='mails', codename__in=CODENAMES))


class Migration(migrations.Migration):
    dependencies = [
        ('mails', '0001_initial'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [migrations.RunPython(grant, revoke)]
