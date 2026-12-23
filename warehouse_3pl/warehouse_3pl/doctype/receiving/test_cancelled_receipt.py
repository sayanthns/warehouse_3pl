import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from warehouse_3pl.warehouse_3pl.doctype.warehouse_job_record.warehouse_job_record import make_delivery_note
from warehouse_3pl.warehouse_3pl.utils.billing import make_invoice_from_charges

CLIENT = "_Test Cancel Client"
ITEM = "_Test Cancel Item"


class TestCancelledReceipt(FrappeTestCase):
    """A client is never billed for a receipt that was cancelled."""

    def setUp(self):
        self.company = frappe.get_all("Company", limit=1, pluck="name")[0]
        frappe.defaults.set_user_default("Company", self.company)
        if not frappe.db.exists("Customer", CLIENT):
            frappe.get_doc(
                doctype="Customer", customer_name=CLIENT, is_3pl_client=1, client_code="TCC",
                customer_group=frappe.db.get_value("Customer Group", {"is_group": 0}),
                territory=frappe.db.get_value("Territory", {"is_group": 0}),
            ).insert()
        if not frappe.db.exists("Item", ITEM):
            frappe.get_doc(
                doctype="Item", item_code=ITEM, stock_uom="Nos",
                item_group=frappe.db.get_value("Item Group", {"is_group": 0}),
            ).insert()
        frappe.get_doc(
            doctype="Rate Card", client=CLIENT, effective_from="2025-01-01", status="Active",
            rate_lines=[
                {"activity_type": "Receiving", "uom": "Per Unit", "rate": 2},
                {"activity_type": "VAS-Labeling", "uom": "Per Unit", "rate": 1},
            ],
        ).insert()
        self.job = frappe.get_doc(doctype="Warehouse Job Record", date=today(), client=CLIENT, company=self.company).insert()

    def tearDown(self):
        frappe.db.rollback()

    def receive(self, qty=10, **values):
        doc = frappe.get_doc(
            doctype="Receiving", client=CLIENT, warehouse_job=self.job.name, receiving_date=today(),
            staging_location=frappe.db.get_value("Warehouse", {"is_group": 0, "company": self.company}),
            items=[{"item_code": ITEM, "received_qty": qty}],
            services=[{"selected": 1, "activity_type": "VAS-Labeling", "uom": "Per Unit"}],
            **values,
        ).insert()
        doc.submit()
        return doc

    def charges(self):
        return frappe.get_all(
            "Billing Transaction", {"client": CLIENT},
            ["name", "activity_type", "qty", "rate", "amount", "invoiced", "billing_period", "warehouse_job"],
            order_by="creation, name",
        )

    def make_invoice(self, submit=True):
        invoice = make_invoice_from_charges([row.name for row in self.charges() if not row.invoiced])
        invoice.insert()
        if submit:
            invoice.submit()
        return invoice

    def test_charges_that_are_not_invoiced_are_removed(self):
        receipt = self.receive()
        self.receive(1)
        self.assertEqual(sum(row.amount for row in self.charges()), 33)
        receipt.cancel()
        self.assertEqual(sum(row.amount for row in self.charges()), 3)
        self.assertFalse(receipt.reload().billing_transaction)

    def test_job_does_not_keep_the_removed_charges(self):
        receipt = self.receive()
        self.job.fetch_linked_vouchers()
        self.assertEqual(self.job.total_revenue, 30)
        receipt.cancel()
        self.job.fetch_linked_vouchers()
        self.assertEqual((self.job.vouchers, self.job.total_revenue), ([], 0))

    def test_charge_on_a_draft_invoice_stops_the_cancel(self):
        receipt = self.receive()
        invoice = self.make_invoice(submit=False)
        self.assertRaisesRegex(frappe.ValidationError, invoice.name, receipt.cancel)

    def test_invoiced_charges_are_corrected_on_the_next_invoice(self):
        receipt = self.receive()
        invoice = self.make_invoice()
        frappe.db.set_value("Billing Transaction", {"client": CLIENT}, "billing_period", "2025-02")
        receipt.reload().cancel()

        corrections = [row for row in self.charges() if not row.invoiced]
        self.assertEqual(
            [(row.activity_type, row.qty, row.rate, row.amount) for row in corrections],
            [("Receiving", -10, 2, -20), ("VAS-Labeling", -10, 1, -10)],
        )
        # In the month of the charge, so the monthly minimum of this month does not take the credit back
        self.assertEqual({row.billing_period for row in corrections}, {"2025-02"})
        self.assertEqual({row.warehouse_job for row in corrections}, {self.job.name})

        # With the invoice cancelled as well, the client owes nothing
        invoice.reload().cancel()
        self.assertEqual(sum(row.amount for row in self.charges() if not row.invoiced), 0)

    def test_correction_lowers_the_next_invoice(self):
        frappe.db.set_single_value("Selling Settings", "allow_negative_rates_for_items", 1)
        receipt = self.receive()
        self.make_invoice()
        self.receive(100)
        receipt.reload().cancel()
        self.assertEqual(self.make_invoice().net_total, 270)

    def test_receipt_cancelled_after_its_invoice_was_cancelled(self):
        receipt = self.receive()
        self.make_invoice().cancel()
        receipt.reload().cancel()
        self.assertEqual(self.charges(), [])

    def test_amended_receipt_is_charged_again(self):
        receipt = self.receive(mobile_request_id="cancelled-receipt-test")
        receipt.cancel()
        # The desk copies every field into the amendment, also the ones marked No Copy
        amended = frappe.copy_doc(receipt.reload())
        amended.docstatus = 0
        amended.stock_entry = None  # done by receiving.js
        amended.amended_from = receipt.name
        amended.items[0].received_qty = 8
        amended.services[0].qty = 8
        amended.insert()
        self.assertEqual((amended.status, amended.mobile_request_id), ("Draft", None))
        amended.submit()
        self.assertEqual(sum(row.amount for row in self.charges()), 24)

    def test_delivery_note_of_the_job_leaves_out_cancelled_receipts(self):
        self.receive(3)
        self.receive().cancel()
        self.assertEqual([row.qty for row in make_delivery_note(self.job.name).items], [3])
