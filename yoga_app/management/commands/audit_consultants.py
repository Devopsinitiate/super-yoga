"""
Audit consultant biographies for identity mismatches.

Bios are rich text and often start with a pasted profile block such as
"Name: Dr. Jane Doe / Profession: ...". When a bio was copy-pasted onto the
wrong record, the page then publishes another practitioner's credentials under
this consultant's name — a credibility and compliance problem.

Usage:
    python manage.py audit_consultants
    python manage.py audit_consultants --clear-mismatched
"""
import json
import re
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from yoga_app.models import Consultant
from yoga_app.templatetags.app_filters import plain_text

NAME_IN_BIO = re.compile(r"\bName\s*:\s*([A-Z][A-Za-z.'-]*(?:\s+[A-Z][A-Za-z.'-]*){0,3})")
TITLES = {"dr", "dr.", "mr", "mr.", "mrs", "mrs.", "ms", "ms.", "prof", "prof."}
FIELD_LABELS = {
    "profession", "education", "experience", "specialization", "specialisation",
    "qualification", "qualifications", "biography", "about", "contact", "email",
    "phone", "address", "expertise", "role",
}


def _normalise(name: str) -> set[str]:
    parts = re.findall(r"[a-z]+", name.lower())
    return {part for part in parts if part not in TITLES}


def _clean_detected(name: str) -> str:
    words = [w for w in name.split() if w.lower().strip(".:") not in FIELD_LABELS]
    return " ".join(words)


class Command(BaseCommand):
    help = "Report (and optionally clear) consultant bios that name a different person."

    def add_arguments(self, parser):
        parser.add_argument(
            "--clear-mismatched",
            action="store_true",
            help="Clear the bio of mismatched records (a JSON backup is written first).",
        )

    def handle(self, *args, **options):
        mismatches = []

        for consultant in Consultant.objects.all().order_by("id"):
            bio_names = [
                _clean_detected(name)
                for name in NAME_IN_BIO.findall(plain_text(consultant.bio))
            ]
            bio_names = [name for name in bio_names if name]
            if not bio_names:
                continue
            record_parts = _normalise(consultant.name)
            if all(not (_normalise(found) & record_parts) for found in bio_names):
                mismatches.append((consultant, bio_names[0]))

        if not mismatches:
            self.stdout.write(self.style.SUCCESS("All consultant bios match their records."))
            return

        for consultant, found in mismatches:
            self.stdout.write(
                self.style.WARNING(
                    f"[{consultant.pk}] {consultant.name!r}: bio names {found!r}"
                )
            )

        if not options["clear_mismatched"]:
            self.stdout.write(
                "\nRe-run with --clear-mismatched to clear these bios "
                "(backup written to BASE_DIR)."
            )
            return

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = Path(settings.BASE_DIR) / f"consultant_bio_backup_{stamp}.json"
        backup = [
            {"id": c.pk, "name": c.name, "bio": c.bio, "detected_name": found}
            for c, found in mismatches
        ]
        backup_path.write_text(json.dumps(backup, indent=2, ensure_ascii=False), encoding="utf-8")

        for consultant, _found in mismatches:
            consultant.bio = ""
            consultant.save(update_fields=["bio", "updated_at"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Cleared {len(mismatches)} bio(s). Backup: {backup_path}"
            )
        )
