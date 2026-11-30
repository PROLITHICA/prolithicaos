"""Request access → CEO approval → set password from a one-time link."""
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.models import AccessRequest, Department, Role, User
from apps.accounts.seed import run as seed_accounts
from apps.core.models import Notification

REQUEST = "/api/auth/access-requests/"
SETUP = "/api/auth/setup/"


def link_parts(link):
    query = parse_qs(urlparse(link).query)
    return query["uid"][0], query["token"][0]


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OnboardingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed_accounts()
        cls.tech = Department.objects.get(slug="tech")
        cls.lead = Role.objects.get(slug="technical_lead")

    def setUp(self):
        cache.clear()  # rate-limit counters
        self.public = APIClient()
        self.ceo = APIClient()
        self.ceo.force_authenticate(User.objects.get(email=settings.DIRECTOR_EMAIL))

    def ask(self, **extra):
        body = {"full_name": "Amina Otieno", "email": "Amina.Otieno@prolithica.com",
                "department": str(self.tech.pk), "job_title": "Software engineer",
                "note": "Starting Monday."}
        body.update(extra)
        return self.public.post(REQUEST, body, format="json")

    def approve(self, row, **extra):
        body = {"display_name": row.full_name, "email": row.email, "job_title": row.job_title,
                "department": str(self.tech.pk), "role": str(self.lead.pk)}
        body.update(extra)
        return self.ceo.post(f"/api/access-requests/{row.pk}/approve/", body, format="json")

    # ── requesting ──────────────────────────────────────────────────────────
    def test_the_form_lists_departments_without_signing_in(self):
        response = self.public.get(REQUEST)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Technology", [d["label"] for d in response.data["departments"]])

    def test_a_request_is_stored_emailed_to_admin_and_flagged_to_ceos(self):
        response = self.ask()
        self.assertEqual(response.status_code, 202)
        row = AccessRequest.objects.get()
        self.assertEqual((row.email, row.state), ("amina.otieno@prolithica.com", "pending"))
        self.assertTrue(row.admin_notified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["admin@prolithica.com"])
        self.assertIn("Amina Otieno", mail.outbox[0].subject)
        self.assertIn("/records/users", mail.outbox[0].body)
        self.assertTrue(Notification.objects.filter(title="Amina Otieno asked to join").exists())
        self.assertFalse(User.objects.filter(email="amina.otieno@prolithica.com").exists())

    def test_the_admin_address_is_configurable(self):
        with self.settings(ONBOARDING_ADMIN_EMAIL="people@prolithica.com"):
            self.ask()
        self.assertEqual(mail.outbox[0].to, ["people@prolithica.com"])

    def test_existing_accounts_and_duplicates_get_the_same_answer(self):
        first = self.ask()
        again = self.ask()
        existing = self.ask(email=settings.DIRECTOR_EMAIL)
        self.assertEqual(first.data, again.data)
        self.assertEqual(first.data, existing.data)
        self.assertEqual(AccessRequest.objects.count(), 1)

    def test_the_honeypot_drops_bots_silently(self):
        response = self.ask(website="http://spam.example")
        self.assertEqual(response.status_code, 202)
        self.assertFalse(AccessRequest.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_a_mail_outage_does_not_lose_the_request(self):
        with self.settings(EMAIL_BACKEND="no.such.Backend"):
            response = self.ask()
        self.assertEqual(response.status_code, 202)
        self.assertFalse(AccessRequest.objects.get().admin_notified)

    def test_requests_are_rate_limited(self):
        for n in range(5):
            self.ask(email=f"person{n}@example.com")
        self.assertEqual(self.ask(email="person9@example.com").status_code, 429)

    # ── reviewing ───────────────────────────────────────────────────────────
    def test_only_a_ceo_can_see_or_decide_requests(self):
        self.ask()
        row = AccessRequest.objects.get()
        staff = APIClient()
        staff.force_authenticate(User.objects.get(email="edwin.ndiritu@prolithica.com"))
        self.assertEqual(staff.get("/api/access-requests/").status_code, 403)
        self.assertEqual(self.public.get("/api/access-requests/").status_code, 401)
        self.assertEqual(staff.post(f"/api/access-requests/{row.pk}/approve/", {}).status_code, 403)
        self.assertEqual(self.ceo.get("/api/access-requests/?state=pending").data[0]["email"],
                         row.email)

    def test_approving_creates_an_invited_account_without_a_password(self):
        self.ask()
        row = AccessRequest.objects.get()
        mail.outbox.clear()
        response = self.approve(row, is_department_head=True)
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(email=row.email)
        self.assertEqual((user.state, user.role, user.department), ("invited", self.lead, self.tech))
        self.assertTrue(user.is_department_head)
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.employee_number.startswith("EN-P"))
        self.assertTrue(response.data["setup_link"].startswith(f"{settings.APP_URL}/activate?"))
        self.assertEqual(mail.outbox[0].to, [user.email])
        self.assertIn(response.data["setup_link"], mail.outbox[0].body)
        row.refresh_from_db()
        self.assertEqual((row.state, row.account), ("approved", user))
        # An invited account cannot sign in until the password is chosen.
        login = self.public.post("/api/auth/login/", {"email": user.email, "password": ""},
                                 format="json")
        self.assertNotEqual(login.status_code, 200)

    def test_a_request_is_decided_only_once(self):
        self.ask()
        row = AccessRequest.objects.get()
        self.approve(row)
        self.assertEqual(self.approve(row, email="other@prolithica.com").status_code, 409)
        self.assertEqual(
            self.ceo.post(f"/api/access-requests/{row.pk}/decline/", {}).status_code, 409)

    def test_declining_tells_the_person(self):
        self.ask()
        row = AccessRequest.objects.get()
        mail.outbox.clear()
        response = self.ceo.post(f"/api/access-requests/{row.pk}/decline/",
                                 {"reason": "Please use your company email."}, format="json")
        self.assertEqual(response.status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.state, "declined")
        self.assertIn("Please use your company email.", mail.outbox[0].body)
        self.assertFalse(User.objects.filter(email=row.email).exists())

    # ── setting the password ────────────────────────────────────────────────
    def approved_user_link(self):
        self.ask()
        row = AccessRequest.objects.get()
        return self.approve(row).data["setup_link"]

    def test_the_link_sets_the_password_once_and_activates_the_account(self):
        uid, token = link_parts(self.approved_user_link())
        check = self.public.get(SETUP, {"uid": uid, "token": token})
        self.assertEqual((check.status_code, check.data["display_name"]), (200, "Amina Otieno"))

        body = {"uid": uid, "token": token, "password": "Kilimanjaro-2027",
                "confirm": "Kilimanjaro-2027"}
        self.assertEqual(self.public.post(SETUP, body, format="json").status_code, 200)
        user = User.objects.get(email="amina.otieno@prolithica.com")
        self.assertEqual(user.state, "active")
        login = self.public.post("/api/auth/login/",
                                 {"email": user.email, "password": "Kilimanjaro-2027"},
                                 format="json")
        self.assertEqual(login.status_code, 200)
        # The same link cannot be used again.
        self.assertEqual(self.public.post(SETUP, body, format="json").status_code, 400)
        self.assertFalse(self.public.get(SETUP, {"uid": uid, "token": token}).data["valid"])

    def test_weak_or_mismatched_passwords_are_refused(self):
        uid, token = link_parts(self.approved_user_link())
        weak = self.public.post(SETUP, {"uid": uid, "token": token, "password": "password",
                                        "confirm": "password"}, format="json")
        self.assertEqual(weak.status_code, 400)
        self.assertIn("password", weak.data)
        mismatch = self.public.post(SETUP, {"uid": uid, "token": token,
                                            "password": "Kilimanjaro-2027",
                                            "confirm": "Kilimanjaro-2028"}, format="json")
        self.assertIn("confirm", mismatch.data)

    def test_a_tampered_link_is_refused(self):
        uid, _ = link_parts(self.approved_user_link())
        self.assertEqual(self.public.get(SETUP, {"uid": uid, "token": "nope"}).status_code, 400)
        self.assertEqual(self.public.get(SETUP, {"uid": "garbage", "token": "x"}).status_code, 400)

    def test_a_suspended_account_cannot_use_its_link(self):
        uid, token = link_parts(self.approved_user_link())
        User.objects.filter(email="amina.otieno@prolithica.com").update(
            state="suspended", is_active=False)
        self.assertEqual(self.public.get(SETUP, {"uid": uid, "token": token}).status_code, 400)

    def test_a_ceo_can_issue_a_fresh_link_as_a_password_reset(self):
        user = User.objects.get(email="edwin.ndiritu@prolithica.com")
        response = self.ceo.post(f"/api/users/{user.pk}/setup-link/")
        self.assertEqual(response.status_code, 200)
        uid, token = link_parts(response.data["setup_link"])
        self.public.post(SETUP, {"uid": uid, "token": token, "password": "Serengeti-2027",
                                 "confirm": "Serengeti-2027"}, format="json")
        user.refresh_from_db()
        self.assertTrue(user.check_password("Serengeti-2027"))
        staff = APIClient()
        staff.force_authenticate(user)
        self.assertEqual(staff.post(f"/api/users/{user.pk}/setup-link/").status_code, 403)
