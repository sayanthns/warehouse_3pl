import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from warehouse_3pl.warehouse_3pl.utils.services import get_available_services

CLIENT = "_Test Service Client"
ITEM = "_Test Service Item"


class TestWarehouseServiceLine(FrappeTestCase):

    def setUp(self):
        if not frappe.db.exists("Customer", CLIENT):
            frappe.get_doc({
                "doctype": "Customer",
                "customer_name": CLIENT,
                "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
                "territory": frappe.db.get_value("Territory", {"is_group": 0}, "name"),
                "is_3pl_client": 1,
                "client_code": "TSVC",
            }).insert(ignore_permissions=True)
        if not frappe.db.exists("Item", ITEM):
            frappe.get_doc({
                "doctype": "Item",
                "item_code": ITEM,
                "item_group": "All Item Groups",
                "stock_uom": "Nos",
                "is_stock_item": 1,
            }).insert(ignore_permissions=True)
        self.rate_card = frappe.get_doc({
            "doctype": "Rate Card",
            "client": CLIENT,
            "effective_from": today(),
            "status": "Active",
            "rate_lines": [
                {"activity_type": "Receiving", "uom": "Per Unit", "rate": 1},
                {"activity_type": "Picking", "uom": "Per Unit", "rate": 1},
                {"activity_type": "VAS-Shrink Wrap", "uom": "Per Pallet", "rate": 15},
                {"activity_type": "VAS-Labeling", "uom": "Per Unit", "rate": 0.5},
            ],
        }).insert(ignore_permissions=True)
        company = frappe.get_all("Company", limit=1)[0].name
        self.warehouse = frappe.db.get_value("Warehouse", {"is_group": 0, "company": company}, "name")

    def tearDown(self):
        frappe.db.rollback()

    def make_receiving(self):
        return frappe.get_doc({
            "doctype": "Receiving",
            "client": CLIENT,
            "receiving_date": today(),
            "staging_location": self.warehouse,
            "items": [{"item_code": ITEM, "expected_qty": 20, "received_qty": 20}],
        }).insert(ignore_permissions=True)

    def make_pick(self):
        order = frappe.get_doc({
            "doctype": "Client Order",
            "client": CLIENT,
            "order_date": today(),
            "items": [{"item_code": ITEM, "qty": 8, "uom": "Nos"}],
        }).insert(ignore_permissions=True)
        return frappe.get_doc({
            "doctype": "Pick Task",
            "client_order": order.name,
            "client": CLIENT,
            "status": "Pending",
            "items": [{"item_code": ITEM, "qty": 8, "from_location": self.warehouse}],
        }).insert(ignore_permissions=True)

    def tick(self, doc, activity_type, qty=0):
        row = next(row for row in doc.services if row.activity_type == activity_type)
        row.selected = 1
        row.qty = qty
        doc.save(ignore_permissions=True)

    def charges(self, doc):
        return {
            row.activity_type: (row.qty, row.uom, row.amount)
            for row in frappe.get_all(
                "Billing Transaction",
                {"source_doctype": doc.doctype, "source_name": doc.name},
                ["activity_type", "qty", "uom", "amount"],
            )
        }

    def test_offers_rate_card_services_but_not_automatic_charges(self):
        offered = [row.activity_type for row in get_available_services(CLIENT)]
        self.assertEqual(offered, ["VAS-Shrink Wrap", "VAS-Labeling"])
        self.assertEqual([row.activity_type for row in self.make_receiving().services], offered)

    def test_receiving_charges_only_ticked_services(self):
        receiving = self.make_receiving()
        self.tick(receiving, "VAS-Shrink Wrap", 3)
        self.assertEqual(self.charges(receiving), {})
        receiving.submit()
        self.assertEqual(
            self.charges(receiving),
            {"Receiving": (20, "Per Unit", 20), "VAS-Shrink Wrap": (3, "Per Pallet", 45)},
        )

    def test_pick_and_pack_services(self):
        pick = self.make_pick()
        self.tick(pick, "VAS-Labeling")
        pick.complete()
        self.assertEqual(self.charges(pick)["VAS-Labeling"], (8, "Per Unit", 4))

        pack = frappe.get_doc("Pack Task", {"pick_task": pick.name})
        self.assertFalse(any(row.selected for row in pack.services))
        self.tick(pack, "VAS-Shrink Wrap")
        pack.complete()
        self.assertEqual(self.charges(pack), {"VAS-Shrink Wrap": (1, "Per Pallet", 15)})

    def test_rate_follows_the_rate_card_not_the_form(self):
        receiving = self.make_receiving()
        receiving.services[0].rate = 999
        self.tick(receiving, "VAS-Shrink Wrap", 1)
        self.assertEqual(receiving.services[0].rate, 15)

    def test_service_taken_off_the_rate_card(self):
        receiving = self.make_receiving()
        self.tick(receiving, "VAS-Labeling")
        self.rate_card.rate_lines = [row for row in self.rate_card.rate_lines if row.activity_type != "VAS-Labeling"]
        self.rate_card.save(ignore_permissions=True)
        self.assertRaises(frappe.ValidationError, receiving.save)
