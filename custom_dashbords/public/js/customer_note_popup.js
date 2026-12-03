frappe.provide("custom_dashbords.customer_notes");

(function () {
	if (custom_dashbords.customer_notes._initialized) {
		return;
	}
	custom_dashbords.customer_notes._initialized = true;
	custom_dashbords.customer_notes._registered = {};

	function get_state(frm) {
		const docname = frm?.doc?.name || "";
		if (!frm._customer_note_state || frm._customer_note_state.docname !== docname) {
			frm._customer_note_state = {
				docname,
				last_customer: frm?.doc?.customer || "",
				request_seq: (frm?._customer_note_state?.request_seq || 0) + 1,
			};
		}
		return frm._customer_note_state;
	}

	function hide_existing_note_popup() {
		if (
			frappe.msg_dialog &&
			frappe.msg_dialog._is_customer_note_popup &&
			frappe.msg_dialog.$wrapper?.is(":visible")
		) {
			frappe.hide_msgprint(true);
		}
	}

	function show_note_popup({ dialog_title, customer, customer_name, note }) {
		const display_customer =
			customer_name && customer_name !== customer
				? `${customer_name} (${customer})`
				: customer;
		const safe_customer = frappe.utils.escape_html(display_customer);
		const safe_note = frappe.utils.escape_html(note);

		const message_html = `
			<div class="customer-note-popup">
				<div class="text-muted small mb-2">
					<strong>${__("Customer")}:</strong> ${safe_customer}
				</div>
				<div style="white-space: pre-wrap; word-break: break-word;">${safe_note}</div>
			</div>
		`;

		const replace_open_note = Boolean(
			frappe.msg_dialog &&
				frappe.msg_dialog._is_customer_note_popup &&
				frappe.msg_dialog.$wrapper?.is(":visible")
		);

		const dialog = frappe.msgprint({
			title: dialog_title,
			message: message_html,
			indicator: "blue",
			clear: replace_open_note,
			primary_action: {
				label: __("Close"),
				action: () => frappe.hide_msgprint(),
			},
		});

		if (dialog) {
			dialog._is_customer_note_popup = true;
			if (!dialog._customer_note_onhide_patched && dialog.$wrapper) {
				dialog._customer_note_onhide_patched = true;
				dialog.$wrapper.on("hide.bs.modal", () => {
					dialog._is_customer_note_popup = false;
				});
			}
		}
	}

	function is_form_still_active(frm, expected_docname, expected_customer, expected_seq) {
		const state = frm._customer_note_state;
		if (!state || state.request_seq !== expected_seq) {
			return false;
		}
		if ((frm.doc?.name || "") !== expected_docname) {
			return false;
		}
		if ((frm.doc?.customer || "") !== expected_customer) {
			return false;
		}
		if (frm.$wrapper?.closest("body").length && !frm.$wrapper.is(":visible")) {
			return false;
		}
		return true;
	}

	custom_dashbords.customer_notes.register_customer_note_handler = function (config) {
		const { doctype, note_fieldname, dialog_title } = config;
		const key = `${doctype}:${note_fieldname}`;
		if (custom_dashbords.customer_notes._registered[key]) {
			return;
		}
		custom_dashbords.customer_notes._registered[key] = true;

		frappe.ui.form.on(doctype, {
			onload(frm) {
				get_state(frm);
			},

			refresh(frm) {
				const state = get_state(frm);
				if (!frm.is_dirty() && !frm.is_new()) {
					const current_customer = frm.doc?.customer || "";
					if (state.last_customer !== current_customer) {
						state.last_customer = current_customer;
						state.request_seq += 1;
					}
				}
			},

			customer(frm) {
				const state = get_state(frm);
				const customer = frm.doc?.customer || "";

				if (customer === state.last_customer) {
					return;
				}

				state.last_customer = customer;
				state.request_seq += 1;
				const seq = state.request_seq;
				const docname = state.docname;

				hide_existing_note_popup();

				if (!customer) {
					return;
				}

				if (!frappe.model.can_read("Customer")) {
					return;
				}

				frappe.call({
					method: "frappe.client.get_value",
					type: "GET",
					quiet: true,
					args: {
						doctype: "Customer",
						filters: { name: customer },
						fieldname: [note_fieldname, "customer_name"],
					},
					callback(r) {
						if (!is_form_still_active(frm, docname, customer, seq)) {
							return;
						}

						const raw_note = r?.message?.[note_fieldname];
						const note = typeof raw_note === "string" ? raw_note.trim() : "";
						if (!note) {
							return;
						}

						show_note_popup({
							dialog_title,
							customer,
							customer_name: r.message?.customer_name || frm.doc?.customer_name,
							note,
						});
					},
					error() {
						// Fail closed without disrupting the transaction form.
					},
				});
			},
		});
	};
})();
