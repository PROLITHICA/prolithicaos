"""Onboarding: request access, CEO review, and a one-time link to set a password.

1. Anyone can ask to join from the sign-in page. The request is stored and
   emailed to ``settings.ONBOARDING_ADMIN_EMAIL``; nothing is granted yet.
2. A CEO approves it with a role and department (or declines it). Approval
   creates the account with no usable password.
3. The new employee opens a one-time link and chooses their own password.
   Nobody else ever knows it. The CEO can issue a fresh link at any time,
   which also serves as an administrator-led password reset.
"""
import logging

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import record

from .models import AccessRequest, Department, Role, User
from .permissions import IsDirector

log = logging.getLogger(__name__)

RECEIVED = (
    "Thanks — your request has been sent to the Prolithica administrator. "
    "You will get an email with a link to set your password once it is approved."
)


# ── helpers ────────────────────────────────────────────────────────────────

def deliver(subject, body, to):
    """Send one email. Never raises: a mail outage must not lose the request."""
    try:
        return send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to]) == 1
    except Exception:  # noqa: BLE001 - any transport failure is logged, not fatal
        log.exception("Could not send %r to %s", subject, to)
        return False


def setup_link(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return f"{settings.APP_URL}/activate?uid={uid}&token={token}"


def user_for(uid, token):
    """The account a set-password link belongs to, or ``None`` if it is not valid."""
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uid or "")))
    except (User.DoesNotExist, ValueError, TypeError, OverflowError, Exception):
        return None
    if not user.is_active or user.state == "suspended":
        return None
    return user if default_token_generator.check_token(user, token or "") else None


def send_setup_link(user, link, approved=False):
    opening = (
        "Your request to join the Prolithica workspace has been approved."
        if approved else
        "An administrator has issued you a link to set your Prolithica OS password."
    )
    body = (
        f"Hello {user.first_name_only},\n\n{opening}\n\n"
        f"Choose your password here (the link works once and expires in 7 days):\n{link}\n\n"
        f"Then sign in at {settings.APP_URL}/login with {user.email}.\n\n"
        "If you were not expecting this email, you can ignore it.\n\n— Prolithica OS"
    )
    return deliver("Set your Prolithica OS password", body, user.email)


# ── public: request access ─────────────────────────────────────────────────

class AccessRequestForm(serializers.Serializer):
    full_name = serializers.CharField(max_length=80)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(), required=False, allow_null=True
    )
    job_title = serializers.CharField(max_length=80, required=False, allow_blank=True)
    note = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    # Honeypot: hidden from people, filled in by bots.
    website = serializers.CharField(required=False, allow_blank=True)

    def validate_full_name(self, value):
        value = " ".join(value.split())
        if len(value) < 2:
            raise serializers.ValidationError("Enter your full name.")
        return value

    def validate_email(self, value):
        return value.strip().lower()


class AccessRequestCreateView(APIView):
    """``POST /api/auth/access-requests/`` — ask to join. Open to anyone, rate limited."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "access_request"

    def get_throttles(self):
        from rest_framework.throttling import ScopedRateThrottle
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    def get(self, request):
        """The departments the form offers."""
        return Response({"departments": list(Department.objects.values("id", "label"))})

    def post(self, request):
        form = AccessRequestForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        # Every outcome reads the same, so the form cannot be used to discover
        # who already has an account or a pending request.
        if data.get("website"):
            return Response({"detail": RECEIVED}, status=status.HTTP_202_ACCEPTED)
        email = data["email"]
        if (User.objects.filter(email__iexact=email).exists()
                or AccessRequest.objects.filter(email__iexact=email, state="pending").exists()):
            return Response({"detail": RECEIVED}, status=status.HTTP_202_ACCEPTED)

        request_row = AccessRequest.objects.create(
            full_name=data["full_name"], email=email, phone=data.get("phone", ""),
            department=data.get("department"), job_title=data.get("job_title", ""),
            note=data.get("note", ""),
        )
        record(None, "Requested access", record_ref=email,
               detail=request_row.department.label if request_row.department else "",
               event_class="sensitive")
        self.notify(request_row)
        return Response({"detail": RECEIVED}, status=status.HTTP_202_ACCEPTED)

    @staticmethod
    def notify(row):
        department = row.department.label if row.department else "Not given"
        body = (
            f"{row.full_name} has asked to join Prolithica OS.\n\n"
            f"Name:        {row.full_name}\n"
            f"Email:       {row.email}\n"
            f"Phone:       {row.phone or '—'}\n"
            f"Department:  {department}\n"
            f"Job title:   {row.job_title or '—'}\n"
            f"Note:        {row.note or '—'}\n\n"
            f"Review it in Users and permissions:\n{settings.APP_URL}/records/users\n\n"
            "Nothing is granted until a CEO approves the request.\n\n— Prolithica OS"
        )
        row.admin_notified = deliver(
            f"Access request: {row.full_name} ({department})", body,
            settings.ONBOARDING_ADMIN_EMAIL,
        )
        row.save(update_fields=["admin_notified"])

        from apps.core.models import Notification
        from django.db.models import Q
        for ceo in User.objects.filter(is_active=True).filter(
                Q(is_superuser=True) | Q(role__is_director=True)):
            Notification.objects.create(
                user=ceo, kind="approval", title=f"{row.full_name} asked to join",
                body=f"{department} · {row.email}", route="/records/users",
                when_label="Just now",
            )


# ── CEO: review requests ───────────────────────────────────────────────────

class AccessRequestSerializer(serializers.ModelSerializer):
    department_label = serializers.CharField(source="department.label", default="")
    state_label = serializers.CharField(source="get_state_display")
    decided_by_name = serializers.CharField(source="decided_by.display_name", default="")
    account_email = serializers.CharField(source="account.email", default="")

    class Meta:
        model = AccessRequest
        fields = [
            "id", "full_name", "email", "phone", "department", "department_label",
            "job_title", "note", "state", "state_label", "admin_notified", "created_at",
            "decided_at", "decided_by_name", "decision_note", "account", "account_email",
        ]


class ApprovalForm(serializers.Serializer):
    display_name = serializers.CharField(max_length=80)
    email = serializers.EmailField()
    job_title = serializers.CharField(max_length=80, required=False, allow_blank=True)
    department = serializers.PrimaryKeyRelatedField(queryset=Department.objects.all())
    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all())
    is_department_head = serializers.BooleanField(required=False, default=False)

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("This email already has an account.")
        return value


class AccessRequestViewSet(viewsets.ReadOnlyModelViewSet):
    """``/api/access-requests/`` — CEOs review who has asked to join."""

    serializer_class = AccessRequestSerializer
    permission_classes = viewsets.ReadOnlyModelViewSet.permission_classes + [IsDirector]
    pagination_class = None

    def get_queryset(self):
        queryset = AccessRequest.objects.select_related("department", "decided_by", "account")
        state = self.request.query_params.get("state")
        return queryset.filter(state=state) if state else queryset

    def pending_or_conflict(self, row):
        if row.state != "pending":
            return Response({"detail": "This request has already been decided."},
                            status=status.HTTP_409_CONFLICT)
        return None

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        row = self.get_object()
        if (conflict := self.pending_or_conflict(row)) is not None:
            return conflict
        form = ApprovalForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        with transaction.atomic():
            user = User.objects.create_user(
                email=data["email"], password=None, display_name=data["display_name"],
                job_title=data.get("job_title", ""), department=data["department"],
                role=data["role"], is_department_head=data.get("is_department_head", False),
                state="invited",
            )
            row.state, row.account = "approved", user
            row.decided_by, row.decided_at = request.user, timezone.now()
            row.save()
        record(request.user, "Approved access request", record_ref=user.email,
               detail=f"{data['role'].label} · {data['department'].label}",
               event_class="sensitive")
        link = setup_link(user)
        emailed = send_setup_link(user, link, approved=True)
        return Response({
            "record": AccessRequestSerializer(row).data,
            "setup_link": link,
            "emailed": emailed,
            "toast": f"{user.display_name} approved as {data['role'].label}. "
                     + ("A set-password link was emailed to them."
                        if emailed and settings.EMAIL_HOST else
                        "Email is not set up yet — copy the set-password link and send it to them."),
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def decline(self, request, pk=None):
        row = self.get_object()
        if (conflict := self.pending_or_conflict(row)) is not None:
            return conflict
        reason = (request.data.get("reason") or "").strip()[:300]
        row.state, row.decision_note = "declined", reason
        row.decided_by, row.decided_at = request.user, timezone.now()
        row.save()
        record(request.user, "Declined access request", record_ref=row.email,
               detail=reason, event_class="sensitive")
        deliver(
            "Your Prolithica OS access request",
            f"Hello {row.full_name.split()[0]},\n\nYour request to join the Prolithica "
            "workspace was not approved."
            + (f"\n\nReason: {reason}" if reason else "")
            + f"\n\nIf you think this is a mistake, reply to {settings.ONBOARDING_ADMIN_EMAIL}."
            "\n\n— Prolithica OS",
            row.email,
        )
        return Response({"record": AccessRequestSerializer(row).data,
                         "toast": f"Request from {row.full_name} declined."})


def issue_setup_link(actor, user):
    """Used by the accounts admin to send a new link (first sign-in or a reset)."""
    link = setup_link(user)
    emailed = send_setup_link(user, link)
    record(actor, "Issued set-password link", record_ref=user.email, event_class="sensitive")
    return link, emailed


# ── public: choose a password from the link ────────────────────────────────

class SetPasswordForm(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    password = serializers.CharField(trim_whitespace=False)
    confirm = serializers.CharField(trim_whitespace=False)


class AccountSetupView(APIView):
    """``GET/POST /api/auth/setup/`` — check a link, then set the password."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "account_setup"

    def get_throttles(self):
        from rest_framework.throttling import ScopedRateThrottle
        return [ScopedRateThrottle()]

    INVALID = "This link has expired or has already been used. Ask an administrator for a new one."

    def get(self, request):
        user = user_for(request.query_params.get("uid"), request.query_params.get("token"))
        if user is None:
            return Response({"valid": False, "detail": self.INVALID}, status=400)
        return Response({"valid": True, "display_name": user.display_name, "email": user.email})

    def post(self, request):
        form = SetPasswordForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        user = user_for(data["uid"], data["token"])
        if user is None:
            return Response({"detail": self.INVALID}, status=400)
        if data["password"] != data["confirm"]:
            return Response({"confirm": ["The two passwords do not match."]}, status=400)
        try:
            validate_password(data["password"], user)
        except Exception as error:  # Django's ValidationError carries the messages
            return Response({"password": list(getattr(error, "messages", [str(error)]))},
                            status=400)
        user.set_password(data["password"])
        user.password_changed_at = timezone.now()
        if user.state in ("invited", "onboarding"):
            user.state = "active"
        user.save(update_fields=["password", "password_changed_at", "state"])
        record(user, "Set password from link", record_ref=user.email, event_class="sensitive")
        return Response({"email": user.email,
                         "toast": "Your password is set. Sign in to get started."})
