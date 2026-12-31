from csv import Error as CSVError
from zipfile import BadZipFile

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from ingredients.importer import import_usda
from ingredients.usda import ARCHIVE, VERSION


class Command(BaseCommand):
    help = "Import USDA SR Legacy April 2018 CSV ZIP, defaulting to 500 varied foods."

    def add_arguments(self, parser):
        parser.add_argument("--archive", default="/data/" + ARCHIVE)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--batch-size", type=int, default=250)
        selection = parser.add_mutually_exclusive_group()
        selection.add_argument("--limit", type=int, default=500)
        selection.add_argument("--all", action="store_true")
        selection.add_argument("--fdc-id", help="Only import this exact SR Legacy FDC ID.")

    def handle(self, **options):
        dry = options["dry_run"]
        try:
            result = import_usda(options["archive"], dry_run=dry, batch_size=options["batch_size"],
                                 limit=None if options["all"] else options["limit"], fdc_id=options["fdc_id"])
        except (OSError, BadZipFile, CSVError, ValueError, DatabaseError) as error:
            raise CommandError(f"Import aborted, no changes saved: {error}") from error
        summary = " ".join(f"{key}={result[key]}" for key in
                           ("created", "linked", "updated", "unchanged", "skipped"))
        self.stdout.write(f"SR Legacy {VERSION} {'dry-run' if dry else 'import'}: {summary}")
