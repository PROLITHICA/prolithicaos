"""Calendar sync: importing a person's calendar and publishing their schedule."""
from datetime import date, time, timedelta
from unittest import mock

from django.conf import settings
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.accounts.seed import run as seed_accounts
from apps.secretariat import calendar as cal
from apps.secretariat.models import CalendarConnection, ScheduleItem

GOOGLE = "https://calendar.google.com/calendar/ical/abc%40gmail.com/private-secret/basic.ics"


def sample_ics(day):
    d = day.strftime("%Y%m%d")
    nxt = (day + timedelta(days=1)).strftime("%Y%m%d")
    week_ago = (day - timedelta(days=7)).strftime("%Y%m%d")
    return f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Google Inc//Google Calendar 70.9054//EN
BEGIN:VEVENT
UID:board@google.com
DTSTART:{d}T070000Z
DTEND:{d}T080000Z
SUMMARY:Board call with investors
LOCATION:Zoom
END:VEVENT
BEGIN:VEVENT
UID:holiday@google.com
DTSTART;VALUE=DATE:{d}
DTEND;VALUE=DATE:{nxt}
SUMMARY:Jamhuri Day
END:VEVENT
BEGIN:VEVENT
UID:weekly@google.com
DTSTART;TZID=Africa/Nairobi:{week_ago}T140000
DTEND;TZID=Africa/Nairobi:{week_ago}T143000
RRULE:FREQ=WEEKLY
SUMMARY:Weekly leadership sync
END:VEVENT
BEGIN:VEVENT
UID:cancelled@google.com
DTSTART:{d}T120000Z
DTEND:{d}T130000Z
STATUS:CANCELLED
SUMMARY:Cancelled lunch
END:VEVENT
BEGIN:VEVENT
UID:abc{cal.OWN_UID_SUFFIX}
DTSTART:{d}T090000Z
DTEND:{d}T093000Z
SUMMARY:Echo of a Prolithica entry
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n").encode()


class AddressTests(TestCase):
    def test_accepts_google_outlook_and_icloud_addresses(self):
        self.assertEqual(cal.normalise_url(GOOGLE), GOOGLE)
        self.assertTrue(cal.normalise_url("webcal://p42-caldav.icloud.com/published/2/abc").startswith("https://"))
        cal.normalise_url("https://outlook.office365.com/owa/calendar/x/y/calendar.ics")

    def test_rejects_anything_else(self):
        for bad in ["http://calendar.google.com/x.ics", "https://evil.example.com/x.ics",
                    "https://calendar.google.com.evil.com/x.ics", "https://169.254.169.254/latest",
                    "https://user:pw@calendar.google.com/x.ics", "https://calendar.google.com:8443/x",
                    "", "file:///etc/passwd"]:
            with self.assertRaises(cal.CalendarError, msg=bad):
                cal.normalise_url(bad)


class CalendarSyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed_accounts()
        cls.ceo = User.objects.get(email=settings.DIRECTOR_EMAIL)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.ceo)
        self.today = timezone.localdate()
        self.fetch = mock.patch.object(cal, "fetch_ics", return_value=sample_ics(self.today))
        self.fetched = self.fetch.start()
        self.addCleanup(self.fetch.stop)

    def connect(self):
        return self.client.put("/api/calendar/", {"import_url": GOOGLE}, format="json")

    def test_settings_never_reveal_the_secret_address(self):
        self.connect()
        data = self.client.get("/api/calendar/").data
        self.assertTrue(data["import"]["connected"])
        self.assertEqual(data["import"]["provider"], "Google Calendar")
        self.assertNotIn("private-secret", str(data))

    def test_an_invalid_address_is_refused(self):
        response = self.client.put("/api/calendar/", {"import_url": "https://example.com/x.ics"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(CalendarConnection.objects.filter(user=self.ceo).exclude(import_url="").exists())

    def test_events_join_the_day_read_only_and_in_order(self):
        ScheduleItem.objects.create(person=self.ceo, day=self.today, start_time=time(8, 30),
                                    title="Executive stand-up")
        self.connect()
        day = self.client.get("/api/my-day/").data
        titles = [e["title"] for e in day["schedule"]]
        self.assertEqual(titles[0], "Jamhuri Day")  # all-day first
        self.assertIn("Board call with investors", titles)  # 07:00Z → 10:00 Nairobi
        self.assertIn("Weekly leadership sync", titles)  # recurring, expanded
        self.assertIn("Executive stand-up", titles)
        self.assertNotIn("Cancelled lunch", titles)
        self.assertNotIn("Echo of a Prolithica entry", titles)  # no loops
        board = next(e for e in day["schedule"] if e["title"] == "Board call with investors")
        self.assertEqual((board["start"], board["time"], board["readonly"]), ("10:00", "10:00–11:00", True))
        self.assertEqual(day["schedule_total"], 1)  # only diary entries count toward progress
        self.assertIn("3 from your calendar", day["summary"])

    def test_the_calendar_is_cached_between_page_loads(self):
        self.connect()
        self.fetched.reset_mock()
        self.client.get("/api/my-day/")
        self.client.get("/api/my-day/")
        self.fetched.assert_not_called()
        CalendarConnection.objects.filter(user=self.ceo).update(
            fetched_at=timezone.now() - timedelta(minutes=10))
        self.client.get("/api/my-day/")
        self.fetched.assert_called_once()

    def test_a_failed_refresh_keeps_the_last_good_copy(self):
        self.connect()
        CalendarConnection.objects.filter(user=self.ceo).update(
            fetched_at=timezone.now() - timedelta(minutes=10))
        self.fetched.side_effect = cal.CalendarError("The calendar could not be reached just now.")
        titles = [e["title"] for e in self.client.get("/api/my-day/").data["schedule"]]
        self.assertIn("Board call with investors", titles)
        self.assertIn("could not be reached", self.client.get("/api/calendar/").data["import"]["error"])

    def test_disconnecting_removes_the_events(self):
        self.connect()
        self.client.delete("/api/calendar/")
        titles = [e["title"] for e in self.client.get("/api/my-day/").data["schedule"]]
        self.assertNotIn("Board call with investors", titles)


class FeedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed_accounts()
        cls.ceo = User.objects.get(email=settings.DIRECTOR_EMAIL)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.ceo)
        ScheduleItem.objects.create(person=self.ceo, day=timezone.localdate(), start_time=time(9, 0),
                                    end_time=time(10, 0), title="Board pack review", location="Office")

    def feed_path(self):
        url = self.client.get("/api/calendar/").data["feed"]["url"]
        return url[url.index("/api/"):]

    def test_the_feed_lists_the_schedule_for_whoever_holds_the_token(self):
        public = APIClient()
        response = public.get(self.feed_path())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/calendar"))
        body = response.content.decode()
        self.assertIn("SUMMARY:Board pack review", body)
        self.assertIn(cal.OWN_UID_SUFFIX, body)
        self.assertIn("DTSTART:", body)
        self.assertIn("060000Z", body)  # 09:00 Nairobi = 06:00 UTC

    def test_unknown_and_rotated_tokens_are_refused(self):
        public = APIClient()
        self.assertEqual(public.get("/api/calendar/feed/not-a-token.ics").status_code, 404)
        old = self.feed_path()
        self.client.post("/api/calendar/", {"action": "rotate_feed"}, format="json")
        self.assertEqual(public.get(old).status_code, 404)
        self.assertEqual(public.get(self.feed_path()).status_code, 200)

    def test_links_for_calendar_apps(self):
        feed = self.client.get("/api/calendar/").data["feed"]
        self.assertTrue(feed["webcal_url"].startswith("webcal://"))
        self.assertIn("calendar.google.com/calendar/render?cid=webcal", feed["google_url"])
        self.assertIn("outlook.live.com/calendar/0/addfromweb?url=http", feed["outlook_url"])


class FetchSafetyTests(TestCase):
    """iCloud: compressed bodies and redirects between its servers."""

    class _Response:
        def __init__(self, body):
            self.body = body

        def read(self, limit):
            return self.body[:limit]

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fetch_with(self, body):
        with mock.patch.object(cal._opener, "open", return_value=self._Response(body)):
            return cal.fetch_ics("https://p42-caldav.icloud.com/published/2/abc")

    def test_gzip_bodies_are_unpacked(self):
        import gzip
        ics = sample_ics(date(2026, 12, 12))
        self.assertEqual(self.fetch_with(gzip.compress(ics)), ics)

    def test_a_compressed_body_cannot_expand_past_the_limit(self):
        import gzip
        bomb = gzip.compress(b"A" * (cal.MAX_BYTES + 10))
        with self.assertRaises(cal.CalendarError):
            self.fetch_with(bomb)

    def test_redirects_stay_on_calendar_hosts(self):
        import urllib.request
        handler = cal._CheckedRedirects()
        req = urllib.request.Request("https://p42-caldav.icloud.com/published/2/abc")
        ok = handler.redirect_request(req, None, 301, "Moved", {}, "https://p07-caldav.icloud.com/published/2/abc")
        self.assertEqual(ok.full_url, "https://p07-caldav.icloud.com/published/2/abc")
        for bad in ["https://169.254.169.254/latest/meta-data", "http://p07-caldav.icloud.com/x",
                    "https://evil.example.com/x.ics"]:
            with self.assertRaises(cal.CalendarError, msg=bad):
                handler.redirect_request(req, None, 302, "Found", {}, bad)
