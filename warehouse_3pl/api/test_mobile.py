import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import random_string, today

from warehouse_3pl.api import mobile
from warehouse_3pl.warehouse_3pl.doctype.wave.wave import release_wave

CLIENT = "Mobile Test Client"
ITEM = "MOBILE-TEST-ITEM"
BARCODE = "6281234500017"
OPERATOR = "mobile.operator@example.com"
OTHER_OPERATOR = "mobile.other@example.com"
SUPERVISOR = "mobile.supervisor@example.com"
OFFICE_USER = "mobile.office@example.com"


def ensure(doctype, filters, **values):
    """Releasing a wave commits, so records of an earlier run can still be there."""
    name = frappe.db.get_value(doctype, filters)
    return frappe.get_doc(doctype, name) if name else frappe.get_doc(doctype=doctype, **filters, **values).insert()


class TestMobile(FrappeTestCase):
    """The whole floor flow, run as real floor users and never as Administrator."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for email, role in (
            (OPERATOR, mobile.OPERATOR),
            (OTHER_OPERATOR, mobile.OPERATOR),
            (SUPERVISOR, mobile.SUPERVISOR),
            (OFFICE_USER, "Sales User"),
        ):
            if not frappe.db.exists("User", email):
                user = frappe.get_doc(
                    doctype="User", email=email, first_name=email.split("@")[0], send_welcome_email=0
                ).insert()
                user.add_roles(role)
        ensure(
            "Customer", {"customer_name": CLIENT}, customer_group=frappe.db.get_value("Customer Group", {"is_group": 0}),
            territory=frappe.db.get_value("Territory", {"is_group": 0}), is_3pl_client=1, client_code="MTC",
        )
        ensure(
            "Item", {"item_code": ITEM}, item_name="Mobile test item", item_group=frappe.db.get_value("Item Group", {"is_group": 0}),
            stock_uom="Nos", is_stock_item=1, barcodes=[{"barcode": BARCODE}],
            uoms=[{"uom": "Nos", "conversion_factor": 1}, {"uom": "Box", "conversion_factor": 12}],
        )
        ensure(
            "Rate Card", {"client": CLIENT, "status": "Active"}, effective_from="2026-01-01",
            rate_lines=[
                {"activity_type": activity, "uom": uom, "rate": rate}
                for activity, uom, rate in (
                    ("Receiving", "Per Unit", 1), ("Picking", "Per Unit", 1), ("Packing", "Per Unit", 1),
                    ("Shipping", "Per Order", 20), ("VAS-Shrink Wrap", "Per Pallet", 15),
                )
            ],
        )
        company = frappe.get_all("Company", limit=1, pluck="name")[0]
        cls.dock, cls.bin, cls.blocked_bin = (
            cls.make_location(company, name, kind, status)
            for name, kind, status in (
                ("MT Dock", "Receiving Dock", "Available"),
                ("MT Bin 1", "Pick Face", "Available"),
                ("MT Bin 2", "Reserve", "Blocked"),
            )
        )

    @staticmethod
    def make_location(company, name, kind, status):
        warehouse = ensure("Warehouse", {"warehouse_name": name, "company": company})
        ensure(
            "Warehouse Location", {"warehouse": warehouse.name}, zone="MT", aisle="1", rack="1", level="1",
            bin_code=name[-1], barcode=f"LOC-{name}", location_type=kind, status=status, owning_client=CLIENT,
        )
        return warehouse.name

    def setUp(self):
        frappe.set_user(OPERATOR)

    def tearDown(self):
        frappe.set_user("Administrator")

    def as_admin(self, method, *args, **kwargs):
        user = frappe.session.user
        frappe.set_user("Administrator")
        try:
            return method(*args, **kwargs)
        finally:
            frappe.set_user(user)

    def make_asn(self, qty=100, uom="Nos"):
        def make():
            asn = frappe.get_doc(
                doctype="ASN", client=CLIENT, expected_date=today(),
                items=[{"item_code": ITEM, "expected_qty": qty, "uom": uom}],
            ).insert()
            asn.submit()
            return asn.name

        return self.as_admin(make)

    def receive(self, qty=100, asn=None, request_id=None, **kwargs):
        return mobile.submit_receipt(
            request_id=request_id or random_string(20),
            client=CLIENT,
            staging_location=self.dock,
            asn=asn,
            items=[{"item_code": ITEM, "expected_qty": 100 if asn else 0, "received_qty": qty}],
            **kwargs,
        )

    def make_pick_task(self, qty=10):
        def make():
            order = frappe.get_doc(
                doctype="Client Order", client=CLIENT, order_date=today(), priority="Urgent",
                items=[{"item_code": ITEM, "qty": qty, "uom": "Nos"}],
            ).insert()
            order.submit()
            wave = frappe.get_doc(
                doctype="Wave", wave_date=today(), picking_strategy="Single Order", status="Planning",
                orders=[{"client_order": order.name}],
            ).insert()
            release_wave(wave.name)
            return frappe.db.get_value("Pick Task", {"client_order": order.name}, "name"), order.name

        return self.as_admin(make)

    def pick(self, name, qty, services=None):
        row = mobile.get_task("pick", name)["items"][0]["row"]
        return mobile.complete_pick(name, [{"row": row, "picked_qty": qty}], services)

    def count_charges(self, source, activity=None):
        filters = {"source_name": source}
        if activity:
            filters["activity_type"] = activity
        return self.as_admin(frappe.db.count, "Billing Transaction", filters)

    def test_operator_runs_the_whole_flow(self):
        asn = self.make_asn()
        self.assertIn(asn, [row.name for row in mobile.get_list("receive")])
        wrap = {"activity_type": "VAS-Shrink Wrap", "uom": "Per Pallet", "qty": 2}
        receipt = self.receive(asn=asn, services=[wrap])
        self.assertEqual(receipt["putaway_tasks"], 1)
        self.assertEqual(self.count_charges(receipt["name"]), 2)
        self.assertNotIn(asn, [row.name for row in mobile.get_list("receive")])

        putaway = frappe.db.get_value("Putaway Task", {"receiving_ref": receipt["name"]}, "name")
        mobile.assign_task("putaway", putaway, OPERATOR)
        done = mobile.complete_putaway(putaway, self.bin)
        moved_to = frappe.db.get_value("Stock Entry Detail", {"parent": done["stock_entry"]}, "t_warehouse")
        self.assertEqual(moved_to, self.bin)

        pick, order = self.make_pick_task()
        self.assertEqual(mobile.start_task("pick", pick)["assigned_to"], OPERATOR)
        pack = self.pick(pick, 10)["pack_task"]
        self.assertEqual(frappe.db.get_value("Client Order", order, "status"), "Picked")

        mobile.start_task("pack", pack)
        mobile.complete_pack(pack, carton_count=2, total_weight_kg=7.5)
        self.assertEqual(frappe.db.get_value("Client Order", order, "status"), "Packed")
        self.assertEqual(
            frappe.db.get_value("Pack Task", pack, ["packed_by", "carton_count", "total_weight_kg"]),
            (OPERATOR, 2, 7.5),
        )

        self.assertIn(pack, [row.name for row in mobile.get_list("ship")])
        note = mobile.create_delivery_note(pack)["delivery_note"]
        self.assertEqual(frappe.db.get_value("Delivery Note", note, ["docstatus", "owner"]), (1, OPERATOR))
        self.assertEqual(frappe.session.user, OPERATOR)
        self.assertEqual(frappe.db.get_value("Client Order", order, "status"), "Shipped")
        self.assertNotIn(pack, [row.name for row in mobile.get_list("ship")])

    def test_sending_twice_does_the_work_once(self):
        request_id = random_string(20)
        first = self.receive(request_id=request_id)
        self.assertEqual(self.receive(request_id=request_id), first)
        self.assertEqual(self.count_charges(first["name"]), 1)

        putaway = frappe.db.get_value("Putaway Task", {"receiving_ref": first["name"]}, "name")
        self.assertEqual(
            mobile.complete_putaway(putaway, self.bin), mobile.complete_putaway(putaway, self.bin)
        )
        pick, _order = self.make_pick_task()
        result = self.pick(pick, 10)
        self.assertEqual(mobile.complete_pick(pick, []), result)
        self.assertEqual(self.count_charges(pick), 1)
        pack = result["pack_task"]
        mobile.complete_pack(pack)
        mobile.complete_pack(pack)
        self.assertEqual(self.count_charges(pack), 1)
        self.assertEqual(mobile.create_delivery_note(pack), mobile.create_delivery_note(pack))
        self.assertEqual(self.count_charges(pack, "Shipping"), 1)

    def test_retry_that_overlaps_the_first_try(self):
        """The first try is saved after this one looked for it."""
        request_id = random_string(20)
        first = self.receive(request_id=request_id)
        lookup = mobile._get_receipt_of_request
        answers = iter([None, first["name"]])
        rollback = frappe.db.rollback
        mobile._get_receipt_of_request = lambda request_id: next(answers)
        frappe.db.rollback = lambda *args, **kwargs: None
        try:
            self.assertEqual(self.receive(request_id=request_id)["name"], first["name"])
        finally:
            mobile._get_receipt_of_request = lookup
            frappe.db.rollback = rollback

    def test_asn_is_received_once(self):
        asn = self.make_asn()
        self.receive(asn=asn)
        self.assertRaisesRegex(frappe.ValidationError, "already received", self.receive, asn=asn)

    def test_expected_qty_is_in_the_stock_unit(self):
        self.assertEqual(mobile.get_asn(self.make_asn(5, "Box"))["items"][0]["expected_qty"], 60)

    def test_receiving_condition(self):
        for qty, condition in ((90, "Short"), (100, "Good"), (110, "Over")):
            name = self.receive(qty, asn=self.make_asn())["name"]
            self.assertEqual(frappe.db.get_value("Receiving Line", {"parent": name}, "condition"), condition)
        self.assertRaisesRegex(frappe.ValidationError, "quantity you received", self.receive, 0)

    def test_short_pick_ships_only_what_was_picked(self):
        self.receive()
        pick, _order = self.make_pick_task(10)
        self.assertRaisesRegex(frappe.ValidationError, "Nothing was picked", self.pick, pick, 0)
        self.assertRaisesRegex(frappe.ValidationError, "between 0 and", self.pick, pick, 11)
        pack = self.pick(pick, 6)["pack_task"]
        self.assertEqual(mobile.get_task("pack", pack)["items"][0]["qty"], 6)
        mobile.complete_pack(pack)
        note = mobile.create_delivery_note(pack)["delivery_note"]
        self.assertEqual(frappe.db.get_value("Delivery Note Item", {"parent": note}, "sum(qty)"), 6)

    def test_line_picked_as_zero_is_not_packed(self):
        self.receive()
        pick, _order = self.make_pick_task(10)

        def add_line():
            doc = frappe.get_doc("Pick Task", pick)
            doc.append("items", {"item_code": ITEM, "qty": 4, "from_location": self.dock, "status": "Pending"})
            doc.save()
            return [row.name for row in doc.items]

        first, second = self.as_admin(add_line)
        pack = mobile.complete_pick(
            pick, [{"row": first, "picked_qty": 10}, {"row": second, "picked_qty": 0}]
        )["pack_task"]
        self.assertEqual([row["qty"] for row in mobile.get_task("pack", pack)["items"]], [10])

    def test_only_the_assigned_person_or_a_supervisor_works_on_a_task(self):
        name = frappe.db.get_value("Putaway Task", {"receiving_ref": self.receive()["name"]}, "name")
        mobile.assign_task("putaway", name, OPERATOR)

        frappe.set_user(OTHER_OPERATOR)
        self.assertFalse(mobile.get_task("putaway", name)["can_work"])
        self.assertRaisesRegex(
            frappe.ValidationError, "assigned to", mobile.complete_putaway, name, self.bin
        )
        self.assertRaises(frappe.PermissionError, mobile.assign_task, "putaway", name, OTHER_OPERATOR)
        self.assertEqual(mobile.get_staff(), [])

        frappe.set_user(SUPERVISOR)
        self.assertIn(OTHER_OPERATOR, [user.name for user in mobile.get_staff()])
        self.assertRaisesRegex(
            frappe.ValidationError, "no warehouse role", mobile.assign_task, "putaway", name, OFFICE_USER
        )
        self.assertEqual(mobile.assign_task("putaway", name, OTHER_OPERATOR)["assigned_to"], OTHER_OPERATOR)

        frappe.set_user(OTHER_OPERATOR)
        mobile.complete_putaway(name, self.bin)

    def test_putaway_refuses_a_wrong_location(self):
        name = frappe.db.get_value("Putaway Task", {"receiving_ref": self.receive()["name"]}, "name")
        self.assertRaisesRegex(
            frappe.ValidationError, "blocked", mobile.complete_putaway, name, self.blocked_bin
        )
        self.assertEqual([row.warehouse for row in mobile.find_locations(CLIENT, "LOC-MT Bin 1")], [self.bin])
        self.assertEqual(mobile.find_locations(CLIENT, "LOC-MT Bin 2"), [])

    def test_cancelled_putaway_cannot_be_completed(self):
        receipt = self.receive()["name"]
        name = frappe.db.get_value("Putaway Task", {"receiving_ref": receipt}, "name")
        self.as_admin(lambda: frappe.get_doc("Receiving", receipt).cancel())
        self.assertRaisesRegex(frappe.ValidationError, "cancelled", mobile.complete_putaway, name, self.bin)

    def test_scan_finds_the_item(self):
        self.assertEqual([item.item_code for item in mobile.find_items(BARCODE)], [ITEM])
        self.assertIn(ITEM, [item.item_code for item in mobile.find_items("mobile test")])

    def test_prices_are_never_sent(self):
        self.receive()
        pick, _order = self.make_pick_task()
        answers = [mobile.get_client_options(CLIENT), mobile.get_task("pick", pick), mobile.get_list("pick")]
        self.assertNotIn("rate", frappe.as_json(answers))

    def test_users_without_a_warehouse_role_are_refused(self):
        for user in (OFFICE_USER, "Guest"):
            frappe.set_user(user)
            for call in (
                mobile.get_home, mobile.get_receiving_options, mobile.get_staff, mobile.get_profile,
                lambda: mobile.get_list("pick"), lambda: mobile.find_items("a"), lambda: self.receive(),
                lambda: mobile.get_client_options(CLIENT), lambda: mobile.create_delivery_note("x"),
                lambda: mobile.find_locations(CLIENT),
            ):
                self.assertRaises(frappe.PermissionError, call)

    def test_operator_cannot_release_a_wave(self):
        def make():
            order = frappe.get_doc(
                doctype="Client Order", client=CLIENT, order_date=today(),
                items=[{"item_code": ITEM, "qty": 1, "uom": "Nos"}],
            ).insert()
            order.submit()
            return frappe.get_doc(
                doctype="Wave", wave_date=today(), picking_strategy="Single Order", status="Planning",
                orders=[{"client_order": order.name}],
            ).insert().name

        self.receive()
        wave = self.as_admin(make)
        self.assertRaises(frappe.PermissionError, release_wave, wave)
        frappe.set_user(SUPERVISOR)
        release_wave(wave)

    def test_sign_in_keeps_the_same_key(self):
        frappe.set_user("Administrator")
        self.assertEqual(mobile._get_token(OPERATOR), mobile._get_token(OPERATOR))
