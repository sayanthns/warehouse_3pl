import frappe
from frappe.exceptions import ValidationError
from frappe.tests.utils import FrappeTestCase


_CLIENT = "_Test Pack Client"
_ITEM = "_Test Pack Item"


def _setup_fixtures():
    """Create shared test fixtures (idempotent)."""
    if not frappe.db.exists("Customer", _CLIENT):
        frappe.get_doc({
            "doctype": "Customer",
            "customer_name": _CLIENT,
            "customer_type": "Company",
            "customer_group": "All Customer Groups",
            "territory": "All Territories",
            "is_3pl_client": 1,
            "client_code": "TPCK",
        }).insert(ignore_permissions=True)

    if not frappe.db.exists("Item", _ITEM):
        frappe.get_doc({
            "doctype": "Item",
            "item_code": _ITEM,
            "item_name": _ITEM,
            "item_group": "All Item Groups",
            "stock_uom": "Nos",
            "is_stock_item": 1,
        }).insert(ignore_permissions=True)

    frappe.db.commit()


def _get_company_warehouse():
    company = frappe.get_all("Company", limit=1)[0].name
    wh = frappe.db.get_value("Warehouse", {"is_group": 0, "company": company}, "name")
    return wh


def _add_stock(item_code, qty, warehouse):
    company = frappe.db.get_value("Warehouse", warehouse, "company")
    se = frappe.get_doc({
        "doctype": "Stock Entry",
        "stock_entry_type": "Material Receipt",
        "company": company,
        "items": [
            {
                "item_code": item_code,
                "qty": qty,
                "t_warehouse": warehouse,
                "allow_zero_valuation_rate": 1,
            }
        ],
    })
    se.insert(ignore_permissions=True)
    se.submit()
    frappe.db.commit()
    return se


def _make_client_order(client=_CLIENT, item=_ITEM, qty=10.0):
    """Create and submit a Client Order."""
    doc = frappe.get_doc({
        "doctype": "Client Order",
        "naming_series": "CO-.YYYY.-.#####",
        "client": client,
        "order_date": frappe.utils.today(),
        "items": [{"item_code": item, "qty": qty, "uom": "Nos"}],
    })
    doc.insert(ignore_permissions=True)
    doc.submit()
    frappe.db.commit()
    return doc


def _make_pack_task(client_order_name, client=_CLIENT, item=_ITEM, qty=10.0):
    """Create a Pack Task linked to a Client Order."""
    doc = frappe.get_doc({
        "doctype": "Pack Task",
        "naming_series": "PACK-.YYYY.-.#####",
        "client_order": client_order_name,
        "client": client,
        "status": "Pending",
        "items": [{"item_code": item, "qty": qty}],
    })
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    return doc


class TestPackTask(FrappeTestCase):

    def setUp(self):
        _setup_fixtures()

    def tearDown(self):
        frappe.db.rollback()

    # Test 1: Create pack task -> status Pending
    def test_create_pack_task_status_pending(self):
        wh = _get_company_warehouse()
        _add_stock(_ITEM, 100, wh)
        order = _make_client_order()
        pack = _make_pack_task(order.name)
        self.assertEqual(pack.status, "Pending")

    def make_pack(self):
        _add_stock(_ITEM, 100, _get_company_warehouse())
        order = _make_client_order()
        return order, _make_pack_task(order.name)

    def assert_status(self, order, status):
        self.assertEqual(frappe.db.get_value("Client Order", order.name, "status"), status)

    # Test 2: Start and complete -> Packing, then Packed. Goods stay in stock.
    def test_packing_does_not_ship(self):
        order, pack = self.make_pack()
        pack.start()
        self.assert_status(order, "Packing")
        pack.complete()
        self.assertEqual(pack.status, "Complete")
        self.assertFalse(pack.delivery_note)
        self.assert_status(order, "Packed")

    # Test 3: Delivery Note -> Shipped
    def test_delivery_note_ships_the_order(self):
        order, pack = self.make_pack()
        pack.complete()
        name = pack.create_delivery_note()
        self.assertEqual(pack.delivery_note, name)
        self.assertEqual(frappe.db.get_value("Delivery Note", name, "docstatus"), 1)
        self.assert_status(order, "Shipped")

    def test_delivery_note_needs_packing_and_is_made_once(self):
        _order, pack = self.make_pack()
        self.assertRaises(ValidationError, pack.create_delivery_note)
        pack.complete()
        pack.create_delivery_note()
        self.assertRaises(ValidationError, pack.create_delivery_note)

    # Test 4: Cancelled Delivery Note -> the order is packed again and can ship again
    def test_cancelled_delivery_note_returns_order_to_packed(self):
        order, pack = self.make_pack()
        pack.complete()
        first = pack.create_delivery_note()
        frappe.get_doc("Delivery Note", first).cancel()
        self.assert_status(order, "Packed")
        pack.reload()
        self.assertFalse(pack.delivery_note)
        self.assertNotEqual(pack.create_delivery_note(), first)
        self.assert_status(order, "Shipped")

    # Test 5: Goods leave the bins they were picked from
    def test_ships_from_the_picked_bins(self):
        company = frappe.get_all("Company", limit=1)[0].name
        bins = frappe.get_all("Warehouse", {"is_group": 0, "company": company}, pluck="name", limit=2)
        for warehouse in bins:
            _add_stock(_ITEM, 100, warehouse)
        order = _make_client_order()
        pick = frappe.get_doc({
            "doctype": "Pick Task",
            "client_order": order.name,
            "client": _CLIENT,
            "status": "Pending",
            "items": [
                {"item_code": _ITEM, "qty": 6, "from_location": bins[0]},
                {"item_code": _ITEM, "qty": 4, "from_location": bins[1]},
            ],
        }).insert(ignore_permissions=True)
        pick.complete()
        pack = frappe.get_doc("Pack Task", {"pick_task": pick.name})
        pack.complete()
        rows = frappe.get_all("Delivery Note Item", {"parent": pack.create_delivery_note()}, ["warehouse", "qty"])
        self.assertEqual({row.warehouse: row.qty for row in rows}, {bins[0]: 6, bins[1]: 4})
