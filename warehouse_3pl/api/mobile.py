"""Methods used by the mobile app for warehouse floor staff.

The app never writes documents directly. Each action has one method here, which checks the
role, locks the document, and can be sent twice without doing the work twice.
Prices are never returned: floor staff do not need them.
"""

import frappe
from frappe import _
from frappe.auth import LoginManager
from frappe.rate_limiter import rate_limit
from frappe.twofactor import should_run_2fa
from frappe.utils import cint, flt, today
from frappe.utils.password import get_decrypted_password

from warehouse_3pl import __version__
from warehouse_3pl.warehouse_3pl.utils.services import _get_services

OPERATOR = "Warehouse Operator"
SUPERVISOR = "Warehouse Supervisor"
MANAGER_ROLES = {SUPERVISOR, "System Manager"}
APP_ROLES = MANAGER_ROLES | {OPERATOR}

TASK_DOCTYPES = {"putaway": "Putaway Task", "pick": "Pick Task", "pack": "Pack Task", "ship": "Pack Task"}
RECEIVING_LOCATIONS = ["Receiving Dock", "Dock", "Staging"]
LIST_LIMIT = 100
SEARCH_LIMIT = 20


# Access


def _check_app_user():
    if not APP_ROLES & set(frappe.get_roles()):
        frappe.throw(
            _("Your user has no warehouse role. Ask your administrator for {0}.").format(_(OPERATOR)),
            frappe.PermissionError,
        )


def _is_manager():
    return bool(MANAGER_ROLES & set(frappe.get_roles()))


def _get_task_doctype(kind):
    if kind not in TASK_DOCTYPES:
        frappe.throw(_("Unknown kind of work: {0}").format(kind))
    return TASK_DOCTYPES[kind]


def _lock_task(doctype, name):
    """Load a task for a change. A second tap waits here and then sees the finished task."""
    _check_app_user()
    doc = frappe.get_doc(doctype, name, for_update=True)
    doc.check_permission("write")
    return doc


def _take_task(doc):
    """Only the assigned person or a supervisor works on a task. A free task goes to whoever starts it."""
    if not doc.assigned_to:
        doc.db_set("assigned_to", frappe.session.user)
    elif doc.assigned_to != frappe.session.user and not _is_manager():
        frappe.throw(_("This task is assigned to {0}").format(_get_full_name(doc.assigned_to)))


def _get_full_name(user):
    return frappe.db.get_value("User", user, "full_name") or user if user else None


@frappe.whitelist(allow_guest=True, methods=["GET"])
def site_info():
    """Guest access: the app checks a typed site address before anyone can sign in. No site data."""
    return {"app": "warehouse_3pl", "version": __version__}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=60 * 10)
def login(usr: str, pwd: str, device: str = "web"):
    """Guest access: this is the sign-in itself. Frappe checks the password and locks out guessing."""
    login_manager = LoginManager()
    login_manager.authenticate(user=usr, pwd=pwd)
    user = login_manager.user
    if not APP_ROLES & set(frappe.get_roles(user)):
        frappe.throw(_("This user has no warehouse role"), frappe.PermissionError)
    if should_run_2fa(user):
        frappe.throw(_("This user signs in with a second step, which the mobile app does not support yet"))

    if device == "android":
        return {**_get_profile(user), **_get_token(user)}
    login_manager.post_login()
    return _get_profile(user)


def _get_token(user):
    """The same key on every sign-in. A new one would sign out the user's other phones."""
    secret = get_decrypted_password("User", user, "api_secret", raise_exception=False)
    doc = frappe.get_doc("User", user)
    if not (doc.api_key and secret):
        secret = frappe.generate_hash(length=32)
        doc.api_key = doc.api_key or frappe.generate_hash(length=15)
        doc.api_secret = secret
        doc.save(ignore_permissions=True)
    return {"api_key": doc.api_key, "api_secret": secret}


@frappe.whitelist(methods=["POST"])
def logout():
    frappe.local.login_manager.logout()


@frappe.whitelist(methods=["GET"])
def get_profile():
    _check_app_user()
    return _get_profile(frappe.session.user)


def _get_profile(user):
    return {
        "user": user,
        "full_name": _get_full_name(user),
        "can_assign": bool(MANAGER_ROLES & set(frappe.get_roles(user))),
    }


# Lists


@frappe.whitelist(methods=["GET"])
def get_home():
    """Open work for each step, and how much of it is assigned to this user."""
    _check_app_user()
    user = frappe.session.user
    ship = _get_tasks_to_ship()
    counts = {"receive": {"open": frappe.db.count("ASN", _open_asn_filters())}}
    for kind, doctype in (("putaway", "Putaway Task"), ("pick", "Pick Task"), ("pack", "Pack Task")):
        filters = {"status": ("in", ("Pending", "In Progress"))}
        counts[kind] = {
            "open": frappe.db.count(doctype, filters),
            "mine": frappe.db.count(doctype, {**filters, "assigned_to": user}),
        }
    counts["ship"] = {"open": len(ship)}
    return counts


def _open_asn_filters():
    return {"docstatus": 1, "status": ("in", ("Confirmed", "Receiving"))}


@frappe.whitelist(methods=["GET"])
def get_list(kind: str):
    _check_app_user()
    if kind == "receive":
        return _get_open_asns()
    if kind == "putaway":
        return _get_putaway_tasks()
    if kind == "ship":
        return _add_order_details(_get_tasks_to_ship(), "Pack Task Line", "qty")
    doctype = _get_task_doctype(kind)
    tasks = frappe.get_list(
        doctype,
        {"status": ("in", ("Pending", "In Progress"))},
        ["name", "client", "client_order", "status", "assigned_to"],
        order_by="creation",
        limit=LIST_LIMIT,
    )
    return _add_order_details(tasks, f"{doctype} Line", "qty")


def _get_open_asns():
    asns = frappe.get_list(
        "ASN",
        _open_asn_filters(),
        ["name", "client", "expected_date", "supplier_ref"],
        order_by="expected_date",
        limit=LIST_LIMIT,
    )
    totals = _get_line_totals("ASN Line", [asn.name for asn in asns], "expected_qty")
    for asn in asns:
        asn.update(totals.get(asn.name, {}))
    return asns


def _get_putaway_tasks():
    tasks = frappe.get_list(
        "Putaway Task",
        {"status": ("in", ("Pending", "In Progress"))},
        ["name", "client", "status", "assigned_to", "receiving_ref", "item_code", "qty", "target_location"],
        order_by="creation",
        limit=LIST_LIMIT,
    )
    items = _get_items({task.item_code for task in tasks})
    places = _get_places({task.target_location for task in tasks})
    for task in tasks:
        task.item = items[task.item_code]
        task.target = places[task.target_location]
    return _add_assignee_names(tasks)


def _get_tasks_to_ship():
    """Packed orders whose goods have not left yet."""
    pack_task = frappe.qb.DocType("Pack Task")
    order = frappe.qb.DocType("Client Order")
    return (
        frappe.qb.from_(pack_task)
        .join(order)
        .on(order.name == pack_task.client_order)
        .select(
            pack_task.name,
            pack_task.client,
            pack_task.client_order,
            pack_task.assigned_to,
            pack_task.carton_count,
            pack_task.total_weight_kg,
        )
        .where(pack_task.status == "Complete")
        .where(pack_task.delivery_note.isnull() | (pack_task.delivery_note == ""))
        .where(order.status == "Packed")
        .orderby(pack_task.modified)
        .run(as_dict=True)
    )


def _add_order_details(tasks, line_doctype, qty_field):
    orders = {
        order.name: order
        for order in frappe.get_all(
            "Client Order",
            {"name": ("in", [task.client_order for task in tasks] or [""])},
            ["name", "priority", "ship_by_date", "client_ref"],
        )
    }
    totals = _get_line_totals(line_doctype, [task.name for task in tasks], qty_field)
    for task in tasks:
        order = orders.get(task.client_order, {})
        task.priority = order.get("priority")
        task.ship_by_date = order.get("ship_by_date")
        task.client_ref = order.get("client_ref")
        task.update(totals.get(task.name, {}))
    ranks = {"Urgent": 0, "High": 1, "Normal": 2, "Low": 3}
    tasks.sort(key=lambda task: (ranks.get(task.priority, 2), str(task.ship_by_date or "9999")))
    return _add_assignee_names(tasks)


def _add_assignee_names(tasks):
    users = {task.assigned_to for task in tasks if task.assigned_to}
    names = dict(
        frappe.get_all("User", {"name": ("in", list(users) or [""])}, ["name", "full_name"], as_list=True)
    )
    for task in tasks:
        task.assigned_name = names.get(task.assigned_to)
    return tasks


def _get_line_totals(line_doctype, parents, qty_field):
    line = frappe.qb.DocType(line_doctype)
    from frappe.query_builder.functions import Count, Sum

    if not parents:
        return {}
    rows = (
        frappe.qb.from_(line)
        .select(line.parent, Count("*").as_("lines"), Sum(line[qty_field]).as_("qty"))
        .where(line.parent.isin(parents))
        .groupby(line.parent)
        .run(as_dict=True)
    )
    return {row.parent: {"lines": row.lines, "qty": row.qty} for row in rows}


# Items and places, with every code a scanner may read


def _get_items(item_codes, client=None):
    item_codes = list(item_codes) or [""]
    items = {
        item.item_code: item
        for item in frappe.get_all(
            "Item", {"name": ("in", item_codes)}, ["name as item_code", "item_name", "stock_uom as uom"]
        )
    }
    for item in items.values():
        item.codes = [item.item_code]
    for row in frappe.get_all("Item Barcode", {"parent": ("in", item_codes)}, ["parent", "barcode"]):
        items[row.parent].codes.append(row.barcode)
    return items


def _get_places(warehouses):
    warehouses = list(warehouses) or [""]
    places = {
        row.warehouse: row
        for row in frappe.get_all(
            "Warehouse", {"name": ("in", warehouses)}, ["name as warehouse", "warehouse_name as label"]
        )
    }
    for place in places.values():
        place.codes = [place.warehouse, place.label]
    for row in frappe.get_all(
        "Warehouse Location", {"warehouse": ("in", warehouses)}, ["warehouse", "barcode"]
    ):
        if row.barcode and row.warehouse in places:
            places[row.warehouse].codes.append(row.barcode)
    return places


@frappe.whitelist(methods=["GET"])
def find_items(text: str):
    """Items for a scanned code, else items whose code or name contains the text."""
    _check_app_user()
    text = text.strip()
    if not text:
        return []
    active = {"disabled": 0, "is_stock_item": 1, "has_variants": 0}
    code = frappe.db.get_value("Item Barcode", {"barcode": text}, "parent") or text
    found = frappe.get_all("Item", {**active, "name": code}, pluck="name")
    if not found:
        found = frappe.get_all(
            "Item",
            filters=active,
            or_filters={"name": ("like", f"%{text}%"), "item_name": ("like", f"%{text}%")},
            pluck="name",
            order_by="name",
            limit=SEARCH_LIMIT,
        )
    items = _get_items(found)
    return [items[name] for name in found]


@frappe.whitelist(methods=["GET"])
def find_locations(client: str, text: str = ""):
    """Bins this client's goods may go to: a scanned code, else a search."""
    _check_app_user()
    text = text.strip()
    location = frappe.qb.DocType("Warehouse Location")
    query = (
        frappe.qb.from_(location)
        .select(location.warehouse)
        .distinct()
        .where(location.status.isin(["Available", "Occupied"]))
        .where(location.owning_client.isnull() | location.owning_client.isin(["", client]))
        .orderby(location.warehouse)
        .limit(SEARCH_LIMIT)
    )
    found = []
    if text:
        found = query.where((location.barcode == text) | (location.warehouse == text)).run(pluck=True)
        query = query.where(location.barcode.like(f"%{text}%") | location.warehouse.like(f"%{text}%"))
    found = found or query.run(pluck=True)
    places = _get_places(found)
    return [places[name] for name in found]


def _check_location(warehouse, client):
    rows = frappe.get_all("Warehouse Location", {"warehouse": warehouse}, ["status", "owning_client"])
    if not rows:
        frappe.throw(_("{0} is not a warehouse location").format(warehouse))
    if not any(row.status in ("Available", "Occupied") for row in rows):
        frappe.throw(_("Location {0} is blocked or under maintenance").format(warehouse))
    if not any(row.owning_client in (None, "", client) for row in rows):
        frappe.throw(_("Location {0} is reserved for another client").format(warehouse))


# Receiving


@frappe.whitelist(methods=["GET"])
def get_receiving_options():
    _check_app_user()
    docks = frappe.get_all(
        "Warehouse Location",
        {"location_type": ("in", RECEIVING_LOCATIONS), "status": ("in", ("Available", "Occupied"))},
        pluck="warehouse",
        distinct=True,
    ) or frappe.get_all("Warehouse", {"is_group": 0, "disabled": 0}, pluck="name", limit=LIST_LIMIT)
    return {
        "clients": frappe.get_all("Customer", {"is_3pl_client": 1, "disabled": 0}, pluck="name", order_by="name"),
        "staging_locations": sorted(_get_places(docks).values(), key=lambda place: place.label),
    }


@frappe.whitelist(methods=["GET"])
def get_client_options(client: str):
    """Open jobs and the services staff can tick for one client."""
    _check_app_user()
    return {
        "jobs": frappe.get_all(
            "Warehouse Job Record",
            {"client": client, "docstatus": ("<", 2), "job_status": ("not in", ("Completed", "Closed", "Cancelled"))},
            pluck="name",
            order_by="creation desc",
            limit=LIST_LIMIT,
        ),
        "services": _get_service_choices(client),
    }


def _get_service_choices(client, rows=()):
    ticked = {(row.activity_type, row.uom): row for row in rows if row.selected}
    choices = []
    for line in _get_services(client):
        row = ticked.get((line.activity_type, line.uom))
        choices.append({
            "activity_type": line.activity_type,
            "uom": line.uom,
            "selected": bool(row),
            "qty": row.qty if row else 0,
        })
    return choices


def _set_ticked_services(doc, services):
    """The rates come from the Rate Card when the document is validated."""
    doc.set("services", [])
    for row in services or []:
        doc.append("services", {
            "selected": 1,
            "activity_type": row.get("activity_type"),
            "uom": row.get("uom"),
            "qty": flt(row.get("qty")),
        })


@frappe.whitelist(methods=["GET"])
def get_asn(name: str):
    _check_app_user()
    asn = frappe.get_doc("ASN", name)
    asn.check_permission("read")
    items = _get_items({row.item_code for row in asn.items})
    return {
        "name": asn.name,
        "client": asn.client,
        "warehouse_job": asn.warehouse_job,
        "expected_date": asn.expected_date,
        "supplier_ref": asn.supplier_ref,
        "notes": asn.notes,
        "is_open": asn.docstatus == 1 and asn.status in ("Confirmed", "Receiving"),
        "items": [
            {**items[row.item_code], "expected_qty": _get_stock_qty(row), "lot_no": row.lot_no}
            for row in asn.items
        ],
        "services": _get_service_choices(asn.client),
    }


def _get_stock_qty(row):
    """Expected quantity in the item's stock unit, which is what staff count."""
    if not row.uom or row.uom == frappe.get_cached_value("Item", row.item_code, "stock_uom"):
        return row.expected_qty
    factor = frappe.db.get_value(
        "UOM Conversion Detail", {"parent": row.item_code, "uom": row.uom}, "conversion_factor"
    )
    return flt(row.expected_qty * (factor or 1), 3)


@frappe.whitelist(methods=["POST"])
def submit_receipt(
    request_id: str,
    client: str,
    staging_location: str,
    items: list,
    asn: str | None = None,
    warehouse_job: str | None = None,
    services: list | None = None,
):
    """Create and submit a Receiving. The same request_id always gives the same Receiving."""
    _check_app_user()
    if not request_id.strip():
        frappe.throw(_("Request id is missing"))
    if name := _get_receipt_of_request(request_id):
        return _get_receipt_result(name)
    if asn:
        _check_asn_is_open(asn, client)

    doc = frappe.get_doc({
        "doctype": "Receiving",
        "mobile_request_id": request_id,
        "asn": asn,
        "client": client,
        "warehouse_job": warehouse_job,
        "receiving_date": today(),
        "received_by": frappe.session.user,
        "staging_location": staging_location,
        "items": [_get_receipt_line(row, bool(asn)) for row in items],
    })
    if not any(row.received_qty > 0 for row in doc.items):
        frappe.throw(_("Enter the quantity you received"))
    _set_ticked_services(doc, services)
    try:
        doc.insert()
    except frappe.UniqueValidationError:
        # The first try of this request finished while this one was waiting
        frappe.db.rollback()
        frappe.clear_messages()
        return _get_receipt_result(_get_receipt_of_request(request_id))
    doc.submit()
    return _get_receipt_result(doc.name)


def _get_receipt_of_request(request_id):
    return frappe.db.get_value("Receiving", {"mobile_request_id": request_id}, "name")


def _get_receipt_result(name):
    return {"name": name, "putaway_tasks": frappe.db.count("Putaway Task", {"receiving_ref": name})}


def _check_asn_is_open(name, client):
    asn = frappe.db.get_value("ASN", name, ["client", "status", "docstatus"], as_dict=True, for_update=True)
    if not asn or asn.docstatus != 1 or asn.status not in ("Confirmed", "Receiving"):
        frappe.throw(_("ASN {0} is already received or not open").format(name))
    if asn.client != client:
        frappe.throw(_("ASN {0} belongs to another client").format(name))


def _get_receipt_line(row, has_expected_qty):
    expected, received = flt(row.get("expected_qty")), flt(row.get("received_qty"))
    condition = "Good"
    if row.get("damaged"):
        condition = "Damaged"
    elif has_expected_qty and received != expected:
        condition = "Short" if received < expected else "Over"
    return {
        "item_code": row.get("item_code"),
        "expected_qty": expected,
        "received_qty": received,
        "lot_no": row.get("lot_no"),
        "condition": condition,
        "notes": row.get("notes"),
    }


# Tasks


@frappe.whitelist(methods=["GET"])
def get_task(kind: str, name: str):
    _check_app_user()
    doc = frappe.get_doc(_get_task_doctype(kind), name)
    doc.check_permission("read")
    task = {
        "name": doc.name,
        "client": doc.client,
        "status": doc.status,
        "assigned_to": doc.assigned_to,
        "assigned_name": _get_full_name(doc.assigned_to),
        "can_work": not doc.assigned_to or doc.assigned_to == frappe.session.user or _is_manager(),
    }
    if kind == "putaway":
        places = _get_places({doc.source_location, doc.target_location})
        return {
            **task,
            "item": _get_items([doc.item_code])[doc.item_code],
            "qty": doc.qty,
            "lot_no": doc.lot_no,
            "receiving_ref": doc.receiving_ref,
            "source": places[doc.source_location],
            "target": places[doc.target_location],
        }

    items = _get_items({row.item_code for row in doc.items})
    order = frappe.db.get_value(
        "Client Order", doc.client_order, ["priority", "ship_by_date", "client_ref"], as_dict=True
    )
    task.update(order or {}, client_order=doc.client_order, services=_get_service_choices(doc.client, doc.services))
    if kind == "pick":
        places = _get_places({row.from_location for row in doc.items if row.from_location})
        task["items"] = [
            {
                **items[row.item_code],
                "row": row.name,
                "qty": row.qty,
                "lot_no": row.lot_no,
                "place": places.get(row.from_location),
            }
            for row in doc.items
        ]
    else:
        task["items"] = [{**items[row.item_code], "row": row.name, "qty": row.qty} for row in doc.items]
        task.update(
            total_weight_kg=doc.total_weight_kg, carton_count=doc.carton_count, delivery_note=doc.delivery_note
        )
    return task


@frappe.whitelist(methods=["GET"])
def get_staff():
    """People a supervisor can assign work to."""
    _check_app_user()
    if not _is_manager():
        return []
    users = frappe.get_all(
        "Has Role",
        {"role": ("in", (OPERATOR, SUPERVISOR)), "parenttype": "User"},
        pluck="parent",
        distinct=True,
    )
    return frappe.get_all(
        "User",
        {"name": ("in", users or [""]), "enabled": 1},
        ["name", "full_name"],
        order_by="full_name",
    )


@frappe.whitelist(methods=["POST"])
def assign_task(kind: str, name: str, user: str | None = None):
    """Supervisors assign to anyone. Operators take a free task or give back their own."""
    doc = _lock_task(_get_task_doctype(kind), name)
    if doc.status in ("Complete", "Cancelled"):
        frappe.throw(_("This task is already {0}").format(_(doc.status).lower()))
    me = frappe.session.user
    if not _is_manager() and (doc.assigned_to not in (None, "", me) or user not in (None, "", me)):
        frappe.throw(_("Only a supervisor can assign work to someone else"), frappe.PermissionError)
    if user and user != me:
        if not frappe.db.get_value("User", user, "enabled") or not APP_ROLES & set(frappe.get_roles(user)):
            frappe.throw(_("{0} has no warehouse role").format(user))
    doc.db_set("assigned_to", user or None)
    return get_task(kind, name)


@frappe.whitelist(methods=["POST"])
def complete_putaway(name: str, target_location: str):
    doc = _lock_task("Putaway Task", name)
    if doc.status != "Complete":
        _take_task(doc)
        if target_location != doc.target_location:
            _check_location(target_location, doc.client)
            doc.target_location = target_location
            doc.save()
        doc.complete()
    return {"name": doc.name, "stock_entry": doc.stock_entry}


@frappe.whitelist(methods=["POST"])
def start_task(kind: str, name: str):
    """Start picking or packing."""
    if kind not in ("pick", "pack"):
        frappe.throw(_("Unknown kind of work: {0}").format(kind))
    doc = _lock_task(TASK_DOCTYPES[kind], name)
    if doc.status == "Pending":
        _take_task(doc)
        doc.start()
    return get_task(kind, name)


@frappe.whitelist(methods=["POST"])
def complete_pick(name: str, lines: list, services: list | None = None):
    """lines: [{row, picked_qty}] for every line of the task."""
    doc = _lock_task("Pick Task", name)
    if doc.status != "Complete":
        _take_task(doc)
        picked = {row.get("row"): flt(row.get("picked_qty")) for row in lines}
        for row in doc.items:
            if row.name not in picked:
                frappe.throw(_("Enter the picked quantity of {0}").format(row.item_code))
            if not 0 <= picked[row.name] <= row.qty:
                frappe.throw(_("Picked quantity of {0} must be between 0 and {1}").format(row.item_code, row.qty))
            row.picked_qty = picked[row.name]
            row.status = "Picked" if row.picked_qty == row.qty else "Short"
        _set_ticked_services(doc, services)
        doc.save()
        doc.complete()
    return {"name": doc.name, "pack_task": frappe.db.get_value("Pack Task", {"pick_task": doc.name}, "name")}


@frappe.whitelist(methods=["POST"])
def complete_pack(
    name: str, carton_count: int = 0, total_weight_kg: float = 0, services: list | None = None
):
    doc = _lock_task("Pack Task", name)
    if doc.status != "Complete":
        if cint(carton_count) < 0 or flt(total_weight_kg) < 0:
            frappe.throw(_("Cartons and weight cannot be negative"))
        _take_task(doc)
        doc.packed_by = frappe.session.user
        doc.carton_count = cint(carton_count)
        doc.total_weight_kg = flt(total_weight_kg)
        _set_ticked_services(doc, services)
        doc.save()
        doc.complete()
    return {"name": doc.name}


@frappe.whitelist(methods=["POST"])
def create_delivery_note(name: str):
    """Any warehouse user can ship a packed order, whoever packed it."""
    doc = _lock_task("Pack Task", name)
    return {"name": doc.name, "delivery_note": doc.delivery_note or doc.create_delivery_note()}
