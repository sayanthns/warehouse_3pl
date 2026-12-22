import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import add_months, escape_html, flt, get_first_day, get_last_day, getdate, today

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


def create_minimum_charge_top_ups(billing_period=None):
    """Bill the gap between a month's charges and the Rate Card's Minimum Charge.

    Runs monthly for the previous month. The minimum applies per activity and unit, and only
    when the client had at least one charge for them in that month. Safe to run again: an
    existing top-up is never repeated or changed.

    :param billing_period: month to bill as YYYY-MM, default the previous month
    """
    month = getdate(f"{billing_period}-01") if billing_period else get_first_day(add_months(today(), -1))
    billing_period = str(month)[:7]
    month_end = get_last_day(month)

    bt = frappe.qb.DocType("Billing Transaction")
    charges = (
        frappe.qb.from_(bt)
        .select(bt.client, bt.activity_type, bt.uom, Sum(bt.amount).as_("total"))
        .where((bt.billing_period == billing_period) & (bt.source_doctype.isnull() | (bt.source_doctype != "Rate Card")))
        .groupby(bt.client, bt.activity_type, bt.uom)
    ).run(as_dict=True)

    totals_by_client = {}
    for row in charges:
        totals_by_client.setdefault(row.client, {})[(row.activity_type, row.uom)] = flt(row.total)

    for client, totals in totals_by_client.items():
        # One client's bad data must not stop the others from being billed
        frappe.db.savepoint("minimum_charge")
        try:
            top_up_client(client, totals, billing_period, month_end)
        except Exception:
            frappe.db.rollback(save_point="minimum_charge")
            frappe.log_error(title=f"Minimum charge failed: {client} {billing_period}")


def top_up_client(client, totals, billing_period, month_end):
    # A card replaced since month end is already Expired, but it still set that month's prices
    rate_card = get_active_rate_card(client, month_end) or get_active_rate_card(client, month_end, "Expired")
    if not rate_card:
        return

    lines = frappe.get_all(
        "Rate Card Line",
        {"parent": rate_card, "minimum_charge": (">", 0)},
        ["activity_type", "uom", "minimum_charge"],
    )
    for line in lines:
        key = (line.activity_type, line.uom)
        if key not in totals:
            continue
        shortfall = flt(line.minimum_charge - totals[key], 2)
        if shortfall <= 0:
            continue
        top_up = {
            "client": client,
            "activity_type": line.activity_type,
            "uom": line.uom,
            "billing_period": billing_period,
            "source_doctype": "Rate Card",
        }
        if frappe.db.exists("Billing Transaction", top_up):
            continue
        frappe.get_doc({
            "doctype": "Billing Transaction",
            **top_up,
            "source_name": rate_card,
            "transaction_date": month_end,
            "qty": 1,
            "rate": shortfall,
        }).insert(ignore_permissions=True)
