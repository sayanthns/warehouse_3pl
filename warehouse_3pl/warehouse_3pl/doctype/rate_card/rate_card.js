frappe.ui.form.on('Rate Card', {
	setup(frm) {
		frm.set_query('client', function() {
			return { filters: { 'is_3pl_client': 1 } };
		});
	},
	refresh(frm) {
		const ended = frm.doc.status === 'Active' && frm.doc.effective_to && frm.doc.effective_to < frappe.datetime.get_today();
		frm.set_intro(ended ? __('This Rate Card has ended. Work after {0} is not charged with it.',
			[frappe.datetime.str_to_user(frm.doc.effective_to)]) : '', 'orange');
	}
});
