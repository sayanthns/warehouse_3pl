import frappe
from erpnext.accounts.party import get_due_date
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import add_months, escape_html, flt, formatdate, get_first_day, get_last_day, getdate, today

from warehouse_3pl.warehouse_3pl.doctype.rate_card.rate_card import (
    get_active_rate_card,
    get_rate,
    get_rate_card_of_month,
)

INVOICE_FIELDS = ["name", "activity_type", "qty", "rate", "uom"]


def create_billing_transaction(client, activity_type, qty, source_doctype, source_name,
                                item_code=None, uom="Per Unit", transaction_date=None,
                                warehouse_job=None):
    if not transaction_date:
        transaction_date = frappe.utils.today()
    # The price of the day the work was done, also when it is entered later
    rate, _minimum = get_rate(client, activity_type, uom, transaction_date)
    if not rate and not _minimum:
        warn_if_rate_missing(client, activity_type, uom, transaction_date)
        return None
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


def cancel_charges_of(doc):
    """The work was cancelled: remove its charges, or correct them if they are already invoiced.

    An invoice accepted by ZATCA cannot be cancelled, so an invoiced charge gets an opposite
    charge instead, which lowers the client's next invoice.
    """
    charges = frappe.get_all(
        "Billing Transaction", {"source_doctype": doc.doctype, "source_name": doc.name}, pluck="name", order_by="creation"
    )
    corrected = []
    for name in charges:
        # Locked, so an invoice cannot take the charge at the same moment
        charge = frappe.get_doc("Billing Transaction", name, for_update=True)
        if charge.invoiced or charge.sales_invoice:
            corrected.append((create_correction(charge), charge.sales_invoice))
            continue
        if invoice := frappe.db.get_value(
            "Sales Invoice Item", {"custom_billing_transaction": name, "docstatus": 0}, "parent"
        ):
            frappe.throw(
                _("Charge {0} is on draft invoice {1}. Delete that invoice or remove the row, then cancel again.").format(
                    name, frappe.bold(invoice)
                ),
                title=_("Charge is on a draft invoice"),
            )
        # force: an invoice that was cancelled earlier can still mention the charge
        frappe.delete_doc("Billing Transaction", name, force=True, ignore_permissions=True)

    if corrected:
        frappe.msgprint(
            _("These charges were already invoiced, so a correction was added for the next invoice:")
            + "<br>"
            + "<br>".join(f"{correction} ({invoice or _('Invoiced')})" for correction, invoice in corrected)
            + "<br><br>"
            + _("If you give the client a credit note instead, delete the correction."),
            title=_("Charges corrected"),
            indicator="orange",
        )


def create_correction(charge):
    correction = frappe.copy_doc(charge)
    correction.update({
        "qty": -charge.qty,
        "transaction_date": today(),
        # Same month as the charge: the monthly minimum of this month must not take the credit back
        "billing_period": charge.billing_period,
        "invoiced": 0,
        "sales_invoice": None,
    })
    return correction.insert(ignore_permissions=True).name


def get_job_of_order(client_order):
    return client_order and frappe.db.get_value("Client Order", client_order, "warehouse_job")


def warn_if_rate_missing(client, activity_type, uom, on_date=None):
    """Tell the user that completed work was not charged. Never blocks the work.

    A Rate Card line with rate 0 means the activity is free for this client, so it gives no warning.
    """
    rate_card = get_active_rate_card(client, on_date)
    if not rate_card:
        reason = _("This client has no active Rate Card on {0}.").format(formatdate(on_date or today()))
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
            top_up_client(client, totals, billing_period, month, month_end)
        except Exception:
            frappe.db.rollback(save_point="minimum_charge")
            frappe.log_error(title=f"Minimum charge failed: {client} {billing_period}")


def top_up_client(client, totals, billing_period, month, month_end):
    rate_card = get_rate_card_of_month(client, month, month_end)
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


def validate_invoiced_charges(doc, method=None):
    """Sales Invoice validate: a charge can be on one invoice only, and only once."""
    if doc.is_return:
        return
    get_charges_to_invoice(doc)


def mark_charges_invoiced(doc, method=None):
    """Sales Invoice on_submit."""
    if doc.is_return:
        return
    # Locked, so two invoices submitted at the same moment cannot both bill a charge
    for name in get_charges_to_invoice(doc, for_update=True):
        frappe.db.set_value("Billing Transaction", name, {"invoiced": 1, "sales_invoice": doc.name})


def release_invoiced_charges(doc, method=None):
    """Sales Invoice on_cancel: the charges can be invoiced again."""
    names = [row.get("custom_billing_transaction") for row in doc.items if row.get("custom_billing_transaction")]
    if names:
        frappe.db.set_value(
            "Billing Transaction",
            {"name": ("in", names), "sales_invoice": doc.name},
            {"invoiced": 0, "sales_invoice": None},
        )


def get_charges_to_invoice(doc, for_update=False):
    """Return the Billing Transactions on this invoice. Throws if one is already billed."""
    names = []
    for row in doc.items:
        name = row.get("custom_billing_transaction")
        if not name:
            continue
        if name in names:
            frappe.throw(_("Row {0}: charge {1} is on this invoice twice. Remove one row.").format(row.idx, name))
        names.append(name)

        charge = frappe.db.get_value(
            "Billing Transaction", name, ["invoiced", "sales_invoice"], as_dict=True, for_update=for_update
        )
        if charge and (charge.invoiced or charge.sales_invoice):
            frappe.throw(
                _("Row {0}: charge {1} is already invoiced{2}. Remove this row.").format(
                    row.idx, name, f" ({charge.sales_invoice})" if charge.sales_invoice else ""
                ),
                title=_("Charge already invoiced"),
            )
    return names


def get_charges_on_job_invoices(job_name):
    """Return {Billing Transaction: Sales Invoice} for the job's draft and submitted invoices."""
    invoices = frappe.get_all(
        "Sales Invoice", {"custom_warehouse_job": job_name, "docstatus": ("<", 2)}, pluck="name"
    )
    if not invoices:
        return {}
    rows = frappe.get_all(
        "Sales Invoice Item",
        {"parent": ("in", invoices), "custom_billing_transaction": ("is", "set")},
        ["custom_billing_transaction", "parent"],
    )
    return {row.custom_billing_transaction: row.parent for row in rows}


@frappe.whitelist()
def make_invoice_from_charges(names: str | list):
    """Create one unsaved Sales Invoice from the selected Billing Transactions of one client."""
    names = frappe.parse_json(names)
    if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names):
        frappe.throw(_("Select at least one Billing Transaction"))
    frappe.has_permission("Sales Invoice", "create", throw=True)

    # get_list, so a user can only invoice charges that they may read
    charges = frappe.get_list(
        "Billing Transaction",
        filters={"name": ("in", names)},
        fields=[*INVOICE_FIELDS, "client", "warehouse_job", "invoiced", "sales_invoice"],
        order_by="transaction_date, creation",
        limit_page_length=0,
    )
    billed = [charge.name for charge in charges if charge.invoiced or charge.sales_invoice]
    if billed:
        frappe.throw(_("Already invoiced: {0}. Unselect them and try again.").format(", ".join(billed)))
    charges = [charge for charge in charges if charge.qty]
    if not charges:
        frappe.throw(_("The selected charges have no quantity to invoice"))
    if len({charge.client for charge in charges}) > 1:
        frappe.throw(_("Select charges of one client only"))

    jobs = {charge.warehouse_job for charge in charges}
    companies = set(
        frappe.get_all("Warehouse Job Record", {"name": ("in", [job for job in jobs if job])}, pluck="company")
    )
    if len(companies) > 1:
        frappe.throw(_("Select charges of one company only: {0}").format(", ".join(sorted(companies))))
    company = companies.pop() if companies else frappe.defaults.get_user_default("Company")

    return build_invoice(charges, charges[0].client, company, jobs.pop() if len(jobs) == 1 else None)


def build_invoice(charges, client, company, warehouse_job=None):
    """Return an unsaved Sales Invoice with one line per charge."""
    si = frappe.new_doc("Sales Invoice")
    si.customer = client
    si.company = company
    si.custom_warehouse_job = warehouse_job
    si.posting_date = today()
    si.due_date = get_due_date(si.posting_date, "Customer", client, company)
    income_account, si.cost_center = frappe.get_cached_value(
        "Company", company, ["default_income_account", "cost_center"]) or (None, None)

    for charge in charges:
        si.append("items", {
            "item_name": charge.activity_type,
            "description": f"{charge.activity_type} - {charge.qty} {charge.uom}",
            # ERPNext refuses a negative qty here, so a correction goes in with a negative rate.
            # That needs "Allow Negative rates for Items" in Selling Settings.
            "qty": abs(charge.qty),
            "rate": (charge.rate or 0) * (-1 if charge.qty < 0 else 1),
            "uom": "Nos",
            "income_account": income_account,
            "cost_center": si.cost_center,
            "custom_billing_transaction": charge.name,
        })
    return si
