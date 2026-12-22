from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from warehouse_3pl.warehouse_3pl.utils.billing import (
    create_billing_transaction,
    create_minimum_charge_top_ups,
)


def get_or_create_test_client():
    """Return existing test client or create a new one."""
    if frappe.db.exists("Customer", "_Test BT Client"):
        return frappe.get_doc("Customer", "_Test BT Client")

    customer = frappe.get_doc({
        "doctype": "Customer",
        "customer_name": "_Test BT Client",
        "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups",
        "territory": frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories",
        "is_3pl_client": 1,
    })
    customer.insert(ignore_permissions=True)
    return customer


def make_active_rate_card(client):
    """Create an active Rate Card with Receiving, Storage, and Picking lines."""
    doc = frappe.get_doc({
        "doctype": "Rate Card",
        "client": client,
        "effective_from": today(),
        "status": "Active",
        "rate_lines": [
            {"activity_type": "Receiving", "uom": "Per Pallet", "rate": 12.50, "minimum_charge": 0},
            {"activity_type": "Storage", "uom": "Per Pallet", "rate": 8.00, "minimum_charge": 500},
            {"activity_type": "Picking", "uom": "Per Unit", "rate": 0.50, "minimum_charge": 0},
        ],
    })
    doc.insert(ignore_permissions=True)
    return doc


class TestBillingTransaction(FrappeTestCase):

    def setUp(self):
        self.client = get_or_create_test_client()
        self.rate_card = make_active_rate_card(self.client.name)

    def tearDown(self):
        frappe.db.rollback()

    # ------------------------------------------------------------------
    # Test 1: Create billing transaction — verify amount and billing_period
    # ------------------------------------------------------------------
    def test_create_billing_transaction(self):
        bt = frappe.get_doc({
            "doctype": "Billing Transaction",
            "client": self.client.name,
            "activity_type": "Receiving",
            "qty": 10,
            "uom": "Per Pallet",
            "rate": 12.50,
            "transaction_date": today(),
            "source_doctype": "Inbound Shipment",
            "source_name": "TEST-001",
        })
        bt.insert(ignore_permissions=True)

        saved = frappe.get_doc("Billing Transaction", bt.name)
        self.assertEqual(saved.amount, 125.0)
        self.assertEqual(saved.billing_period, today()[:7])

    # ------------------------------------------------------------------
    # Test 2: Auto-calculate amount (rate * qty)
    # ------------------------------------------------------------------
    def test_auto_calculate_amount(self):
        bt = frappe.get_doc({
            "doctype": "Billing Transaction",
            "client": self.client.name,
            "activity_type": "Picking",
            "qty": 200,
            "uom": "Per Unit",
            "rate": 0.50,
            "transaction_date": today(),
            "source_doctype": "Pick List",
            "source_name": "TEST-002",
        })
        bt.insert(ignore_permissions=True)

        self.assertEqual(bt.amount, 100.0)

    # ------------------------------------------------------------------
    # Test 3: Billing helper creates transaction using rate card lookup
    # ------------------------------------------------------------------
    def test_helper_creates_transaction(self):
        bt_name = create_billing_transaction(
            client=self.client.name,
            activity_type="Receiving",
            qty=5,
            source_doctype="Inbound Shipment",
            source_name="TEST-003",
            uom="Per Pallet",
        )

        self.assertIsNotNone(bt_name)
        bt = frappe.get_doc("Billing Transaction", bt_name)
        self.assertEqual(bt.client, self.client.name)
        self.assertEqual(bt.activity_type, "Receiving")
        self.assertEqual(bt.qty, 5)
        self.assertEqual(bt.rate, 12.50)
        self.assertEqual(bt.amount, 62.50)

    # ------------------------------------------------------------------
    # Test 4: Billing helper returns None when no rate configured
    # ------------------------------------------------------------------
    def test_helper_returns_none_when_no_rate(self):
        bt_name = create_billing_transaction(
            client=self.client.name,
            activity_type="VAS-Kitting",
            qty=10,
            source_doctype="Work Order",
            source_name="TEST-004",
            uom="Per Unit",
        )

        self.assertIsNone(bt_name)

    # ------------------------------------------------------------------
    # Tests 5-9: Warn the user when work is completed without a rate
    # ------------------------------------------------------------------
    def _log(self, activity_type, uom="Per Unit"):
        frappe.clear_messages()
        bt_name = create_billing_transaction(
            client=self.client.name,
            activity_type=activity_type,
            qty=10,
            source_doctype="Pick Task",
            source_name="TEST-WARN",
            uom=uom,
        )
        return bt_name, " ".join(m.get("message", "") for m in frappe.get_message_log())

    def test_warns_when_activity_missing_from_rate_card(self):
        bt_name, message = self._log("Packing")

        self.assertIsNone(bt_name)
        self.assertIn(self.client.name, message)
        self.assertIn("Packing", message)
        self.assertIn(self.rate_card.name, message)

    def test_warns_when_only_the_unit_differs(self):
        # The rate card has Receiving, but Per Pallet
        bt_name, message = self._log("Receiving", uom="Per Unit")

        self.assertIsNone(bt_name)
        self.assertIn("Receiving", message)
        self.assertIn("Per Unit", message)

    def test_warns_when_client_has_no_active_rate_card(self):
        self.rate_card.db_set("status", "Draft")
        bt_name, message = self._log("Picking")

        self.assertIsNone(bt_name)
        self.assertIn(self.client.name, message)
        self.assertIn("no active Rate Card", message)

    def test_no_warning_when_rate_exists(self):
        bt_name, message = self._log("Picking")

        self.assertIsNotNone(bt_name)
        self.assertEqual(message, "")

    def test_no_warning_when_rate_is_deliberately_zero(self):
        self.rate_card.append("rate_lines", {"activity_type": "Packing", "uom": "Per Unit", "rate": 0})
        self.rate_card.save(ignore_permissions=True)
        bt_name, message = self._log("Packing")

        self.assertIsNone(bt_name)
        self.assertEqual(message, "")


class TestMonthlyMinimumCharge(FrappeTestCase):
    """Minimum Charge is a fee per month, for activities the client used in that month."""

    PERIOD = "2025-02"

    def setUp(self):
        self.client = get_or_create_test_client().name
        self.card = self.make_card("2025-01-01", minimum=500)

    def tearDown(self):
        frappe.db.rollback()

    def make_card(self, effective_from, minimum, status="Active"):
        return frappe.get_doc({
            "doctype": "Rate Card",
            "client": self.client,
            "effective_from": effective_from,
            "status": status,
            "rate_lines": [
                {"activity_type": "Picking", "uom": "Per Unit", "rate": 2, "minimum_charge": minimum},
                {"activity_type": "Packing", "uom": "Per Unit", "rate": 1, "minimum_charge": 100},
                {"activity_type": "Shipping", "uom": "Per Order", "rate": 5, "minimum_charge": 0},
            ],
        }).insert(ignore_permissions=True)

    def charge(self, qty, date="2025-02-10", activity_type="Picking", uom="Per Unit", rate=2):
        return frappe.get_doc({
            "doctype": "Billing Transaction",
            "client": self.client,
            "activity_type": activity_type,
            "qty": qty,
            "uom": uom,
            "rate": rate,
            "transaction_date": date,
        }).insert(ignore_permissions=True)

    def top_ups(self):
        return frappe.get_all(
            "Billing Transaction",
            {"client": self.client, "source_doctype": "Rate Card"},
            ["activity_type", "uom", "qty", "rate", "amount", "source_name", "billing_period", "transaction_date"],
        )

    def run_month(self):
        create_minimum_charge_top_ups(self.PERIOD)
        return self.top_ups()

    def test_tops_up_to_the_minimum_once_for_the_month(self):
        self.charge(100)
        self.charge(60, date="2025-02-28")
        rows = self.run_month()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].activity_type, "Picking")
        self.assertEqual((rows[0].qty, rows[0].rate, rows[0].amount), (1, 180, 180))
        self.assertEqual(rows[0].source_name, self.card.name)
        self.assertEqual(rows[0].billing_period, self.PERIOD)
        self.assertEqual(str(rows[0].transaction_date), "2025-02-28")

    def test_running_again_adds_nothing(self):
        self.charge(100)
        self.run_month()
        self.assertEqual(len(self.run_month()), 1)

    def test_no_top_up_at_or_above_the_minimum(self):
        self.charge(250)
        self.assertEqual(self.run_month(), [])

    def test_no_top_up_for_unused_activity_or_client(self):
        self.assertEqual(self.run_month(), [])

    def test_no_top_up_when_the_line_has_no_minimum(self):
        self.charge(1, activity_type="Shipping", uom="Per Order", rate=5)
        self.assertEqual(self.run_month(), [])

    def test_other_months_and_units_do_not_count(self):
        self.charge(100)
        self.charge(500, date="2025-01-31")
        self.charge(500, date="2025-03-01")
        self.charge(500, uom="Per Order")
        self.assertEqual([r.amount for r in self.run_month()], [300])

    def test_uses_the_card_that_applied_in_that_month(self):
        self.card.db_set("status", "Expired")
        self.make_card("2025-03-01", minimum=900)
        self.charge(100)
        rows = self.run_month()

        self.assertEqual([(r.amount, r.source_name) for r in rows], [(300, self.card.name)])

    def test_draft_card_is_ignored(self):
        self.card.db_set("status", "Draft")
        self.charge(100)
        self.assertEqual(self.run_month(), [])

    def test_monthly_job_bills_the_previous_month(self):
        self.charge(100)
        with patch("warehouse_3pl.warehouse_3pl.utils.billing.today", return_value="2025-03-01"):
            create_minimum_charge_top_ups()
        self.assertEqual([r.amount for r in self.top_ups()], [300])
        self.assertIn(
            "warehouse_3pl.warehouse_3pl.utils.billing.create_minimum_charge_top_ups",
            frappe.get_hooks("scheduler_events", app_name="warehouse_3pl")["monthly"],
        )

    def test_one_failing_client_does_not_stop_the_others(self):
        from warehouse_3pl.warehouse_3pl.utils import billing

        other = frappe.copy_doc(frappe.get_doc("Customer", self.client))
        other.customer_name = "_Test BT Broken Client"
        other.insert(ignore_permissions=True)
        self.charge(100)
        broken = self.charge(1)
        broken.db_set("client", other.name)
        real = billing.top_up_client

        def fail_for_other(client, *args):
            if client == other.name:
                raise ValueError("broken")
            real(client, *args)

        with patch.object(billing, "top_up_client", side_effect=fail_for_other):
            rows = self.run_month()

        self.assertEqual([r.amount for r in rows], [300])
        self.assertTrue(frappe.db.exists("Error Log", {"method": ("like", f"%{other.name}%")}))
