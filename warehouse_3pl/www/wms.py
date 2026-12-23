import frappe

no_cache = 1


def get_context(context):
    # The page is only the empty app. Every method it calls checks the user and role.
    context.csrf_token = frappe.sessions.get_csrf_token()
    frappe.db.commit()  # nosemgrep: a GET request does not save the new session token by itself
