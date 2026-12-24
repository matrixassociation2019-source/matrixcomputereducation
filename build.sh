#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate
python manage.py seed_meta_templates

# Create initial Manager superuser once from Render Environment Variables
python manage.py shell << 'EOF'
import os
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from accounts.models import RoleChoices

username = os.getenv("DJANGO_SUPERUSER_USERNAME", "").strip()
password = os.getenv("DJANGO_SUPERUSER_PASSWORD", "").strip()
email = os.getenv("DJANGO_SUPERUSER_EMAIL", "").strip()

if username and password:
    User = get_user_model()
    user, created = User.objects.get_or_create(username=username, defaults={"email": email})
    if created:
        user.is_staff = True
        user.is_superuser = True
        user.set_password(password)
        user.save()
    mgr_group, _ = Group.objects.get_or_create(name=RoleChoices.MANAGER)
    user.groups.add(mgr_group)
    print(f"Initial Manager ready: {username} (created={created})")
EOF