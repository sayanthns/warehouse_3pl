import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from warehouse_3pl.warehouse_3pl.utils.billing import (
    INVOICE_FIELDS,
    build_invoice,
    get_charges_on_job_invoices,
)


class WarehouseJobRecord(Document):
    def validate(self):
        self.set_default_company()
        self.validate_client_is_3pl()
        self.calculate_stock_summary()
        self.calculate_pnl()

    def set_default_company(self):
        if not self.company:
            self.company = frappe.db.get_single_value("Global Defaults", "default_company")

    def validate_client_is_3pl(self):
        if self.client:
            is_3pl = frappe.db.get_value("Customer", self.client, "is_3pl_client")
            if not is_3pl:
                frappe.throw(f"Customer {self.client} is not a 3PL client")

    def calculate_stock_summary(self):
        total_in = sum(row.qty_in or 0 for row in self.stock_movements)
        total_out = sum(row.qty_out or 0 for row in self.stock_movements)
        self.total_in_qty = total_in
        self.total_out_qty = total_out
        self.balance_qty = total_in - total_out

    def calculate_pnl(self):
        # An invoiced charge is already part of its invoice's amount
        voucher_nos = {row.voucher_no for row in self.vouchers}
        invoiced = {
            charge for charge, invoice in get_charges_on_job_invoices(self.name).items() if invoice in voucher_nos
        } if voucher_nos else set()
        revenue = sum(
            row.amount or 0 for row in self.vouchers
            if row.voucher_type == "Sales Invoice"
            or (row.voucher_type == "Billing Transaction" and row.voucher_no not in invoiced)
        )
        cost = sum(row.amount or 0 for row in self.vouchers if row.voucher_type in ["Purchase Invoice", "Journal Entry"])
        self.total_revenue = revenue
        self.total_cost = cost
        self.gross_profit = revenue - cost

    @frappe.whitelist()
    def fetch_linked_vouchers(self):
        """Fetch all vouchers linked to this job."""
        self.vouchers = []

        # Billing Transactions
        bts = frappe.get_all("Billing Transaction",
            filters={"warehouse_job": self.name},
            fields=["name", "transaction_date", "amount", "client", "activity_type"])
        for bt in bts:
            self.append("vouchers", {
                "voucher_type": "Billing Transaction",
                "voucher_no": bt.name,
                "voucher_date": bt.transaction_date,
                "amount": bt.amount or 0,
                "party": bt.client,
                "party_type": "Customer",
            })

        # Sales Invoices (submitted and draft)
        sis = frappe.get_all("Sales Invoice",
            filters={"custom_warehouse_job": self.name, "docstatus": ["in", [0, 1]]},
            fields=["name", "posting_date", "base_net_total", "customer"])
        for si in sis:
            self.append("vouchers", {
                "voucher_type": "Sales Invoice",
                "voucher_no": si.name,
                "voucher_date": si.posting_date,
                "amount": si.base_net_total or 0,
                "party": si.customer,
                "party_type": "Customer",
            })

        # Purchase Invoices (submitted and draft)
        pis = frappe.get_all("Purchase Invoice",
            filters={"custom_warehouse_job": self.name, "docstatus": ["in", [0, 1]]},
            fields=["name", "posting_date", "base_net_total", "supplier"])
        for pi in pis:
            self.append("vouchers", {
                "voucher_type": "Purchase Invoice",
                "voucher_no": pi.name,
                "voucher_date": pi.posting_date,
                "amount": pi.base_net_total or 0,
                "party": pi.supplier,
                "party_type": "Supplier",
            })

        # Journal Entries (submitted and draft)
        jes = frappe.get_all("Journal Entry",
            filters={"custom_warehouse_job": self.name, "docstatus": ["in", [0, 1]]},
            fields=["name", "posting_date", "total_debit", "remark"])
        for je in jes:
            self.append("vouchers", {
                "voucher_type": "Journal Entry",
                "voucher_no": je.name,
                "voucher_date": je.posting_date,
                "amount": je.total_debit or 0,
                "party": je.remark or "",
            })

        self.calculate_pnl()
        self.save()
        return {"status": "ok", "count": len(self.vouchers)}

    @frappe.whitelist()
    def fetch_stock_movements(self):
        """Fetch stock movements from linked receivings and delivery notes."""
        self.stock_movements = []

        # From Receivings
        receivings = frappe.get_all("Receiving",
            filters={"warehouse_job": self.name, "docstatus": 1},
            pluck="name")
        for rcv_name in receivings:
            lines = frappe.get_all("Receiving Line",
                filters={"parent": rcv_name},
                fields=["item_code", "received_qty", "lot_no"])
            rcv = frappe.get_doc("Receiving", rcv_name)
            for line in lines:
                self.append("stock_movements", {
                    "item_code": line.item_code,
                    "qty_in": line.received_qty,
                    "qty_out": 0,
                    "warehouse": rcv.staging_location,
                    "batch_no": line.lot_no,
                    "movement_date": rcv.receiving_date,
                    "source_doctype": "Receiving",
                    "source_name": rcv_name,
                })

        # From Delivery Notes
        dns = frappe.get_all("Delivery Note",
            filters={"custom_warehouse_job": self.name, "docstatus": 1},
            pluck="name")
        for dn_name in dns:
            dn = frappe.get_doc("Delivery Note", dn_name)
            for item in dn.items:
                self.append("stock_movements", {
                    "item_code": item.item_code,
                    "qty_in": 0,
                    "qty_out": item.qty,
                    "warehouse": item.warehouse,
                    "movement_date": dn.posting_date,
                    "source_doctype": "Delivery Note",
                    "source_name": dn_name,
                })

        self.calculate_stock_summary()
        self.save()
        return {"status": "ok", "movements": len(self.stock_movements)}


@frappe.whitelist()
def make_delivery_note(job_name):
    """Create a Delivery Note pre-filled with items from this job's receivings."""
    job = frappe.get_doc("Warehouse Job Record", job_name)

    dn = frappe.new_doc("Delivery Note")
    dn.customer = job.client
    dn.company = job.company
    dn.custom_warehouse_job = job.name
    dn.client = job.client

    # Get items from receivings linked to this job
    receivings = frappe.get_all("Receiving",
        filters={"warehouse_job": job_name, "docstatus": 1},
        pluck="name")

    items_map = {}
    for rcv_name in receivings:
        lines = frappe.get_all("Receiving Line",
            filters={"parent": rcv_name},
            fields=["item_code", "received_qty"])
        rcv = frappe.get_doc("Receiving", rcv_name)
        for line in lines:
            key = line.item_code
            if key not in items_map:
                items_map[key] = {
                    "item_code": line.item_code,
                    "qty": 0,
                    "warehouse": rcv.staging_location,
                }
            items_map[key]["qty"] += line.received_qty or 0

    for item_data in items_map.values():
        if item_data["qty"] > 0:
            dn.append("items", item_data)

    return dn


@frappe.whitelist()
def make_sales_invoice(job_name):
    """Create a Sales Invoice from this job's Billing Transactions that are not invoiced yet."""
    job = frappe.get_doc("Warehouse Job Record", job_name)
    job.check_permission("read")
    frappe.has_permission("Sales Invoice", "create", throw=True)

    charges = frappe.get_all("Billing Transaction",
        filters={
            "warehouse_job": job_name,
            "invoiced": 0,
            "sales_invoice": ("is", "not set"),
            "qty": ("!=", 0),
        },
        fields=INVOICE_FIELDS,
        order_by="transaction_date, creation")
    si = build_invoice(charges, job.client, job.company, job.name)

    if not si.items:
        frappe.msgprint(_("This job has no charges left to invoice. You can add items manually."))

    return si


@frappe.whitelist()
def get_job_dashboard_data(job_name):
    """API for the overview dashboard. Calculates live stock from linked docs."""
    job = frappe.get_doc("Warehouse Job Record", job_name)
    job.check_permission("read")

    asn_count = frappe.db.count("ASN", {"warehouse_job": job_name})
    rcv_count = frappe.db.count("Receiving", {"warehouse_job": job_name})
    order_count = frappe.db.count("Client Order", {"warehouse_job": job_name})
    billing_count = frappe.db.count("Billing Transaction", {"warehouse_job": job_name})
    # An invoiced charge is already part of its invoice's amount
    billing_filters = {"warehouse_job": job_name}
    if on_invoices := get_charges_on_job_invoices(job_name):
        billing_filters["name"] = ("not in", list(on_invoices))
    billing_total = frappe.db.get_value("Billing Transaction", billing_filters, "sum(amount)") or 0
    to_invoice = frappe.db.get_value("Billing Transaction", {**billing_filters, "invoiced": 0}, "sum(amount)") or 0
    dn_count = frappe.db.count("Delivery Note", {"custom_warehouse_job": job_name})
    si_count = frappe.db.count("Sales Invoice", {"custom_warehouse_job": job_name, "docstatus": ["in", [0, 1]]})
    pi_count = frappe.db.count("Purchase Invoice", {"custom_warehouse_job": job_name, "docstatus": ["in", [0, 1]]})
    je_count = frappe.db.count("Journal Entry", {"custom_warehouse_job": job_name, "docstatus": ["in", [0, 1]]})

    # Live P&L from submitted and draft docs, without VAT like the charges
    si_total = frappe.db.get_value("Sales Invoice",
        {"custom_warehouse_job": job_name, "docstatus": ["in", [0, 1]]}, "sum(base_net_total)") or 0
    pi_total = frappe.db.get_value("Purchase Invoice",
        {"custom_warehouse_job": job_name, "docstatus": ["in", [0, 1]]}, "sum(base_net_total)") or 0
    je_total = frappe.db.get_value("Journal Entry",
        {"custom_warehouse_job": job_name, "docstatus": ["in", [0, 1]]}, "sum(total_debit)") or 0

    total_revenue = billing_total + si_total
    total_cost = pi_total + je_total
    gross_profit = total_revenue - total_cost

    # Calculate live stock in from submitted receivings
    total_in = 0
    receivings = frappe.get_all("Receiving",
        filters={"warehouse_job": job_name, "docstatus": 1},
        pluck="name")
    for rcv_name in receivings:
        qty = frappe.db.sql(
            "SELECT SUM(received_qty) FROM `tabReceiving Line` WHERE parent=%s",
            rcv_name
        )
        total_in += (qty[0][0] or 0) if qty else 0

    submitted_in = total_in

    # Also count from submitted receivings without docstatus filter (Draft receivings)
    if not total_in:
        receivings_all = frappe.get_all("Receiving",
            filters={"warehouse_job": job_name},
            pluck="name")
        for rcv_name in receivings_all:
            qty = frappe.db.sql(
                "SELECT SUM(received_qty) FROM `tabReceiving Line` WHERE parent=%s",
                rcv_name
            )
            total_in += (qty[0][0] or 0) if qty else 0

    # Calculate live stock out from submitted delivery notes
    total_out = 0
    dns = frappe.get_all("Delivery Note",
        filters={"custom_warehouse_job": job_name, "docstatus": 1},
        pluck="name")
    for dn_name in dns:
        qty = frappe.db.sql(
            "SELECT SUM(qty) FROM `tabDelivery Note Item` WHERE parent=%s",
            dn_name
        )
        total_out += (qty[0][0] or 0) if qty else 0

    balance = total_in - total_out

    return {
        "client": job.client,
        "client_name": job.client_name,
        "job_status": job.job_status,
        "date": str(job.date),
        "total_in_qty": total_in,
        "total_out_qty": total_out,
        "balance_qty": balance,
        # The Stock Movements table is a stored copy, so it misses stock moved after it was fetched
        "stock_movements_outdated": (flt(submitted_in, 3), flt(total_out, 3))
            != (flt(job.total_in_qty, 3), flt(job.total_out_qty, 3)),
        "progress": get_job_progress(job_name, submitted_in, total_out),
        "orders": frappe.get_all("Client Order",
            filters={"warehouse_job": job_name, "docstatus": ("<", 2)},
            fields=["name", "status", "order_date", "ship_by_date"],
            order_by="order_date desc, creation desc", limit=5),
        "currency": frappe.get_cached_value("Company", job.company, "default_currency") if job.company else None,
        "to_invoice": to_invoice,
        "total_revenue": total_revenue,
        "total_cost": total_cost,
        "gross_profit": gross_profit,
        "counts": {
            "asn": asn_count,
            "receiving": rcv_count,
            "client_order": order_count,
            "billing": billing_count,
            "delivery_note": dn_count,
            "sales_invoice": si_count,
            "purchase_invoice": pi_count,
            "journal_entry": je_count,
        }
    }


def get_job_progress(job_name, received, shipped):
    """Units that finished each warehouse step of the job."""
    def total(doctype, qty_field, filters):
        names = frappe.get_all(doctype, filters, pluck="name")
        if not names:
            return 0
        return frappe.db.get_value(f"{doctype} Line", {"parent": ("in", names)}, f"sum({qty_field})") or 0

    receivings = frappe.get_all("Receiving", {"warehouse_job": job_name, "docstatus": 1}, pluck="name")
    orders = frappe.get_all("Client Order", {"warehouse_job": job_name, "docstatus": ("<", 2)}, pluck="name")
    put_away = frappe.db.get_value(
        "Putaway Task", {"receiving_ref": ("in", receivings), "status": "Complete"}, "sum(qty)"
    ) if receivings else 0
    done = {"client_order": ("in", orders), "status": "Complete"}
    return {
        "received": received,
        "put_away": put_away or 0,
        "picked": total("Pick Task", "picked_qty", done) if orders else 0,
        "packed": total("Pack Task", "qty", done) if orders else 0,
        "shipped": shipped,
    }
