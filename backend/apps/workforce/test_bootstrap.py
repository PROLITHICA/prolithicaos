"""bootstrap_ceo --from-env: CEO setup and recovery on hosts without a terminal."""
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from apps.accounts.models import AuditEvent, Department, Role, User

GOOD = "Kilimanjaro-2027"


def run(**env):
    out, err = StringIO(), StringIO()
    with mock.patch.dict("os.environ", env, clear=False):
        call_command("bootstrap_ceo", "--from-env", stdout=out, stderr=err)
    return out.getvalue() + err.getvalue()


class BootstrapFromEnvTests(TestCase):
    def test_email_only_creates_an_invited_ceo_and_prints_a_setup_link(self):
        output = run(PROLITHICA_CEO_EMAIL="ceo@prolithica.com", PROLITHICA_CEO_PASSWORD="")
        ceo = User.objects.get(email="ceo@prolithica.com")
        self.assertFalse(ceo.has_usable_password())
        self.assertTrue(ceo.is_superuser and ceo.role.is_director)
        self.assertIn("/activate?uid=", output)
        # The link really sets the password, then the account is active.
        from urllib.parse import parse_qs, urlparse
        link = output.split("days): ")[1].split()[0]
        query = parse_qs(urlparse(link).query)
        response = self.client.post("/api/auth/setup/", {"uid": query["uid"][0], "token": query["token"][0],
                                    "password": GOOD, "confirm": GOOD}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        ceo.refresh_from_db()
        self.assertTrue(ceo.check_password(GOOD))
        self.assertEqual(ceo.state, "active")
        # Once a password exists, later deploys leave the account alone.
        self.assertIn("already has a password", run(PROLITHICA_CEO_EMAIL="ceo@prolithica.com",
                                                    PROLITHICA_CEO_PASSWORD=""))

    def test_does_nothing_without_an_email(self):
        with mock.patch.dict("os.environ", {"PROLITHICA_CEO_EMAIL": ""}, clear=False):
            out = StringIO()
            call_command("bootstrap_ceo", "--from-env", stdout=out)
        self.assertIn("nothing to do", out.getvalue())
        self.assertFalse(User.objects.exists())

    def test_creates_the_ceo_and_company_structure_on_an_empty_database(self):
        run(PROLITHICA_CEO_EMAIL="CEO@Prolithica.com", PROLITHICA_CEO_PASSWORD=GOOD)
        ceo = User.objects.get(email="ceo@prolithica.com")
        self.assertTrue(ceo.check_password(GOOD))
        self.assertTrue(ceo.is_superuser and ceo.role.is_director)
        self.assertEqual(ceo.scope, "company")
        # Roles and departments exist so onboarding approvals have something to assign.
        self.assertTrue(Role.objects.filter(slug="finance").exists())
        self.assertTrue(Department.objects.filter(slug="tech").exists())
        self.assertEqual(User.objects.count(), 1)  # no demo people
        self.assertTrue(AuditEvent.objects.filter(action__startswith="CEO account created").exists())

    def test_resets_an_existing_account_and_restores_ceo_access(self):
        user = User.objects.create_user(email="newtvnbrian@gmail.com", password="Old-password-1",
                                        display_name="Newton Brian", state="suspended", is_active=False)
        output = run(PROLITHICA_CEO_EMAIL="newtvnbrian@gmail.com", PROLITHICA_CEO_PASSWORD=GOOD)
        user.refresh_from_db()
        self.assertTrue(user.check_password(GOOD))
        self.assertTrue(user.is_active and user.is_superuser and user.role.is_director)
        self.assertEqual(user.state, "active")
        self.assertIn("reset the password", output)
        self.assertNotIn(GOOD, output)
        login = self.client.post("/api/auth/login/", {"email": user.email, "password": GOOD},
                                 content_type="application/json")
        self.assertEqual(login.status_code, 200)

    def test_a_weak_password_changes_nothing_and_does_not_fail_the_deploy(self):
        output = run(PROLITHICA_CEO_EMAIL="ceo@prolithica.com", PROLITHICA_CEO_PASSWORD="password")
        self.assertIn("too weak", output)
        self.assertFalse(User.objects.exists())

    def test_an_invalid_email_changes_nothing(self):
        output = run(PROLITHICA_CEO_EMAIL="not-an-email", PROLITHICA_CEO_PASSWORD=GOOD)
        self.assertIn("not a valid email", output)
        self.assertFalse(User.objects.exists())
