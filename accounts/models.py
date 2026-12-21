import hashlib
import secrets
from datetime import timedelta
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

class QualificationChoices(models.TextChoices):
    BELOW_10TH = "BELOW_10TH", "Below 10th (School)"
    SSC = "10TH", "10th (SSC)"
    ELEVENTH = "11TH", "11th (FYJC)"
    HSC = "12TH", "12th (HSC)"
    DIPLOMA = "DIPLOMA", "Diploma / ITI"
    PURSUING_GRAD = "PURSUING_GRAD", "Pursuing Graduation (FY / SY / TY)"
    BSC_IT_CS = "BSC_IT_CS", "B.Sc / B.Sc IT / CS"
    BCOM = "BCOM", "B.Com"
    BA = "BA", "B.A."
    BCA_BTECH = "BCA_BTECH", "BCA / B.Tech / B.E."
    GRADUATE = "GRADUATE", "Other Graduate"
    POST_GRADUATE = "POST_GRADUATE", "Post Graduate (M.Sc / MCA / MBA / M.Com)"
    WORKING = "WORKING", "Working Professional"
    OTHER = "OTHER", "Other"

class LeadSourceChoices(models.TextChoices):
    WALK_IN = "WALK_IN", "Walk-in"
    PULLING = "PULLING", "Pulling"
    BANNER = "BANNER", "Banner / Hoarding"
    ROADSHOW = "ROADSHOW", "Roadshow"
    D2D = "D2D", "D2D (Door-to-Door)"
    HOUSE_CALL = "HOUSE_CALL", "House Call"
    CALLING_LEAD = "CALLING_LEAD", "Calling Lead (Telecalling)"
    INTERNET = "INTERNET", "Internet / Social Media"
    SEMINAR = "SEMINAR", "School / College Seminar"
    TRAINER_REFERRAL = "TRAINER_REFERRAL", "Trainer Referral"
    STUDENT_REFERRAL = "STUDENT_REFERRAL", "Student Referral"
    OTHER = "OTHER", "Other"

class RoleChoices(models.TextChoices):
    MANAGER = "MANAGER", "Manager"
    COUNSELLOR = "COUNSELLOR", "Counsellor"
    TRAINER = "TRAINER", "Trainer"
    TELECALLER = "TELECALLER", "TeleCaller"
    BATCH_MANAGER = "BATCH_MANAGER", "Batch Manager"
    EXAM_MANAGER = "EXAM_MANAGER", "Exam Manager"
    COURSE_MANAGER = "COURSE_MANAGER", "Course Manager"


phone_validator = RegexValidator(
    regex=r"^\+?[1-9]\d{9,14}$",
    message="Enter a valid mobile/WhatsApp number with country code (e.g., +919876543210).",
)


class User(AbstractUser):
    """
    Strictly authenticates via username + password.
    Multi-role support is handled via Django Groups matching RoleChoices.
    """
    email = models.EmailField(unique=True)

    REQUIRED_FIELDS = ["email"]

    def has_role(self, role_name: str) -> bool:
        if self.is_superuser:
            return True
        return self.groups.filter(name=role_name).exists()

    @property
    def role_names(self) -> list[str]:
        if self.is_superuser:
            return [RoleChoices.MANAGER]
        return list(self.groups.values_list("name", flat=True))

    @property
    def is_manager(self) -> bool:
        return self.is_superuser or self.has_role(RoleChoices.MANAGER)

    @property
    def is_counsellor(self) -> bool:
        return self.has_role(RoleChoices.COUNSELLOR)

    @property
    def is_trainer(self) -> bool:
        return self.has_role(RoleChoices.TRAINER)

    @property
    def is_telecaller(self) -> bool:
        return self.has_role(RoleChoices.TELECALLER)

    @property
    def is_batch_manager(self) -> bool:
        return self.has_role(RoleChoices.BATCH_MANAGER)

    @property
    def is_exam_manager(self) -> bool:
        return self.has_role(RoleChoices.EXAM_MANAGER)

    @property
    def is_course_manager(self) -> bool:
        return self.has_role(RoleChoices.COURSE_MANAGER)

    def __str__(self):
        roles = ", ".join(self.role_names) or "No Role"
        return f"{self.username} ({roles})"


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    mobile = models.CharField(
        max_length=16,
        validators=[phone_validator],
        unique=True,
        null=True,
        blank=True,
        help_text="Used for WhatsApp OTP and notifications.",
    )
    profile_picture = models.ImageField(
        upload_to="profiles/%Y/%m/",
        null=True,
        blank=True,
    )
    #(string reference prevents circular imports)
    centers = models.ManyToManyField("centers.Center", blank=True, related_name="staff_profiles")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Profile: {self.user.username}"


class PasswordResetOTP(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="password_reset_otps",
    )
    email = models.EmailField()
    mobile = models.CharField(max_length=16, blank=True)
    otp_hash = models.CharField(max_length=64)
    sent_via_email = models.BooleanField(default=False)
    sent_via_whatsapp = models.BooleanField(default=False)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @staticmethod
    def _hash_otp(raw_otp: str) -> str:
        return hashlib.sha256(raw_otp.encode("utf-8")).hexdigest()

    @classmethod
    def generate_for_user(cls, user: User, expiry_minutes: int = 10):
        # Invalidate any previous active OTPs for this user
        cls.objects.filter(user=user, is_used=False).update(is_used=True)

        raw_otp = f"{secrets.randbelow(900000) + 100000}"  # 6-digit numeric OTP
        mobile = getattr(getattr(user, "profile", None), "mobile", "") or ""

        otp_obj = cls.objects.create(
            user=user,
            email=user.email,
            mobile=mobile,
            otp_hash=cls._hash_otp(raw_otp),
            expires_at=timezone.now() + timedelta(minutes=expiry_minutes),
        )
        return otp_obj, raw_otp

    def verify(self, raw_otp: str) -> tuple[bool, str]:
        if self.is_used:
            return False, "This OTP has already been used."
        if timezone.now() > self.expires_at:
            return False, "This OTP has expired. Please request a new one."
        if self.attempts >= 5:
            self.is_used = True
            self.save(update_fields=["is_used"])
            return False, "Too many failed attempts. Please request a new OTP."

        if secrets.compare_digest(self.otp_hash, self._hash_otp(raw_otp.strip())):
            self.is_used = True
            self.save(update_fields=["is_used"])
            return True, "OTP verified."

        self.attempts += 1
        self.save(update_fields=["attempts"])
        return False, "Invalid OTP."


class FeeChangeRequest(models.Model):
    """
    Enforces rule 3(i): Counsellors enter course_fee / student_fee / installment once.
    Any subsequent modification requires a formal request approved by a Manager.
    """
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Manager Approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    class TargetType(models.TextChoices):
        COURSE_FEE = "COURSE_FEE", "Student Course Fee"
        INSTALLMENT = "INSTALLMENT", "Installment Amount / Payment"

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="fee_change_requests",
    )
    target_type = models.CharField(max_length=20, choices=TargetType.choices)
    target_record_id = models.PositiveIntegerField(
        help_text="Primary key of the Student or Installment record."
    )
    current_amount = models.DecimalField(max_digits=10, decimal_places=2)
    requested_amount = models.DecimalField(max_digits=10, decimal_places=2)
    reason = models.TextField()

    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.PENDING,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_fee_requests",
    )
    manager_remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_target_type_display()} #{self.target_record_id} ({self.status})"

class AddressMixin(models.Model):
    """Reusable structured address fields for Student and Enquiry."""
    room_or_chawl = models.CharField(max_length=80, blank=True, default="", help_text="Room No., Flat No., or Chawl")
    building_name = models.CharField(max_length=150, blank=True, default="", help_text="Building, Wing, or Society")
    area_or_road = models.CharField(max_length=150, blank=True, default="", help_text="Area, Sector, or Road")
    landmark = models.CharField(max_length=150, blank=True, default="", help_text="Nearby landmark")
    town_or_locality = models.CharField(max_length=100, blank=True, default="", help_text="Town, suburb, or village")
    city = models.CharField(max_length=100, blank=True, default="", help_text="City / Municipal corporation")
    state = models.CharField(max_length=100, blank=True, default="Maharashtra")
    pincode = models.CharField(max_length=10, blank=True, default="")
    address = models.TextField(blank=True)

    class Meta:
        abstract = True

    def compose_address(self) -> str:
        parts = [
            self.room_or_chawl.strip(),
            self.building_name.strip(),
            self.area_or_road.strip(),
            f"Near {self.landmark.strip()}" if self.landmark.strip() else "",
            self.town_or_locality.strip(),
            self.city.strip(),
        ]
        line = ", ".join(p for p in parts if p)
        state_pin = " ".join(x for x in [self.state.strip(), self.pincode.strip()] if x)
        if line and state_pin:
            return f"{line} - {state_pin}"
        return line or state_pin

    def sync_composed_address(self):
        composed = self.compose_address()
        if composed:
            self.address = composed