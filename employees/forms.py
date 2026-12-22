from django import forms
from django.contrib.auth.models import Group
from django.db import transaction
from django.forms import inlineformset_factory
from django.db.models import Q
from accounts.models import RoleChoices, User
from attendance.models import StaffShift
from centers.models import Center
from courses.models import Course
from .models import Employee


def get_role_choices():
    if hasattr(RoleChoices, "choices"):
        return list(RoleChoices.choices)
    return [
        (val, val.replace("_", " ").title())
        for attr, val in vars(RoleChoices).items()
        if attr.isupper() and isinstance(val, str)
    ]


def sync_user_roles(user: User, selected_roles: list[str]):
    groups = [Group.objects.get_or_create(name=role_name)[0] for role_name in selected_roles]
    user.groups.set(groups)


class BaseEmployeeForm(forms.ModelForm):
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., rahul_sir"}),
    )
    first_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "First name"}),
    )
    last_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Last name"}),
    )
    email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "name@matrix.in"}),
    )
    roles = forms.MultipleChoiceField(
        choices=[],
        widget=forms.CheckboxSelectMultiple(),
        help_text="Select one or more roles (e.g., Trainer + Exam Manager).",
    )
    teaching_courses = forms.ModelMultipleChoiceField(
        queryset=Course.objects.filter(is_active=True).select_related("category").order_by("category__name", "name"),
        required=False,
        widget=forms.CheckboxSelectMultiple(),
        label="Courses Taught (For Trainers)",
        help_text="Select all courses this trainer teaches to students.",
    )

    class Meta:
        model = Employee
        fields = [
            "mobile_no",
            "alternate_phone",
            "designation",
            "employment_type",
            "primary_center",
            "assigned_centers",
            "joining_date",
            "monthly_salary",
            "id_proof_note",
            "emergency_contact_name",
            "emergency_contact_phone",
            "address",
            "notes",
            "teaching_courses",
        ]
        widgets = {
            "mobile_no": forms.TextInput(attrs={"class": "form-control", "placeholder": "10-digit mobile"}),
            "alternate_phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional"}),
            "designation": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Python Trainer"}),
            "employment_type": forms.Select(attrs={"class": "form-control"}),
            "primary_center": forms.Select(attrs={"class": "form-control"}),
            "assigned_centers": forms.CheckboxSelectMultiple(),
            "joining_date": forms.DateInput(format="%Y-%m-%d", attrs={"class": "form-control", "type": "date"}),
            "monthly_salary": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "id_proof_note": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., PAN / Govt ID ref"}),
            "emergency_contact_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Contact person"}),
            "emergency_contact_phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "Phone number"}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Residential address..."}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Internal HR remarks..."}),
        }

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.fields["roles"].choices = get_role_choices()

            # Keep active centers + any already-assigned inactive center on existing employees
            center_q = Q(is_active=True)
            if self.instance and self.instance.pk:
                if self.instance.primary_center_id:
                    center_q |= Q(pk=self.instance.primary_center_id)
                assigned_ids = list(self.instance.assigned_centers.values_list("pk", flat=True))
                if assigned_ids:
                    center_q |= Q(pk__in=assigned_ids)

            centers_qs = Center.objects.filter(center_q).distinct().order_by("name")
            self.fields["primary_center"].queryset = centers_qs
            self.fields["assigned_centers"].queryset = centers_qs
            self.fields["assigned_centers"].required = False

            # Keep active courses + any already-assigned inactive course on existing trainers
            course_q = Q(is_active=True)
            if self.instance and self.instance.pk:
                taught_ids = list(self.instance.teaching_courses.values_list("pk", flat=True))
                if taught_ids:
                    course_q |= Q(pk__in=taught_ids)
            self.fields["teaching_courses"].queryset = (
                Course.objects.filter(course_q)
                .select_related("category")
                .distinct()
                .order_by("category__name", "name")
            )


class EmployeeCreateForm(BaseEmployeeForm):
    password = forms.CharField(
        min_length=6,
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Minimum 6 characters"}),
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Re-enter password"}),
    )

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("password") and cleaned.get("confirm_password"):
            if cleaned["password"] != cleaned["confirm_password"]:
                self.add_error("confirm_password", "Passwords do not match.")
        return cleaned

    @transaction.atomic
    def save(self, commit=True):
        selected_roles = self.cleaned_data.get("roles") or []
        user = User.objects.create_user(
            username=self.cleaned_data["username"],
            password=self.cleaned_data["password"],
            first_name=self.cleaned_data["first_name"].strip(),
            last_name=self.cleaned_data.get("last_name", "").strip(),
            email=self.cleaned_data.get("email", "").strip(),
        )
        sync_user_roles(user, selected_roles)

        emp, _ = Employee.objects.get_or_create(user=user)
        selected_centers = list(self.cleaned_data.get("assigned_centers") or [])
        selected_courses = self.cleaned_data.get("teaching_courses") or []

        for field_name in self._meta.fields:
            if field_name in ("assigned_centers", "teaching_courses"):
                continue
            if field_name in self.cleaned_data:
                setattr(emp, field_name, self.cleaned_data[field_name])

        if emp.primary_center and emp.primary_center not in selected_centers:
            selected_centers.append(emp.primary_center)

        if commit:
            emp.save()
            emp.assigned_centers.set(selected_centers)
            if RoleChoices.TRAINER in selected_roles:
                emp.teaching_courses.set(selected_courses)
            else:
                emp.teaching_courses.clear()
        return emp


class EmployeeUpdateForm(BaseEmployeeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.user_id:
            u = self.instance.user
            self.fields["username"].initial = u.username
            self.fields["first_name"].initial = u.first_name
            self.fields["last_name"].initial = u.last_name
            self.fields["email"].initial = u.email
            self.fields["roles"].initial = list(u.groups.values_list("name", flat=True))

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exclude(pk=self.instance.user_id).exists():
            raise forms.ValidationError("Another user already has this username.")
        return username

    @transaction.atomic
    def save(self, commit=True):
        emp = super().save(commit=False)
        u = emp.user
        u.username = self.cleaned_data["username"]
        u.first_name = self.cleaned_data["first_name"].strip()
        u.last_name = self.cleaned_data.get("last_name", "").strip()
        u.email = self.cleaned_data.get("email", "").strip()

        selected_roles = self.cleaned_data.get("roles") or []
        selected_centers = list(self.cleaned_data.get("assigned_centers") or [])
        if emp.primary_center and emp.primary_center not in selected_centers:
            selected_centers.append(emp.primary_center)
        selected_courses = self.cleaned_data.get("teaching_courses") or []

        if commit:
            u.save()
            sync_user_roles(u, selected_roles)
            emp.save()
            emp.assigned_centers.set(selected_centers)
            if RoleChoices.TRAINER in selected_roles:
                emp.teaching_courses.set(selected_courses)
            else:
                emp.teaching_courses.clear()
        return emp


class StaffShiftForm(forms.ModelForm):
    class Meta:
        model = StaffShift
        fields = ["shift_label", "center", "start_time", "end_time", "is_active"]
        widgets = {
            "shift_label": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Morning / Evening"}),
            "center": forms.Select(attrs={"class": "form-control"}),
            "start_time": forms.TimeInput(format="%H:%M", attrs={"class": "form-control", "type": "time"}),
            "end_time": forms.TimeInput(format="%H:%M", attrs={"class": "form-control", "type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        center_q = Q(is_active=True)
        if self.instance and self.instance.pk and self.instance.center_id:
            center_q |= Q(pk=self.instance.center_id)
        self.fields["center"].queryset = Center.objects.filter(center_q).distinct().order_by("name")
        self.fields["center"].empty_label = "All Centers"

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_time")
        end = cleaned.get("end_time")
        if start and end and end <= start:
            self.add_error("end_time", "End time must be after start time.")
        return cleaned


StaffShiftFormSet = inlineformset_factory(
    User,
    StaffShift,
    form=StaffShiftForm,
    extra=0,
    can_delete=True,
)


class EmployeePasswordResetForm(forms.Form):
    new_password = forms.CharField(
        min_length=6,
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "New password (min 6 chars)"}),
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Confirm new password"}),
    )

    def clean(self):
        cleaned = super().clean()
        new_pw = cleaned.get("new_password")
        confirm_pw = cleaned.get("confirm_password")
        if new_pw and confirm_pw and new_pw != confirm_pw:
            self.add_error("confirm_password", "Passwords do not match.")
        return cleaned