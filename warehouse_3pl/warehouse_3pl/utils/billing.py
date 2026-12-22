import frappe
from frappe import _
from frappe.utils import escape_html

from warehouse_3pl.warehouse_3pl.doctype.rate_card.rate_card import get_active_rate_card, get_rate


def create_billing_transaction(client, activity_type, qty, source_doctype, source_name,
                                item_code=None, uom="Per Unit", transaction_date=None,
                                warehouse_job=None):
    rate, _minimum = get_rate(client, activity_type, uom)
    if not rate and not _minimum:
        warn_if_rate_missing(client, activity_type, uom)
        return None
    if not transaction_date:
        transaction_date = frappe.utils.today()
    bt = frappe.get_doc({
        "doctype": "Billing Transaction",
        "client": client,
        "activity_type": activity_type,
        "item_code": item_code,
        "qty": qty,
        "uom": uom,
        "rate": rate,
        "source_doctype": source_doctype,
        "source_name": source_name,
        "transaction_date": transaction_date,
        "warehouse_job": warehouse_job or "",
    })
    bt.insert(ignore_permissions=True)
    return bt.name


def warn_if_rate_missing(client, activity_type, uom):
    """Tell the user that completed work was not charged. Never blocks the work.

    A Rate Card line with rate 0 means the activity is free for this client, so it gives no warning.
    """
    rate_card = get_active_rate_card(client)
    if not rate_card:
        reason = _("This client has no active Rate Card.")
    elif frappe.db.exists(
        "Rate Card Line", {"parent": rate_card, "activity_type": activity_type, "uom": uom}
    ):
        return
    else:
        reason = _("Rate Card {0} has no {1} rate with unit {2}.").format(
            escape_html(rate_card), _(activity_type), _(uom)
        )

    frappe.msgprint(
        _("No {0} charge was created for {1}.").format(
            frappe.bold(_(activity_type)), frappe.bold(escape_html(client))
        )
        + " "
        + reason
        + "<br><br>"
        + _("Your work is saved. Ask the billing team to fix the Rate Card and add this charge by hand."),
        title=_("Charge not created"),
        indicator="orange",
    )
