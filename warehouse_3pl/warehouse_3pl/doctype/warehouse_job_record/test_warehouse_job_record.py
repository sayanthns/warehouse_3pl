import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from warehouse_3pl.warehouse_3pl.doctype.warehouse_job_record.warehouse_job_record import (
    get_job_dashboard_data,
    make_sales_invoice,
)
from warehouse_3pl.warehouse_3pl.utils.billing import make_invoice_from_charges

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

    def ship_order(self, qty=10):
        """Receive stock, then pick and pack an order of this job. Returns the Pack Task."""
        warehouse = frappe.db.get_value("Warehouse", {"is_group": 0, "company": self.job.company}, "name")
        frappe.get_doc({
            "doctype": "Stock Entry",
            "stock_entry_type": "Material Receipt",
            "company": self.job.company,
            "items": [{"item_code": ITEM, "qty": qty, "t_warehouse": warehouse, "allow_zero_valuation_rate": 1}],
        }).insert(ignore_permissions=True).submit()
        order = frappe.get_doc({
            "doctype": "Client Order",
            "client": CLIENT,
            "warehouse_job": self.job.name,
            "order_date": today(),
            "items": [{"item_code": ITEM, "qty": qty, "uom": "Nos"}],
        }).insert(ignore_permissions=True)
        pick = frappe.get_doc({
            "doctype": "Pick Task",
            "client_order": order.name,
            "client": CLIENT,
            "status": "Pending",
            "items": [{"item_code": ITEM, "qty": qty, "from_location": warehouse, "status": "Pending"}],
        }).insert(ignore_permissions=True)
        pick.complete()
        pack = frappe.get_doc("Pack Task", {"pick_task": pick.name})
        pack.complete()
        pack.create_delivery_note()
        return pack

    def test_pick_and_pack_charges_belong_to_the_job(self):
        self.ship_order()

        charges = frappe.get_all(
            "Billing Transaction", {"warehouse_job": self.job.name}, ["activity_type", "amount"]
        )
        self.assertEqual(
            {row.activity_type: row.amount for row in charges},
            {"Picking": 20, "Packing": 30, "Shipping": 50},
        )

    def test_packed_order_counts_as_stock_out(self):
        self.assertFalse(get_job_dashboard_data(self.job.name)["stock_movements_outdated"])

        self.ship_order()

        overview = get_job_dashboard_data(self.job.name)
        self.assertEqual(overview["total_out_qty"], 10)
        self.assertEqual(overview["counts"]["delivery_note"], 1)

    def test_stock_movements_are_outdated_until_fetched(self):
        for shipped in (10, 20):
            self.ship_order()
            self.assertTrue(get_job_dashboard_data(self.job.name)["stock_movements_outdated"])

            job = frappe.get_doc("Warehouse Job Record", self.job.name)
            job.fetch_stock_movements()

            self.assertEqual(job.total_out_qty, shipped)
            self.assertFalse(get_job_dashboard_data(self.job.name)["stock_movements_outdated"])

    def test_backfill_links_old_delivery_notes(self):
        from warehouse_3pl.patches.v1_0.link_pack_delivery_notes_to_job import execute

        old, linked = self.ship_order().delivery_note, self.ship_order().delivery_note
        other_job = self.make_job()
        frappe.db.set_value("Delivery Note", old, "custom_warehouse_job", None)
        frappe.db.set_value("Delivery Note", linked, "custom_warehouse_job", other_job.name)

        execute()

        self.assertEqual(frappe.db.get_value("Delivery Note", old, "custom_warehouse_job"), self.job.name)
        self.assertEqual(frappe.db.get_value("Delivery Note", linked, "custom_warehouse_job"), other_job.name)

    def test_invoice_has_cost_center_and_due_date(self):
        self.make_charge()
        invoice = make_sales_invoice(self.job.name)

        self.assertEqual(
            invoice.cost_center, frappe.db.get_value("Company", self.job.company, "cost_center")
        )
        self.assertTrue(invoice.due_date)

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

    def test_revenue_leaves_out_vat_and_shows_what_is_left_to_invoice(self):
        self.make_charge()
        self.draft_invoice()
        self.make_charge(qty=2)
        overview = get_job_dashboard_data(self.job.name)
        self.assertEqual(overview["total_revenue"], 60)
        self.assertEqual(overview["to_invoice"], 10)

    def test_overview_shows_progress_and_orders(self):
        self.ship_order()
        overview = get_job_dashboard_data(self.job.name)
        self.assertEqual(
            overview["progress"], {"received": 0, "put_away": 0, "picked": 10, "packed": 10, "shipped": 10}
        )
        self.assertEqual([order.status for order in overview["orders"]], ["Shipped"])

    def test_invoice_from_selected_charges(self):
        chosen = [self.make_charge().name, self.make_charge(qty=3).name]
        self.make_charge(qty=99)
        invoice = make_invoice_from_charges(chosen)
        self.assertEqual({row.custom_billing_transaction for row in invoice.items}, set(chosen))
        self.assertEqual(invoice.custom_warehouse_job, self.job.name)
        invoice.insert(ignore_permissions=True)
        self.assertEqual(invoice.net_total, 65)
        invoice.submit()
        self.assertRaises(frappe.ValidationError, make_invoice_from_charges, chosen)

    def test_invoice_from_charges_of_several_jobs(self):
        other = self.make_job()
        names = [self.make_charge().name, self.make_charge(warehouse_job=other.name).name]
        invoice = make_invoice_from_charges(frappe.as_json(names))
        self.assertEqual(len(invoice.items), 2)
        self.assertFalse(invoice.custom_warehouse_job)

    def test_selected_charges_must_be_open_and_of_one_client(self):
        charge = self.make_charge().name
        other = "_Test Job Client 2"
        if not frappe.db.exists("Customer", other):
            customer = frappe.copy_doc(frappe.get_doc("Customer", CLIENT))
            customer.update({"customer_name": other, "client_code": "TJO2"}).insert(ignore_permissions=True)
        with self.assertRaisesRegex(frappe.ValidationError, "one client"):
            make_invoice_from_charges([charge, self.make_charge(client=other, warehouse_job=None).name])
        frappe.db.set_value("Billing Transaction", charge, "invoiced", 1)
        with self.assertRaisesRegex(frappe.ValidationError, "Already invoiced"):
            make_invoice_from_charges([charge])
        for wrong in ([], "{}", [["like", "%"]]):
            self.assertRaises(frappe.ValidationError, make_invoice_from_charges, wrong)
