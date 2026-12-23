import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from warehouse_3pl.api import mobile
from warehouse_3pl.warehouse_3pl.doctype.asn.asn import make_receiving
from warehouse_3pl.warehouse_3pl.report.stcs_asn_report import stcs_asn_report

CLIENT = "_Test Part Client"
ITEM = "_Test Part Item"
OTHER_ITEM = "_Test Part Other Item"


class TestPartDelivery(FrappeTestCase):
    """An ASN stays open until everything on it has arrived, or a supervisor closes it."""

    def setUp(self):
        if not frappe.db.exists("Customer", CLIENT):
            frappe.get_doc(
                doctype="Customer", customer_name=CLIENT, is_3pl_client=1, client_code="TPC",
                customer_group=frappe.db.get_value("Customer Group", {"is_group": 0}),
                territory=frappe.db.get_value("Territory", {"is_group": 0}),
            ).insert()
        for item in (ITEM, OTHER_ITEM):
            if not frappe.db.exists("Item", item):
                frappe.get_doc(
                    doctype="Item", item_code=item, stock_uom="Nos",
                    item_group=frappe.db.get_value("Item Group", {"is_group": 0}),
                    uoms=[{"uom": "Box", "conversion_factor": 12}],
                ).insert()

    def tearDown(self):
        frappe.db.rollback()

    def make_asn(self, *lines):
        asn = frappe.get_doc(
            doctype="ASN", client=CLIENT, expected_date=today(),
            items=[{"item_code": ITEM, "uom": "Nos", **line} for line in lines or [{"expected_qty": 100}]],
        ).insert()
        asn.submit()
        return asn

    def receive(self, asn, *lines):
        company = frappe.get_all("Company", limit=1, pluck="name")[0]
        doc = frappe.get_doc(
            doctype="Receiving", asn=asn.name, client=CLIENT, receiving_date=today(),
            staging_location=frappe.db.get_value("Warehouse", {"is_group": 0, "company": company}),
            items=[{"item_code": ITEM, **line} for line in lines],
        ).insert()
        doc.submit()
        asn.reload()
        return doc

    def remaining(self, asn):
        return [(row.item_code, row.lot_no, row.expected_qty) for row in make_receiving(asn.name).items]

    def test_part_delivery_keeps_the_asn_open(self):
        asn = self.make_asn()
        self.receive(asn, {"received_qty": 60})
        self.assertEqual(asn.status, "Receiving")
        self.assertEqual(self.remaining(asn), [(ITEM, None, 40)])
        self.receive(asn, {"received_qty": 40})
        self.assertEqual(asn.status, "Received")

    def test_receipt_gets_its_own_number(self):
        self.assertNotIn("ASN", make_receiving(self.make_asn().name).naming_series or "")

    def test_more_than_expected_completes_the_asn(self):
        asn = self.make_asn()
        self.receive(asn, {"received_qty": 110})
        self.assertEqual(asn.status, "Received")

    def test_surplus_of_one_item_does_not_cover_another(self):
        asn = self.make_asn({"expected_qty": 10}, {"item_code": OTHER_ITEM, "expected_qty": 10})
        self.receive(asn, {"received_qty": 20})
        self.assertEqual(asn.status, "Receiving")
        self.assertEqual(self.remaining(asn), [(OTHER_ITEM, None, 10)])

    def test_rejected_goods_have_arrived(self):
        asn = self.make_asn()
        self.receive(asn, {"received_qty": 95, "rejected_qty": 5})
        self.assertEqual(asn.status, "Received")

    def test_boxes_are_compared_in_pieces(self):
        asn = self.make_asn({"expected_qty": 5, "uom": "Box"})
        self.receive(asn, {"received_qty": 5})
        self.assertEqual(asn.status, "Receiving")
        self.assertEqual(self.remaining(asn), [(ITEM, None, 55)])

    def test_receipt_goes_to_the_line_of_its_lot_first(self):
        asn = self.make_asn({"expected_qty": 10, "lot_no": "A"}, {"expected_qty": 10, "lot_no": "B"})
        self.receive(asn, {"received_qty": 10, "lot_no": "B"})
        self.assertEqual(self.remaining(asn), [(ITEM, "A", 10)])
        # Staff often do not type the lot
        self.receive(asn, {"received_qty": 10})
        self.assertEqual(asn.status, "Received")

    def test_cancelled_receipt_reopens_the_asn(self):
        asn = self.make_asn()
        first = self.receive(asn, {"received_qty": 60})
        second = self.receive(asn, {"received_qty": 40})
        second.cancel()
        asn.reload()
        self.assertEqual((asn.status, self.remaining(asn)), ("Receiving", [(ITEM, None, 40)]))
        first.cancel()
        asn.reload()
        self.assertEqual((asn.status, self.remaining(asn)), ("Confirmed", [(ITEM, None, 100)]))

    def test_close_and_reopen(self):
        asn = self.make_asn()
        receipt = self.receive(asn, {"received_qty": 60})
        asn.close_asn()
        self.assertEqual(asn.status, "Closed")
        self.assertRaisesRegex(frappe.ValidationError, "not open", self.receive, asn, {"received_qty": 40})
        self.assertRaisesRegex(frappe.ValidationError, "not open", make_receiving, asn.name)
        # Cancelling a receipt does not undo the decision of the supervisor
        receipt.cancel()
        self.assertEqual(asn.reload().status, "Closed")
        asn.reopen_asn()
        self.assertEqual(asn.status, "Confirmed")

    def test_asn_closed_by_the_old_version_can_be_reopened(self):
        asn = self.make_asn()
        self.receive(asn, {"received_qty": 60})
        asn.db_set("status", "Received")
        asn.reopen_asn()
        self.assertEqual(asn.status, "Receiving")

    def test_nothing_to_reopen_when_all_has_arrived(self):
        asn = self.make_asn()
        self.receive(asn, {"received_qty": 100})
        self.assertRaisesRegex(frappe.ValidationError, "has arrived", asn.reopen_asn)

    def test_only_a_supervisor_can_close(self):
        asn = self.make_asn()
        user = frappe.get_doc(
            doctype="User", email="part-operator@example.com", first_name="Part", send_welcome_email=0,
            roles=[{"role": "Warehouse Operator"}],
        ).insert()
        self.addCleanup(frappe.set_user, "Administrator")
        frappe.set_user(user.name)
        self.assertRaises(frappe.PermissionError, asn.close_asn)

    def test_mobile_app_shows_what_is_still_to_come(self):
        asn = self.make_asn({"expected_qty": 100}, {"item_code": OTHER_ITEM, "expected_qty": 10})
        self.receive(asn, {"received_qty": 60}, {"item_code": OTHER_ITEM, "received_qty": 10})
        asn.db_set("expected_date", "2000-01-01")  # first in the list
        row = next(row for row in mobile.get_list("receive") if row.name == asn.name)
        self.assertEqual((row.lines, row.qty), (1, 40))
        screen = mobile.get_asn(asn.name)
        self.assertTrue(screen["is_open"])
        self.assertEqual([(row["item_code"], row["expected_qty"]) for row in screen["items"]], [(ITEM, 40)])

    def test_report_shows_each_line_once(self):
        asn = self.make_asn()
        names = [self.receive(asn, {"received_qty": 50}).name for _ in range(2)]
        rows = [r for r in stcs_asn_report.get_data({"client": CLIENT}) if r.vendor_asn_number == asn.name]
        self.assertEqual([(row.quantity, row.grn_number) for row in rows], [(100, ", ".join(names))])
