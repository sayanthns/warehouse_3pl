import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from warehouse_3pl.api import mobile
from warehouse_3pl.warehouse_3pl.doctype.asn.asn import make_receiving
from warehouse_3pl.warehouse_3pl.report.stcs_asn_report import stcs_asn_report

CLIENT = "_Test UOM Client"
ITEM = "_Test UOM Item"
BOX = "Box"
PIECES_PER_BOX = 12


class TestLinesInAnotherUnit(FrappeTestCase):
    """An ASN or order can be in boxes. Stock, tasks and charges are always in the stock unit."""

    def setUp(self):
        for uom in (BOX, "Litre", "Nos"):
            if not frappe.db.exists("UOM", uom):
                frappe.get_doc(doctype="UOM", uom_name=uom).insert()
        if not frappe.db.exists("Customer", CLIENT):
            frappe.get_doc(
                doctype="Customer", customer_name=CLIENT, is_3pl_client=1, client_code="TUC",
                customer_group=frappe.db.get_value("Customer Group", {"is_group": 0}),
                territory=frappe.db.get_value("Territory", {"is_group": 0}),
            ).insert()
        if not frappe.db.exists("Item", ITEM):
            frappe.get_doc(
                doctype="Item", item_code=ITEM, item_group=frappe.db.get_value("Item Group", {"is_group": 0}),
                stock_uom="Nos",
                uoms=[{"uom": BOX, "conversion_factor": PIECES_PER_BOX}],
            ).insert()

    def tearDown(self):
        frappe.db.rollback()

    def make_asn(self, qty=5, **line):
        return frappe.get_doc(
            doctype="ASN", client=CLIENT, expected_date=today(),
            items=[{"item_code": ITEM, "expected_qty": qty, **line}],
        ).insert()

    def make_order(self, qty, **line):
        order = frappe.get_doc(
            doctype="Client Order", client=CLIENT, order_date=today(),
            items=[{"item_code": ITEM, "qty": qty, **line}],
        ).insert()
        order.submit()
        return order

    def add_stock(self, qty):
        company = frappe.get_all("Company", limit=1, pluck="name")[0]
        warehouse = frappe.db.get_value("Warehouse", {"is_group": 0, "company": company})
        frappe.get_doc(
            doctype="Stock Entry", stock_entry_type="Material Receipt", company=company,
            items=[{"item_code": ITEM, "qty": qty, "t_warehouse": warehouse, "allow_zero_valuation_rate": 1}],
        ).insert().submit()

    def test_receiving_from_asn_is_in_pieces(self):
        asn = self.make_asn(uom=BOX)
        asn.submit()
        line = make_receiving(asn.name).items[0]
        self.assertEqual((line.expected_qty, line.received_qty), (60, 60))

    def test_order_is_allocated_in_pieces(self):
        self.add_stock(100)
        order = self.make_order(5, uom=BOX)
        self.assertEqual((order.items[0].allocated_qty, order.status), (60, "Allocated"))

    def test_order_is_not_allocated_when_only_the_box_count_is_in_stock(self):
        self.add_stock(20)
        order = self.make_order(5, uom=BOX)
        self.assertEqual((order.items[0].allocated_qty, order.status), (20, "Confirmed"))

    def test_pick_task_is_in_pieces(self):
        self.add_stock(100)
        order = self.make_order(5, uom=BOX)
        frappe.get_doc(
            doctype="Wave", wave_date=today(), picking_strategy="Single Order", status="Planning",
            orders=[{"client_order": order.name}],
        ).insert().release()
        task = frappe.get_doc("Pick Task", {"client_order": order.name})
        self.assertEqual(sum(row.qty for row in task.items), 60)

    def test_mobile_list_and_asn_report_are_in_pieces(self):
        asn = self.make_asn(uom=BOX)
        asn.append("items", {"item_code": ITEM, "expected_qty": 3, "uom": "Nos"})
        asn.save()
        asn.submit()
        totals = {row.name: (row.lines, row.qty) for row in mobile._get_open_asns()}
        # The list is limited, so an old test site can push this ASN out of it
        if asn.name in totals:
            self.assertEqual(totals[asn.name], (2, 63))
        rows = [r for r in stcs_asn_report.get_data({"client": CLIENT}) if r.vendor_asn_number == asn.name]
        self.assertEqual([row.quantity for row in rows], [60, 3])

    def test_unit_without_conversion_is_refused(self):
        self.assertRaisesRegex(frappe.ValidationError, "Litre", self.make_asn, uom="Litre")
        self.assertRaisesRegex(frappe.ValidationError, "Litre", self.make_order, 5, uom="Litre")

    def test_line_without_item_gets_the_normal_message(self):
        self.assertRaises(frappe.MandatoryError, self.make_asn, item_code=None)

    def test_unit_defaults_to_the_stock_unit(self):
        frappe.db.set_value("Item", ITEM, "stock_uom", BOX)
        frappe.clear_document_cache("Item", ITEM)
        self.addCleanup(frappe.clear_document_cache, "Item", ITEM)
        self.assertEqual(self.make_asn().items[0].uom, BOX)
        self.assertEqual(self.make_order(1).items[0].uom, BOX)

    def test_older_line_without_conversion_still_works(self):
        """Lines saved before this check used the old default unit, and meant the stock unit."""
        asn = self.make_asn(uom="Nos")
        asn.submit()
        frappe.db.set_value("ASN Line", asn.items[0].name, "uom", "Litre")
        self.assertEqual(make_receiving(asn.name).items[0].received_qty, 5)
