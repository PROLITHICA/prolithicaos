"""Calendar sync: show a person's own calendar in their day, and publish their
Prolithica schedule as a feed their calendar app can subscribe to.

Import (read-only): the person pastes their calendar's secret iCal address
(Google: Settings → calendar → Integrate calendar → "Secret address in iCal
format"). It is fetched when their day is built, at most every few minutes, and
only from known calendar providers, so a pasted address can never make the
server fetch an arbitrary or internal URL.

Export (read-only): ``/api/calendar/feed/<token>.ics`` lists the schedule the
secretariat keeps for that person. Only the unguessable token opens it, and the
person can replace the token at any time.
"""
import hashlib
import logging
import secrets
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone as dt_timezone
from urllib.parse import urlsplit, urlunsplit

from django.utils import timezone

log = logging.getLogger(__name__)

#: Calendar providers whose secret iCal addresses may be fetched.
ALLOWED_HOSTS = ("calendar.google.com", "outlook.office365.com", "outlook.live.com", "icloud.com")
REFRESH_AFTER = timedelta(minutes=5)
WINDOW_BEFORE, WINDOW_AFTER = timedelta(days=7), timedelta(days=45)
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_SECONDS = 8
FEED_DAYS_BACK, FEED_DAYS_AHEAD = 30, 180
#: Events Prolithica itself published; never imported back (no loops).
OWN_UID_SUFFIX = "@os.prolithica.com"


class CalendarError(ValueError):
    """A message safe to show the person who pasted the address."""


# ── addresses ──────────────────────────────────────────────────────────────

def normalise_url(raw):
    """Validate a pasted address and return the https URL to fetch."""
    url = (raw or "").strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise CalendarError("Paste the full calendar address, starting with https:// or webcal://.")
    if parts.username or parts.password or (parts.port not in (None, 443)):
        raise CalendarError("That address is not a calendar subscription link.")
    if not _allowed_host(host):
        raise CalendarError(
            "Use your calendar's private iCal link from Google Calendar, Apple (iCloud) or Outlook. "
            "Google: Settings → your calendar → Integrate calendar → Secret address in iCal format. "
            "Apple: Calendar → right-click the calendar → Share Calendar → Public Calendar → copy the link."
        )
    return urlunsplit(("https", host, parts.path, parts.query, ""))


def provider_label(url):
    host = (urlsplit(url).hostname or "").lower()
    if host.endswith("google.com"):
        return "Google Calendar"
    if "outlook" in host:
        return "Outlook"
    if host.endswith("icloud.com"):
        return "iCloud Calendar"
    return "Calendar"


# ── import ─────────────────────────────────────────────────────────────────

def _allowed_host(host):
    host = (host or "").lower()
    return any(host == allowed or host.endswith("." + allowed) for allowed in ALLOWED_HOSTS)


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to https addresses on the allowed calendar hosts.

    iCloud sends a shared calendar's link on to whichever server holds it; every
    hop is checked *before* it is requested, so a link can never be steered to an
    internal or unknown address.
    """

    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if parts.scheme != "https" or not _allowed_host(parts.hostname):
            raise CalendarError("The calendar address redirected somewhere unexpected.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_CheckedRedirects)


def fetch_ics(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Prolithica-OS-calendar/1.0"})
    try:
        with _opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            body = response.read(MAX_BYTES + 1)
    except CalendarError:
        raise
    except urllib.error.HTTPError as error:
        if error.code in (401, 403, 404):
            raise CalendarError("The calendar refused the address. It may have been reset; "
                                "copy the secret address again.") from error
        raise CalendarError(f"The calendar service answered with an error ({error.code}).") from error
    except Exception as error:  # noqa: BLE001 - network failures are reported, not raised
        raise CalendarError("The calendar could not be reached just now.") from error
    if len(body) > MAX_BYTES:
        raise CalendarError("That calendar is too large to read.")
    if body[:2] == b"\x1f\x8b":
        # iCloud sends calendars gzip-compressed even unasked. Unpack with the
        # same size cap, so a small download cannot expand without limit.
        import zlib
        inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            body = inflater.decompress(body, MAX_BYTES + 1)
        except zlib.error as error:
            raise CalendarError("That address did not return a calendar.") from error
        if len(body) > MAX_BYTES or inflater.unconsumed_tail:
            raise CalendarError("That calendar is too large to read.")
    return body


def parse_events(ics_bytes, start, end):
    """Events between two dates, recurring ones expanded, as plain dicts."""
    import icalendar
    import recurring_ical_events

    try:
        calendar = icalendar.Calendar.from_ical(ics_bytes)
    except Exception as error:  # noqa: BLE001
        raise CalendarError("That address did not return a calendar.") from error
    tz = timezone.get_current_timezone()
    events = []
    for event in recurring_ical_events.of(calendar).between(start, end + timedelta(days=1)):
        uid = str(event.get("UID", ""))
        if uid.endswith(OWN_UID_SUFFIX):
            continue
        if str(event.get("STATUS", "")).upper() == "CANCELLED":
            continue
        if str(event.get("TRANSP", "")).upper() == "TRANSPARENT" and not event.get("SUMMARY"):
            continue
        begin = event.get("DTSTART").dt
        finish = event.get("DTEND").dt if event.get("DTEND") else None
        all_day = not isinstance(begin, datetime)
        if all_day:
            first = begin
            last = (finish - timedelta(days=1)) if isinstance(finish, date) and finish > begin else begin
            starts = ends = None
        else:
            begin = timezone.localtime(begin if timezone.is_aware(begin) else timezone.make_aware(begin, tz), tz)
            if isinstance(finish, datetime):
                finish = timezone.localtime(finish if timezone.is_aware(finish)
                                            else timezone.make_aware(finish, tz), tz)
            first, last = begin.date(), (finish.date() if isinstance(finish, datetime) else begin.date())
            starts, ends = begin.strftime("%H:%M"), (finish.strftime("%H:%M") if isinstance(finish, datetime) else "")
        events.append({
            "uid": hashlib.sha1(f"{uid}|{event.get('RECURRENCE-ID', '')}|{begin}".encode()).hexdigest()[:16],
            "first": first.isoformat(), "last": last.isoformat(),
            "start": starts, "end": ends, "all_day": all_day,
            "title": str(event.get("SUMMARY", "") or "Busy")[:160],
            "location": str(event.get("LOCATION", "") or "")[:120],
        })
    return events


def refresh(connection, day, force=False):
    """Re-fetch when the cache is stale or does not cover ``day``. Never raises."""
    if not connection.import_url:
        return
    fresh = connection.fetched_at and timezone.now() - connection.fetched_at < REFRESH_AFTER
    covered = connection.cached_from and connection.cached_from <= day <= connection.cached_to
    if fresh and covered and not force:
        return
    start, end = day - WINDOW_BEFORE, day + WINDOW_AFTER
    try:
        connection.cached_events = parse_events(fetch_ics(connection.import_url), start, end)
        connection.cached_from, connection.cached_to = start, end
        connection.last_error = ""
    except CalendarError as error:
        # Keep the last good copy; say what went wrong.
        connection.last_error = str(error)[:200]
        log.info("Calendar refresh for %s failed: %s", connection.user_id, error)
    connection.fetched_at = timezone.now()
    connection.save(update_fields=["cached_events", "cached_from", "cached_to",
                                   "fetched_at", "last_error", "updated_at"])


def events_for(user, day):
    """The person's own calendar events on ``day``, shaped like schedule entries."""
    from .models import CalendarConnection

    connection = CalendarConnection.objects.filter(user=user).exclude(import_url="").first()
    if connection is None:
        return []
    refresh(connection, day)
    label = provider_label(connection.import_url)
    iso = day.isoformat()
    rows = []
    for event in connection.cached_events:
        if not event["first"] <= iso <= event["last"]:
            continue
        if event["all_day"]:
            start, span = "", "All day"
        else:
            start = event["start"] if event["first"] == iso else "00:00"
            end = event["end"] if event["last"] == iso else "24:00"
            span = f"{start}–{end}" if end else start
        rows.append({
            "id": f"cal-{event['uid']}", "time": span, "start": start or "All day",
            "kind": "calendar", "kind_label": label, "title": event["title"], "meta": "",
            "location": event["location"], "attendees": "", "attached_ref": "", "prepared_by": "",
            "state": "scheduled", "done": False, "tag_class": "tag-neutral",
            "source": "calendar", "readonly": True, "sort": "" if event["all_day"] else start,
        })
    return rows


# ── export ─────────────────────────────────────────────────────────────────

def new_token():
    return secrets.token_urlsafe(32)


def build_feed(user):
    """The person's Prolithica schedule as an iCalendar feed."""
    import icalendar
    from .models import ScheduleItem

    tz = timezone.get_current_timezone()
    today = timezone.localdate()
    calendar = icalendar.Calendar()
    calendar.add("prodid", "-//Prolithica Technologies//Prolithica OS//EN")
    calendar.add("version", "2.0")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("x-wr-calname", "Prolithica OS")
    calendar.add("x-wr-timezone", str(tz))
    calendar.add("refresh-interval;value=duration", "PT1H")
    items = ScheduleItem.objects.filter(
        person=user, day__gte=today - timedelta(days=FEED_DAYS_BACK),
        day__lte=today + timedelta(days=FEED_DAYS_AHEAD),
    ).exclude(state="cancelled")
    stamp = timezone.now()
    for item in items:
        begin = timezone.make_aware(datetime.combine(item.day, item.start_time), tz)
        finish = (timezone.make_aware(datetime.combine(item.day, item.end_time), tz)
                  if item.end_time and item.end_time > item.start_time else begin + timedelta(minutes=30))
        event = icalendar.Event()
        event.add("uid", f"{item.id}{OWN_UID_SUFFIX}")
        event.add("dtstamp", stamp)
        event.add("dtstart", begin.astimezone(dt_timezone.utc))
        event.add("dtend", finish.astimezone(dt_timezone.utc))
        event.add("summary", item.title)
        details = [part for part in (item.meta, item.attendees and f"With: {item.attendees}",
                                     item.prepared_by and f"Arranged by {item.prepared_by}",
                                     item.attached_ref and f"Record: {item.attached_ref}") if part]
        if details:
            event.add("description", "\n".join(details))
        if item.location:
            event.add("location", item.location)
        event.add("categories", [item.get_kind_display()])
        calendar.add_component(event)
    return calendar.to_ical()


def all_day_sort_key(row):
    """Sort all-day events first, then by start time."""
    value = row.get("sort", row.get("start", ""))
    return (0, "") if value == "" else (1, value)


__all__ = ["CalendarError", "normalise_url", "events_for", "refresh", "build_feed", "new_token",
           "provider_label", "all_day_sort_key"]
