from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from accounts.models import RoleChoices


class Command(BaseCommand):
    help = "Creates the 7 default MIS role groups."

    def handle(self, *args, **options):
        for role_value, role_label in RoleChoices.choices:
            group, created = Group.objects.get_or_create(name=role_value)
            status = "Created" if created else "Already exists"
            self.stdout.write(self.style.SUCCESS(f"{status}: {role_value} ({role_label})"))
            