from django.core.management.base import BaseCommand

from nutrition.services.history import capture
from profiles.models import UserProfile


class Command(BaseCommand):
    help = "Capture current profile data only. Never reconstruct historical calculations."

    def handle(self, **options):
        created = skipped = 0
        for user_id in UserProfile.objects.values_list("user_id", flat=True).iterator():
            _, added, reason = capture(user_id, "backfill")
            created += added
            skipped += reason is not None
        self.stdout.write(f"Snapshots created: {created}. Unsupported profiles: {skipped}.")
