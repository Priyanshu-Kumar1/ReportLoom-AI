"""Create (or reset) a throw-away demo account for trying the app locally.

    python manage.py create_demo_user            # demo / Demo@12345
    python manage.py create_demo_user --username alice --password 'S0me-pass'
"""
import uuid

from django.core.management.base import BaseCommand

from authentication.models import User


class Command(BaseCommand):
    help = "Create or reset a demo user for local testing"

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo")
        parser.add_argument("--password", default="Demo@12345")
        parser.add_argument("--email", default="demo@reportloom.test")

    def handle(self, *args, **opts):
        user, created = User.objects.get_or_create(
            username=opts["username"], defaults={"id": uuid.uuid4(), "email": opts["email"]})
        user.email = opts["email"]
        user.set_password(opts["password"])
        user.save()
        self.stdout.write(self.style.SUCCESS(
            f"{'Created' if created else 'Reset'} user '{user.username}' (id {user.id}, email {user.email})"))
