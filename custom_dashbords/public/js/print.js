(() => {
	const TARGET_DOCTYPE = "Sales Order";
	const TARGET_PRINT_FORMAT = "WORK ORDER-V1";

	if (!frappe.ui?.form?.PrintView) {
		return;
	}

	const PrintViewProto = frappe.ui.form.PrintView.prototype;
	if (PrintViewProto.__custom_dashbords_excel_patched) {
		return;
	}
	PrintViewProto.__custom_dashbords_excel_patched = true;

	const orig_setup_toolbar = PrintViewProto.setup_toolbar;
	const orig_show = PrintViewProto.show;
	const orig_refresh_print_format = PrintViewProto.refresh_print_format;
	const orig_preview = PrintViewProto.preview;

	PrintViewProto.setup_toolbar = function () {
		const res = orig_setup_toolbar.apply(this, arguments);
		this._work_order_excel_btn = this.page.add_button(
			__("Excel"),
			() => this.download_work_order_excel(),
			{ icon: "small-file" }
		);
		this._work_order_excel_btn.addClass("btn-download-work-order-excel");
		this._work_order_excel_btn.hide();
		return res;
	};

	PrintViewProto.toggle_work_order_excel_button = function () {
		if (!this._work_order_excel_btn) {
			return;
		}
		const is_sales_order = this.frm && this.frm.doctype === TARGET_DOCTYPE;
		const selected = typeof this.selected_format === "function" ? this.selected_format() : "";
		const is_raw = typeof this.is_raw_printing === "function" ? this.is_raw_printing() : false;
		const should_show = Boolean(is_sales_order && selected === TARGET_PRINT_FORMAT && !is_raw);
		this._work_order_excel_btn.toggle(should_show);
	};

	PrintViewProto.download_work_order_excel = function () {
		if (!this.frm || this.frm.doctype !== TARGET_DOCTYPE) {
			return;
		}
		const selected = typeof this.selected_format === "function" ? this.selected_format() : "";
		if (selected !== TARGET_PRINT_FORMAT) {
			return;
		}
		const url = frappe.urllib.get_full_url(
			"/api/method/custom_dashbords.api.work_order_excel.download_work_order_excel" +
				"?docname=" +
				encodeURIComponent(this.frm.doc.name) +
				"&print_format=" +
				encodeURIComponent(TARGET_PRINT_FORMAT)
		);
		const win = window.open(url);
		if (!win) {
			frappe.msgprint(__("Please enable pop-ups"));
		}
	};

	PrintViewProto.show = function () {
		const res = orig_show.apply(this, arguments);
		if (res && typeof res.then === "function") {
			res.then(() => this.toggle_work_order_excel_button());
		} else {
			this.toggle_work_order_excel_button();
		}
		return res;
	};

	PrintViewProto.refresh_print_format = function () {
		const res = orig_refresh_print_format.apply(this, arguments);
		this.toggle_work_order_excel_button();
		return res;
	};

	PrintViewProto.preview = function () {
		this.toggle_work_order_excel_button();
		return orig_preview.apply(this, arguments);
	};
})();
