import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, today

from warehouse_3pl.warehouse_3pl.doctype.rate_card.rate_card import get_rate
from warehouse_3pl.warehouse_3pl.doctype.rate_card.test_rate_card import (
    get_or_create_test_client,
    make_rate_card,
)
from warehouse_3pl.warehouse_3pl.utils.billing import create_billing_transaction, create_minimum_charge_top_ups
from warehouse_3pl.warehouse_3pl.utils.services import get_available_services

ITEM = "_Test Rate Date Item"


class TestRateCardDates(FrappeTestCase):
    """A Rate Card sets the prices from Effective From up to and including Effective To."""

    def setUp(self):
        self.client = get_or_create_test_client().name
        frappe.clear_messages()

    def tearDown(self):
        frappe.db.rollback()

    def card(self, start, end=None, rate=2, status="Active", minimum=0):
        """start and end: days from today, or a date."""
        date = lambda day: add_days(today(), day) if isinstance(day, int) else day
        return make_rate_card(self.client, date(start), status, date(end), [
            {"activity_type": "Receiving", "uom": "Per Unit", "rate": rate, "minimum_charge": minimum},
            {"activity_type": "VAS-Labeling", "uom": "Per Unit", "rate": rate},
        ]).insert(ignore_permissions=True)

    def rate(self, day=0):
        return get_rate(self.client, "Receiving", "Per Unit", add_days(today(), day))[0]

    def charge(self, day=None):
        return create_billing_transaction(
            self.client, "Receiving", 10, "Receiving", "TEST-DATES",
            transaction_date=None if day is None else add_days(today(), day),
        )

    def test_ended_card_is_not_used(self):
        self.card(-30, -1)
        self.assertIsNone(self.charge())
        self.assertIn("no active Rate Card", frappe.get_message_log()[-1]["message"])
        self.assertEqual(get_available_services(self.client), [])

    def test_card_is_used_up_to_and_including_its_last_day(self):
        self.card(-30, 0)
        self.assertEqual((self.rate(), self.rate(1)), (2, 0))

    def test_open_card_applies_again_when_a_short_card_ends(self):
        self.card(-60, rate=2)
        self.card(-20, -10, rate=1)
        self.assertEqual((self.rate(), self.rate(-10), self.rate(-21)), (2, 1, 2))

    def test_late_entry_gets_the_price_of_its_own_date(self):
        self.card(-60, -11, rate=2)
        self.card(-10, rate=3)
        self.assertEqual(frappe.db.get_value("Billing Transaction", self.charge(-15), "rate"), 2)
        self.assertEqual(frappe.db.get_value("Billing Transaction", self.charge(), "rate"), 3)

    def test_late_entry_after_the_old_card_was_set_to_expired(self):
        self.card(-60, rate=2, status="Expired")
        self.card(-10, rate=3)
        self.assertEqual((self.rate(-15), self.rate()), (2, 3))

    def test_expired_card_is_never_used_for_today(self):
        self.card(-60, rate=2, status="Expired")
        self.card(-50, 30, rate=2, status="Expired")
        self.assertEqual(self.rate(), 0)

    def test_expired_card_without_end_or_successor_is_not_used(self):
        self.card(-60, status="Expired")
        self.assertEqual(self.rate(-15), 0)

    def test_receiving_uses_prices_and_services_of_its_date(self):
        self.card(-60, -11, rate=2)
        if not frappe.db.exists("Item", ITEM):
            frappe.get_doc(doctype="Item", item_code=ITEM, item_group="All Item Groups", stock_uom="Nos").insert()
        company = frappe.get_all("Company", limit=1, pluck="name")[0]
        receipt = frappe.get_doc(
            doctype="Receiving", client=self.client, receiving_date=add_days(today(), -15),
            staging_location=frappe.db.get_value("Warehouse", {"is_group": 0, "company": company}),
            items=[{"item_code": ITEM, "received_qty": 10}],
        ).insert()
        self.assertEqual([row.activity_type for row in receipt.services], ["VAS-Labeling"])
        receipt.services[0].selected = 1
        receipt.submit()
        charges = frappe.get_all("Billing Transaction", {"source_name": receipt.name}, ["activity_type", "amount"])
        self.assertEqual(sorted((c.activity_type, c.amount) for c in charges), [("Receiving", 20), ("VAS-Labeling", 20)])

    def top_ups(self):
        frappe.get_doc(
            doctype="Billing Transaction", client=self.client, activity_type="Receiving", qty=10, uom="Per Unit",
            rate=2, transaction_date="2025-02-05",
        ).insert(ignore_permissions=True)
        create_minimum_charge_top_ups("2025-02")
        return frappe.get_all(
            "Billing Transaction", {"client": self.client, "source_doctype": "Rate Card"}, ["amount", "source_name"], as_list=True
        )

    def test_minimum_of_a_card_that_ended_during_the_month(self):
        card = self.card("2025-01-01", "2025-02-15", minimum=100)
        self.assertEqual(self.top_ups(), ((80, card.name),))

    def test_no_minimum_from_a_card_that_ended_before_the_month(self):
        self.card("2025-01-01", "2025-01-31", minimum=100)
        self.assertEqual(self.top_ups(), ())

    def test_minimum_comes_from_the_card_in_force_at_month_end(self):
        card = self.card("2025-01-01", minimum=100)
        self.card("2025-02-01", "2025-02-15", minimum=500)
        self.assertEqual(self.top_ups(), ((80, card.name),))
