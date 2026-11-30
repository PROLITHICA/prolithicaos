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
    def test_does_nothing_without_both_variables(self):
        with mock.patch.dict("os.environ", {}, clear=True):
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
