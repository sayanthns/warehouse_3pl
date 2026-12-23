"""Setup that runs after every migrate."""

import frappe
from frappe.installer import update_site_config

# Addresses the Android app sends its requests from
MOBILE_APP_ORIGINS = ["https://localhost", "capacitor://localhost"]


def allow_mobile_app_requests():
    """Let the Android app call this site. Without this the phone blocks every request."""
    allowed = frappe.conf.allow_cors
    if allowed == "*":
        return
    if not allowed:
        allowed = []
    elif not isinstance(allowed, list):
        allowed = [allowed]
    missing = [origin for origin in MOBILE_APP_ORIGINS if origin not in allowed]
    if missing:
        update_site_config("allow_cors", allowed + missing, validate=False)
