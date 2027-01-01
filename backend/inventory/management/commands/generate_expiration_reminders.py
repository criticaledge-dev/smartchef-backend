from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from inventory.models import InventoryItem, Reminder
from inventory.reminders import generate_for_user


class Command(BaseCommand):
    help = "Generate due in-app inventory reminders. Safe to repeat."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=UUID)

    def handle(self, user_id=None, **options):
        accounts = get_user_model().objects.filter(is_active=True)
        if user_id:
            accounts = accounts.filter(pk=user_id)
            if not accounts.exists():
                raise CommandError("No active account found.")
        else:
            dated = InventoryItem.objects.filter(expiration_date__isnull=False).order_by()
            pending = Reminder.objects.filter(read_at=None).order_by()
            accounts = accounts.filter(Q(pk__in=dated.values("user_id")) | Q(pk__in=pending.values("user_id")))
        instant = timezone.now()
        added = removed = users = 0
        for user in accounts.order_by("pk").only("pk").iterator(chunk_size=200):
            new, stale = generate_for_user(user, instant=instant)
            added += new
            removed += stale
            users += 1
        self.stdout.write(f"users={users} created={added} invalidated={removed}")
