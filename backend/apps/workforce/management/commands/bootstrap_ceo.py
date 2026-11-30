from getpass import getpass
import os
import sys

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.contrib.auth.password_validation import validate_password

from apps.accounts.models import Department, Role, User


def ensure_structure():
    """Departments, roles and permission grants — never demo people or records."""
    from apps.accounts.models import RolePermission
    from apps.accounts.seed import DEPARTMENTS, ROLES

    for slug, label, initials, home, order in DEPARTMENTS:
        Department.objects.get_or_create(
            slug=slug, defaults={"label": label, "initials": initials, "home_view": home, "order": order}
        )
    for spec in ROLES:
        role, _ = Role.objects.get_or_create(
            slug=spec["slug"],
            defaults={"label": spec["label"], "scope": spec["scope"],
                      "is_director": spec.get("is_director", False),
                      "mfa_required": spec.get("mfa_required", True), "order": spec["order"]},
        )
        for area, level in spec["perms"].items():
            RolePermission.objects.get_or_create(role=role, area=area, defaults={"level": level})


class Command(BaseCommand):
    help = (
        "Create the first CEO account on a fresh Prolithica OS installation. "
        "With --from-env, read PROLITHICA_CEO_EMAIL and PROLITHICA_CEO_PASSWORD instead of "
        "prompting (for hosts without a terminal, such as Render): it creates that CEO, or "
        "resets the password of an existing account with that email and restores CEO access."
    )

    def add_arguments(self, parser):
        parser.add_argument("--from-env", action="store_true",
                            help="Read the CEO email and password from environment variables.")

    def handle(self, *args, **options):
        if options.get("from_env"):
            return self.from_env()
        if User.objects.filter(is_superuser=True).exists() or User.objects.filter(role__is_director=True).exists():
            self.stdout.write("A CEO account already exists; no account was changed.")
            return
        if not sys.stdin.isatty():
            raise CommandError("Run bootstrap_ceo in an interactive terminal to securely set the CEO email and password.")
        email = input("CEO work email: ").strip().lower()
        try:
            validate_email(email)
        except ValidationError as exc:
            raise CommandError("Enter a valid work email address.") from exc
        if User.objects.filter(email__iexact=email).exists():
            raise CommandError("That email already belongs to an account. Use the existing CEO account or resolve the account first.")
        password = getpass("Choose a CEO password: ")
        confirm = getpass("Confirm the CEO password: ")
        if password != confirm:
            raise CommandError("The passwords did not match.")
        try:
            validate_password(password, User(email=email, display_name="Company CEO"))
        except ValidationError as exc:
            raise CommandError("Choose a stronger password: " + " ".join(exc.messages)) from exc
        department, _ = Department.objects.get_or_create(
            slug="ceo", defaults={"label": "Executive office", "initials": "CEO", "home_view": "dashboard"}
        )
        role, _ = Role.objects.get_or_create(
            slug="director", defaults={"label": "Chief Executive Officer", "scope": "company", "is_director": True}
        )
        role.is_director = True
        role.scope = "company"
        role.save(update_fields=["is_director", "scope"])
        User.objects.create_superuser(
            email=email, password=password, display_name="Chief Executive Officer",
            job_title="Chief Executive Officer", department=department, role=role,
        )
        self.stdout.write(self.style.SUCCESS("CEO account created. Sign in with the email and password you entered."))

    def from_env(self):
        """Non-interactive CEO setup and recovery. Never fails the deploy it runs in."""
        from django.utils import timezone
        from apps.core.audit import record

        email = os.environ.get("PROLITHICA_CEO_EMAIL", "").strip().lower()
        password = os.environ.get("PROLITHICA_CEO_PASSWORD", "")
        if not email:
            self.stdout.write("bootstrap_ceo: PROLITHICA_CEO_EMAIL not set; nothing to do.")
            return
        try:
            validate_email(email)
        except ValidationError:
            self.stderr.write("bootstrap_ceo: PROLITHICA_CEO_EMAIL is not a valid email; no account changed.")
            return
        user = User.objects.filter(email__iexact=email).first()
        if not password:
            return self.setup_link(email, user)
        try:
            validate_password(password, user or User(email=email, display_name="Company CEO"))
        except ValidationError as exc:
            self.stderr.write("bootstrap_ceo: PROLITHICA_CEO_PASSWORD is too weak (" + " ".join(exc.messages)
                              + "); no account changed.")
            return

        ensure_structure()
        department = Department.objects.get(slug="ceo")
        role = Role.objects.filter(is_director=True).order_by("order").first() or Role.objects.get(slug="director")
        if user is None:
            User.objects.create_superuser(
                email=email, password=password, display_name="Chief Executive Officer",
                job_title="Chief Executive Officer", department=department, role=role,
            )
            record(None, "CEO account created from deployment settings", record_ref=email,
                   event_class="sensitive")
            self.stdout.write(self.style.SUCCESS(f"bootstrap_ceo: created CEO account {email}."))
            return
        user.set_password(password)
        user.password_changed_at = timezone.now()
        user.is_active, user.state = True, "active"
        user.is_superuser = user.is_staff = True
        user.role = user.role if (user.role and user.role.is_director) else role
        user.department = user.department or department
        user.save()
        record(None, "CEO password reset from deployment settings", record_ref=email,
               event_class="sensitive")
        self.stdout.write(self.style.SUCCESS(
            f"bootstrap_ceo: reset the password and CEO access for {email}. "
            "Remove PROLITHICA_CEO_PASSWORD from the host once you have signed in."))

    def setup_link(self, email, user):
        """Email only: make sure the CEO exists and, until they have chosen a
        password, print a one-time link (valid 7 days) to choose it. Nobody else
        ever sets or sees the CEO's password."""
        from apps.accounts.onboarding import setup_link
        from apps.core.audit import record

        ensure_structure()
        if user is not None and user.has_usable_password():
            self.stdout.write(f"bootstrap_ceo: {email} already has a password; nothing to do. "
                              "A CEO can issue a reset link from Users and permissions.")
            return
        department = Department.objects.get(slug="ceo")
        role = Role.objects.filter(is_director=True).order_by("order").first() or Role.objects.get(slug="director")
        if user is None:
            user = User.objects.create_superuser(
                email=email, password=None, display_name="Chief Executive Officer",
                job_title="Chief Executive Officer", department=department, role=role,
                state="invited",
            )
            record(None, "CEO account created from deployment settings", record_ref=email,
                   event_class="sensitive")
        else:
            user.is_active, user.is_superuser, user.is_staff = True, True, True
            user.role = user.role if (user.role and user.role.is_director) else role
            user.department = user.department or department
            user.state = "invited"
            user.save()
        self.stdout.write(self.style.SUCCESS(
            f"bootstrap_ceo: CEO account {email} is ready. Choose its password here "
            f"(one use, expires in 7 days): {setup_link(user)}"))
