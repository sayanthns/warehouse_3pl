frappe.ui.form.on('Warehouse Job Record', {
    setup(frm) {
        frm.set_query('client', function() {
            return { filters: { 'is_3pl_client': 1 } };
        });
    },
    refresh(frm) {
        // === OVERVIEW DASHBOARD ===
        if (!frm.is_new()) {
            frappe.call({
                method: 'warehouse_3pl.warehouse_3pl.doctype.warehouse_job_record.warehouse_job_record.get_job_dashboard_data',
                args: { job_name: frm.doc.name },
                callback: function(r) {
                    if (r.message) {
                        render_overview(frm, r.message);
                        update_stock_movements(frm, r.message);
                    }
                }
            });
        }

        // === ACTION BUTTONS ===
        if (!frm.is_new() && !['Completed','Closed','Cancelled'].includes(frm.doc.job_status)) {
            frm.add_custom_button(__('ASN'), function() {
                frappe.new_doc('ASN', {
                    client: frm.doc.client,
                    warehouse_job: frm.doc.name,
                });
            }, __('Create'));

            frm.add_custom_button(__('Client Order'), function() {
                frappe.new_doc('Client Order', {
                    client: frm.doc.client,
                    warehouse_job: frm.doc.name,
                });
            }, __('Create'));

            frm.add_custom_button(__('Billing Transaction'), function() {
                frappe.new_doc('Billing Transaction', {
                    client: frm.doc.client,
                    warehouse_job: frm.doc.name,
                });
            }, __('Create'));

            frm.add_custom_button(__('Delivery Note'), function() {
                frappe.call({
                    method: 'warehouse_3pl.warehouse_3pl.doctype.warehouse_job_record.warehouse_job_record.make_delivery_note',
                    args: { job_name: frm.doc.name },
                    callback: function(r) {
                        if (r.message) {
                            var doc = frappe.model.sync(r.message);
                            frappe.set_route('Form', 'Delivery Note', doc[0].name);
                        }
                    }
                });
            }, __('Create'));

            frm.add_custom_button(__('Sales Invoice'), function() {
                frappe.call({
                    method: 'warehouse_3pl.warehouse_3pl.doctype.warehouse_job_record.warehouse_job_record.make_sales_invoice',
                    args: { job_name: frm.doc.name },
                    callback: function(r) {
                        if (r.message) {
                            var doc = frappe.model.sync(r.message);
                            frappe.set_route('Form', 'Sales Invoice', doc[0].name);
                        }
                    }
                });
            }, __('Create'));

            frm.add_custom_button(__('Purchase Invoice'), function() {
                frappe.new_doc('Purchase Invoice', {
                    company: frm.doc.company,
                    custom_warehouse_job: frm.doc.name,
                });
            }, __('Create'));

            frm.add_custom_button(__('Journal Entry'), function() {
                frappe.new_doc('Journal Entry', {
                    company: frm.doc.company,
                    custom_warehouse_job: frm.doc.name,
                    voucher_type: 'Journal Entry',
                });
            }, __('Create'));
        }

        // === VIEW BUTTONS ===
        if (!frm.is_new()) {
            frm.add_custom_button(__('ASNs'), function() {
                frappe.set_route('List', 'ASN', {warehouse_job: frm.doc.name});
            }, __('View'));

            frm.add_custom_button(__('Receivings'), function() {
                frappe.set_route('List', 'Receiving', {warehouse_job: frm.doc.name});
            }, __('View'));

            frm.add_custom_button(__('Client Orders'), function() {
                frappe.set_route('List', 'Client Order', {warehouse_job: frm.doc.name});
            }, __('View'));

            frm.add_custom_button(__('Billing'), function() {
                frappe.set_route('List', 'Billing Transaction', {warehouse_job: frm.doc.name});
            }, __('View'));

            frm.add_custom_button(__('Delivery Notes'), function() {
                frappe.set_route('List', 'Delivery Note', {custom_warehouse_job: frm.doc.name});
            }, __('View'));

            frm.add_custom_button(__('Invoices'), function() {
                frappe.set_route('List', 'Sales Invoice', {custom_warehouse_job: frm.doc.name});
            }, __('View'));

            frm.add_custom_button(__('Expenses'), function() {
                frappe.set_route('List', 'Journal Entry', {custom_warehouse_job: frm.doc.name});
            }, __('View'));
        }

        // === FETCH VOUCHERS BUTTON HANDLER ===
        if (!frm.is_new()) {
            frm.fields_dict.fetch_vouchers && frm.fields_dict.fetch_vouchers.$input &&
            frm.fields_dict.fetch_vouchers.$input.off('click').on('click', function() {
                frm.call('fetch_linked_vouchers').then(() => {
                    frm.reload_doc();
                    frappe.show_alert({message: __('Vouchers fetched'), indicator: 'green'});
                });
            });
        }
    },

    client(frm) {
        if (frm.doc.client) {
            frappe.db.get_value('Customer', frm.doc.client,
                ['carrier_preferences', 'default_temp_zone', 'client_code'], function(r) {
                if (r && r.client_code) {
                    frm.set_value('branch', '');
                }
            });
        }
    }
});

// Fetches again when goods moved since the last fetch. Once per set of totals, so a failed fetch cannot loop.
function update_stock_movements(frm, data) {
    const totals = [frm.doc.name, data.total_in_qty, data.total_out_qty].join('|');
    if (!data.stock_movements_outdated || frm.__stock_fetched_for === totals) return;
    if (frm.is_dirty() || !frm.has_perm('write')) return;
    frm.__stock_fetched_for = totals;
    frm.call('fetch_stock_movements').then(() => frm.reload_doc());
}

const JOB_STATUS_COLORS = {
    'Created': 'gray',
    'Confirmed': 'blue',
    'In Progress': 'orange',
    'Invoiced': 'purple',
    'Completed': 'green',
    'Closed': 'gray',
    'Cancelled': 'red',
};

const ORDER_STATUS_COLORS = {
    'Draft': 'gray',
    'Confirmed': 'blue',
    'Allocated': 'cyan',
    'Picking': 'yellow',
    'Picked': 'orange',
    'Packing': 'yellow',
    'Packed': 'purple',
    'Shipped': 'green',
    'Closed': 'gray',
};

// Styles are in warehouse_job_record.css. They use the desk theme's own colours.
function render_overview(frm, data) {
    const esc = frappe.utils.escape_html;
    const qty = (value) => format_number(flt(value), null, Number.isInteger(flt(value)) ? 0 : 2);
    const money = (value) => `<bdi>${format_currency(value, data.currency)}</bdi>`;
    const pill = (status, colors) =>
        `<span class="indicator-pill no-indicator-dot ${colors[status] || 'gray'}">${esc(__(status))}</span>`;
    const margin = data.total_revenue > 0 ? (data.gross_profit / data.total_revenue) * 100 : null;

    const figures = [
        [__('Revenue'), money(data.total_revenue), __('Charges and invoices, without VAT')],
        [__('Cost'), money(data.total_cost), __('Purchase invoices and expenses')],
        [
            __('Gross profit'),
            money(data.gross_profit),
            margin === null ? __('No revenue yet') : __('{0}% margin', [format_number(margin, null, 1)]),
            data.gross_profit < 0 ? 'is-loss' : 'is-profit',
        ],
        [
            __('Still to invoice'),
            money(data.to_invoice),
            data.to_invoice ? __('Use Create, Sales Invoice') : __('Nothing waiting'),
        ],
    ].map(([label, value, note, state]) => `
        <div class="wjr-figure ${state || ''}">
            <div class="wjr-label">${label}</div>
            <div class="wjr-value">${value}</div>
            <div class="wjr-note">${note}</div>
        </div>`).join('');

    const received = flt(data.progress.received);
    const steps = [
        [__('Received'), data.progress.received],
        [__('Put away'), data.progress.put_away],
        [__('Picked'), data.progress.picked],
        [__('Packed'), data.progress.packed],
        [__('Shipped'), data.progress.shipped],
    ].map(([label, value]) => {
        const share = received ? Math.min(flt(value) / received, 1) : 0;
        return `
        <li class="wjr-step ${flt(value) ? '' : 'is-empty'}">
            <div class="wjr-label">${label}</div>
            <div class="wjr-step-value">${qty(value)}</div>
            <div class="wjr-track"><span style="transform: scaleX(${share})"></span></div>
        </li>`;
    }).join('');

    const orders = data.orders.length
        ? data.orders.map((order) => `
            <a class="wjr-row" href="/app/client-order/${encodeURIComponent(order.name)}">
                <span class="wjr-row-main">${esc(order.name)}</span>
                <span class="wjr-row-date">${order.order_date ? frappe.datetime.str_to_user(order.order_date) : ''}</span>
                ${pill(order.status, ORDER_STATUS_COLORS)}
            </a>`).join('')
        : `<div class="wjr-none">${__('No client orders yet')}</div>`;

    const own = { warehouse_job: frm.doc.name };
    const linked = { custom_warehouse_job: frm.doc.name };
    const documents = [
        [__('ASN'), data.counts.asn, 'ASN', own],
        [__('Receiving'), data.counts.receiving, 'Receiving', own],
        [__('Client orders'), data.counts.client_order, 'Client Order', own],
        [__('Delivery notes'), data.counts.delivery_note, 'Delivery Note', linked],
        [__('Billing charges'), data.counts.billing, 'Billing Transaction', own],
        [__('Sales invoices'), data.counts.sales_invoice, 'Sales Invoice', linked],
        [__('Purchase invoices'), data.counts.purchase_invoice, 'Purchase Invoice', linked],
        [__('Expenses'), data.counts.journal_entry, 'Journal Entry', linked],
    ].map(([label, count, doctype, filters]) => `
        <a class="wjr-doc ${count ? '' : 'is-empty'}" href="/app/${frappe.router.slug(doctype)}?${new URLSearchParams(filters)}">
            <span>${label}</span><strong>${count}</strong>
        </a>`).join('');

    frm.fields_dict.overview_html.$wrapper.html(`
        <div class="wjr">
            <header class="wjr-head">
                <div>
                    <h3>${esc(data.client_name || data.client)}</h3>
                    <div class="wjr-note">${__('Opened {0}', [frappe.datetime.str_to_user(data.date)])}</div>
                </div>
                ${pill(data.job_status, JOB_STATUS_COLORS)}
            </header>

            <section class="wjr-figures">${figures}</section>

            <section class="wjr-panel">
                <div class="wjr-panel-head">
                    <h4>${__('Goods')}</h4>
                    <div class="wjr-balance">${__('In warehouse')} <strong>${qty(received - flt(data.progress.shipped))}</strong></div>
                </div>
                <ol class="wjr-steps">${steps}</ol>
            </section>

            <div class="wjr-columns">
                <section class="wjr-panel">
                    <h4>${__('Latest orders')}</h4>
                    ${orders}
                </section>
                <section class="wjr-panel">
                    <h4>${__('Documents')}</h4>
                    <div class="wjr-docs">${documents}</div>
                </section>
            </div>
        </div>`);
}
