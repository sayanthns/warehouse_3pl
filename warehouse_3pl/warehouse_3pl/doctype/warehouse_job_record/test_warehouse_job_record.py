import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from warehouse_3pl.warehouse_3pl.doctype.warehouse_job_record.warehouse_job_record import (
    get_job_dashboard_data,
    make_sales_invoice,
)

CLIENT = "_Test Job Client"
ITEM = "_Test Job Item"


class TestWarehouseJobRecord(FrappeTestCase):

    def setUp(self):
        if not frappe.db.exists("Customer", CLIENT):
            frappe.get_doc({
                "doctype": "Customer",
                "customer_name": CLIENT,
                "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
                "territory": frappe.db.get_value("Territory", {"is_group": 0}, "name"),
                "is_3pl_client": 1,
                "client_code": "TJOB",
            }).insert(ignore_permissions=True)
        if not frappe.db.exists("Item", ITEM):
            frappe.get_doc({
                "doctype": "Item",
                "item_code": ITEM,
                "item_group": "All Item Groups",
                "stock_uom": "Nos",
                "is_stock_item": 1,
            }).insert(ignore_permissions=True)
        frappe.get_doc({
            "doctype": "Rate Card",
            "client": CLIENT,
            "effective_from": today(),
            "status": "Active",
            "rate_lines": [
                {"activity_type": "Picking", "uom": "Per Unit", "rate": 2},
                {"activity_type": "Packing", "uom": "Per Unit", "rate": 3},
                {"activity_type": "Shipping", "uom": "Per Order", "rate": 50},
            ],
        }).insert(ignore_permissions=True)
        self.job = self.make_job()

    def tearDown(self):
        frappe.db.rollback()

    def make_job(self):
        company = frappe.get_all("Company", limit=1)[0].name
        return frappe.get_doc({
            "doctype": "Warehouse Job Record",
            "date": today(),
            "client": CLIENT,
            "company": company,
        }).insert(ignore_permissions=True)

    def make_charge(self, **values):
        return frappe.get_doc({
            "doctype": "Billing Transaction",
            "client": CLIENT,
            "warehouse_job": self.job.name,
            "activity_type": "Receiving",
            "transaction_date": today(),
            "qty": 10,
            "uom": "Per Unit",
            "rate": 5,
            **values,
        }).insert(ignore_permissions=True)

    def draft_invoice(self):
        # The browser saves the document that the button returns
        return make_sales_invoice(self.job.name).insert(ignore_permissions=True)

    def charge_state(self, charge):
        return frappe.db.get_value("Billing Transaction", charge.name, ["invoiced", "sales_invoice"])

    def test_pick_and_pack_charges_belong_to_the_job(self):
        warehouse = frappe.db.get_value("Warehouse", {"is_group": 0, "company": self.job.company}, "name")
        stock = frappe.get_doc({
            "doctype": "Stock Entry",
            "stock_entry_type": "Material Receipt",
            "company": self.job.company,
            "items": [{"item_code": ITEM, "qty": 10, "t_warehouse": warehouse, "allow_zero_valuation_rate": 1}],
        }).insert(ignore_permissions=True)
        stock.submit()
        order = frappe.get_doc({
            "doctype": "Client Order",
            "client": CLIENT,
            "warehouse_job": self.job.name,
            "order_date": today(),
            "items": [{"item_code": ITEM, "qty": 10, "uom": "Nos"}],
        }).insert(ignore_permissions=True)
        pick = frappe.get_doc({
            "doctype": "Pick Task",
            "client_order": order.name,
            "client": CLIENT,
            "status": "Pending",
            "items": [{"item_code": ITEM, "qty": 10, "from_location": warehouse, "status": "Pending"}],
        }).insert(ignore_permissions=True)

        pick.complete()
        frappe.get_doc("Pack Task", {"pick_task": pick.name}).complete()

        charges = frappe.get_all(
            "Billing Transaction", {"warehouse_job": self.job.name}, ["activity_type", "amount"]
        )
        self.assertEqual(
            {row.activity_type: row.amount for row in charges},
            {"Picking": 20, "Packing": 30, "Shipping": 50},
        )

    def test_submit_marks_charges_and_cancel_releases_them(self):
        charge = self.make_charge()
        invoice = self.draft_invoice()
        self.assertEqual(invoice.net_total, 50)
        self.assertFalse(self.charge_state(charge)[0])

        invoice.submit()
        self.assertEqual(self.charge_state(charge), (1, invoice.name))

        invoice.cancel()
        self.assertFalse(any(self.charge_state(charge)))
        self.assertEqual(len(make_sales_invoice(self.job.name).items), 1)

    def test_next_invoice_has_only_new_charges(self):
        self.make_charge()
        self.draft_invoice().submit()
        self.make_charge(activity_type="Storage", qty=1, rate=70)
        self.make_charge(activity_type="VAS-QC", invoiced=1)

        self.assertEqual([row.item_name for row in make_sales_invoice(self.job.name).items], ["Storage"])

    def test_same_charge_on_two_drafts_is_billed_once(self):
        charge = self.make_charge()
        first, second = self.draft_invoice(), self.draft_invoice()
        first.submit()

        with self.assertRaisesRegex(frappe.ValidationError, charge.name):
            second.submit()
        self.assertEqual(self.charge_state(charge), (1, first.name))

    def test_same_charge_twice_on_one_invoice_is_refused(self):
        self.make_charge()
        invoice = make_sales_invoice(self.job.name)
        row = invoice.items[0].as_dict()
        invoice.append("items", {**row, "name": None, "idx": None})

        with self.assertRaises(frappe.ValidationError):
            invoice.insert(ignore_permissions=True)

    def test_line_removed_from_invoice_stays_unbilled(self):
        self.make_charge()
        kept_back = self.make_charge(activity_type="Storage")
        invoice = self.draft_invoice()
        invoice.items = [row for row in invoice.items if row.item_name != "Storage"]
        invoice.save(ignore_permissions=True)
        invoice.submit()

        self.assertFalse(self.charge_state(kept_back)[0])

    def test_negative_correction_reduces_the_invoice(self):
        self.make_charge()
        self.make_charge(qty=-4)
        frappe.db.set_single_value("Selling Settings", "allow_negative_rates_for_items", 1)
        invoice = self.draft_invoice()
        invoice.submit()

        self.assertEqual(invoice.net_total, 30)

    def test_zero_qty_charge_is_not_billed(self):
        self.make_charge(qty=0)

        self.assertFalse(make_sales_invoice(self.job.name).items)

    def test_credit_note_keeps_charge_invoiced(self):
        from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

        charge = self.make_charge()
        invoice = self.draft_invoice()
        invoice.submit()
        credit_note = make_sales_return(invoice.name).insert(ignore_permissions=True)
        credit_note.submit()
        credit_note.cancel()

        self.assertEqual(self.charge_state(charge), (1, invoice.name))

    def test_revenue_counts_an_invoiced_charge_once(self):
        self.make_charge()
        self.make_charge(activity_type="Storage", qty=1, rate=70)
        self.assertEqual(get_job_dashboard_data(self.job.name)["total_revenue"], 120)

        invoice = self.draft_invoice()
        for step in (lambda: None, invoice.submit):
            step()
            self.make_charge(activity_type="VAS-QC", qty=1, rate=1)
            uninvoiced = frappe.db.count("Billing Transaction", {"activity_type": "VAS-QC", "client": CLIENT})
            self.assertEqual(get_job_dashboard_data(self.job.name)["total_revenue"], 120 + uninvoiced)
            job = frappe.get_doc("Warehouse Job Record", self.job.name)
            job.fetch_linked_vouchers()
            self.assertEqual(job.total_revenue, 120 + uninvoiced)

    def test_backfill_links_old_charges(self):
        from warehouse_3pl.patches.v1_0.link_task_charges_to_job import execute

        order = frappe.get_doc({
            "doctype": "Client Order",
            "client": CLIENT,
            "warehouse_job": self.job.name,
            "order_date": today(),
            "items": [{"item_code": ITEM, "qty": 1, "uom": "Nos"}],
        }).insert(ignore_permissions=True)
        pick = frappe.get_doc({
            "doctype": "Pick Task",
            "client_order": order.name,
            "client": CLIENT,
            "items": [{"item_code": ITEM, "qty": 1, "from_location": frappe.db.get_value("Warehouse", {"is_group": 0})}],
        }).insert(ignore_permissions=True)
        source = {"source_doctype": "Pick Task", "source_name": pick.name}
        old = self.make_charge(warehouse_job="", **source)
        other_job = self.make_job()
        already_linked = self.make_charge(warehouse_job=other_job.name, **source)

        execute()

        self.assertEqual(frappe.db.get_value(old.doctype, old.name, "warehouse_job"), self.job.name)
        self.assertEqual(
            frappe.db.get_value(old.doctype, already_linked.name, "warehouse_job"), other_job.name
        )
