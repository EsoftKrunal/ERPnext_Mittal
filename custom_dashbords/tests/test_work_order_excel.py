# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

import io
import json
import math
import subprocess
from pathlib import Path
from unittest.mock import patch

import frappe
import openpyxl
from frappe.tests.classes.integration_test_case import IntegrationTestCase
from frappe.utils.print_format import download_pdf

from custom_dashbords.api.work_order_excel import (
	ITEM_HEADERS,
	build_work_order_workbook,
	download_work_order_excel,
)


class TestWorkOrderExcelExport(IntegrationTestCase):
	"""Verify WORK ORDER-V1 Excel export, layout, permissions, UI gating, and PDF regression."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.cleanup_records = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for dt, dn in reversed(self.cleanup_records):
			try:
				if frappe.db.exists(dt, dn):
					frappe.delete_doc(dt, dn, ignore_permissions=True, force=True)
			except Exception:
				pass
		frappe.db.commit()
		frappe.cache.delete_value("user_permissions")
		super().tearDown()

	def _track(self, dt, dn):
		self.cleanup_records.append((dt, dn))

	def test_multi_item_actual_sales_order_unique_star_with_logo(self):
		"""Actual multi-item Sales Order E202627-0397 (UNIQUE STAR) generates both sheets and logo."""
		doc = frappe.get_doc("Sales Order", "E202627-0397")
		saved_response = frappe._dict(getattr(frappe.local, "response", {}) or {})
		try:
			frappe.local.response = frappe._dict()
			download_work_order_excel(doc.name, print_format="WORK ORDER-V1")

			self.assertEqual(frappe.response.get("type"), "binary")
			self.assertTrue(frappe.response.get("filename", "").endswith(".xlsx"))
			self.assertIn("E202627-0397", frappe.response.get("filename", ""))

			wb = openpyxl.load_workbook(io.BytesIO(frappe.response["filecontent"]), data_only=True)
			self.assertEqual(wb.sheetnames, ["WORK ORDER FORMAT", "DATA SHEET"])

			ws_fmt = wb["WORK ORDER FORMAT"]
			ws_data = wb["DATA SHEET"]

			# Logo embedded on WORK ORDER FORMAT for UNIQUE STAR
			self.assertEqual(len(ws_fmt._images), 1)
			self.assertEqual(ws_fmt["F1"].value, "WORK ORDER")
			self.assertEqual(ws_fmt["F2"].value, "(Operational Format)")
			self.assertEqual(ws_fmt["A3"].value, doc.company.upper())
			self.assertFalse(ws_fmt.views.sheetView[0].showGridLines)
			self.assertEqual(ws_fmt.page_setup.fitToWidth, 1)

			# Locate item table header in WORK ORDER FORMAT
			hdr_row = None
			for r in range(1, ws_fmt.max_row + 1):
				if ws_fmt.cell(row=r, column=1).value == "SR#" and ws_fmt.cell(row=r, column=4).value == "CODE":
					hdr_row = r
					break
			self.assertIsNotNone(hdr_row)
			self.assertEqual([ws_fmt.cell(row=hdr_row, column=c).value for c in range(1, 11)], ITEM_HEADERS)
			self.assertEqual(ws_fmt.cell(row=hdr_row, column=1).fill.start_color.rgb, "005B9BD5")

			# Verify item counts, gray column, and totals match Jinja math
			expected_total_qty = sum(float(item.qty) for item in doc.items)
			expected_total_ctn = sum(
				math.ceil(float(item.qty) / float(item.custom_std_pkg)) if item.custom_std_pkg else 0
				for item in doc.items
			)
			total_row_idx = hdr_row + len(doc.items) + 1
			self.assertEqual(ws_fmt.cell(row=total_row_idx, column=1).value, "TOTAL")
			self.assertAlmostEqual(float(ws_fmt.cell(row=total_row_idx, column=6).value), expected_total_qty)
			self.assertAlmostEqual(float(ws_fmt.cell(row=total_row_idx, column=7).value), expected_total_qty)
			self.assertEqual(ws_fmt.cell(row=total_row_idx, column=7).fill.start_color.rgb, "00E7E6E6")
			self.assertEqual(int(ws_fmt.cell(row=total_row_idx, column=9).value), expected_total_ctn)

			# Instructions footer exists below total row
			self.assertEqual(ws_fmt.cell(row=total_row_idx + 1, column=1).value, "INSTRUCTIONS TO BE FOLLOWED")

			# Verify DATA SHEET structure, freeze panes, auto-filter, numeric vs text cells
			self.assertEqual(ws_data.freeze_panes, "A9")
			self.assertEqual(ws_data.auto_filter.ref, f"A8:J{8 + len(doc.items)}")
			self.assertTrue(ws_data.views.sheetView[0].showGridLines)
			self.assertEqual([ws_data.cell(row=8, column=c).value for c in range(1, 11)], ITEM_HEADERS)
			self.assertEqual(ws_data.cell(row=9, column=4).value, doc.items[0].item_code)
			self.assertEqual(ws_data.cell(row=9, column=4).number_format, "@")
			self.assertIsInstance(ws_data.cell(row=9, column=6).value, (int, float))
		finally:
			frappe.local.response = saved_response

	def test_single_item_leading_zeros_special_chars_and_missing_logo(self):
		"""Verify leading zeros, special characters, long descriptions, zero std_pkg, and missing logo."""
		mock_doc = frappe._dict(
			{
				"doctype": "Sales Order",
				"name": "SO-TEST-001",
				"company": "MITTAL FILES & TOOLS PVT LTD-DAMAN",
				"customer": "CUST-001",
				"customer_name": "Test & Co <Export>",
				"custom_sales_order_no": "WO/2026-009",
				"custom_tang_colour": "",
				"custom_marking_type": None,
				"custom_type_of_boxes": "CORRUGATED",
				"custom_labelartwork": "",
				"custom_packing_type": "",
				"custom_standard": "",
				"custom_shipping_marks": "",
				"custom_country_of_export": "UAE",
				"custom_port_of_discharge": "",
				"transaction_date": "2026-12-01",
				"delivery_date": None,
				"items": [
					frappe._dict(
						{
							"custom_inbrand": "007-BRAND",
							"custom_buyer_item_code_": "000456",
							"item_code": "00123",
							"item_name": '12" Half Round Bastard & Special <File> — ' + ("LongDesc " * 12),
							"qty": 500,
							"custom_std_pkg": 0,
							"custom_remarks": "Fragile & urgent",
						}
					)
				],
			}
		)

		with patch("custom_dashbords.api.work_order_excel._resolve_logo_bytes", return_value=None):
			wb = build_work_order_workbook(mock_doc)

		ws_fmt = wb["WORK ORDER FORMAT"]
		ws_data = wb["DATA SHEET"]

		# Fallback company text when logo unavailable
		self.assertEqual(len(ws_fmt._images), 0)
		self.assertEqual(ws_fmt["A1"].value, "MITTAL FILES & TOOLS PVT LTD-DAMAN")

		# Leading zeros preserved as strings with @ text format
		self.assertEqual(ws_data.cell(row=9, column=2).value, "007-BRAND")
		self.assertEqual(ws_data.cell(row=9, column=3).value, "000456")
		self.assertEqual(ws_data.cell(row=9, column=4).value, "00123")
		self.assertEqual(ws_data.cell(row=9, column=3).number_format, "@")
		self.assertEqual(ws_data.cell(row=9, column=4).number_format, "@")
		self.assertEqual(ws_data.cell(row=9, column=9).value, 0)  # std_pkg == 0 -> 0 boxes

		# Special characters preserved in long description
		self.assertIn("& Special <File>", ws_data.cell(row=9, column=5).value)
		self.assertEqual(ws_data.auto_filter.ref, "A8:J9")

	def test_permission_enforcement_and_validation(self):
		"""Unauthorized users and missing documents must be rejected."""
		with self.assertRaises(frappe.DoesNotExistError):
			download_work_order_excel("NON-EXISTENT-SO-999999")

		# Create a restricted user with User Permission ONLY for Demo company
		test_email = "test_wo_excel_perm@example.com"
		if frappe.db.exists("User", test_email):
			frappe.delete_doc("User", test_email, ignore_permissions=True, force=True)

		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": test_email,
				"first_name": "Test Excel Perm",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		user.add_roles("Sales User")
		self._track("User", user.name)

		perm = frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": test_email,
				"allow": "Company",
				"for_value": "Demo",
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
		self._track("User Permission", perm.name)
		frappe.db.commit()
		frappe.cache.hdel("user_permissions", test_email)

		frappe.set_user(test_email)
		with self.assertRaises(frappe.PermissionError):
			download_work_order_excel("E202627-0397")

	def test_existing_work_order_v1_pdf_regression(self):
		"""Existing WORK ORDER-V1 print HTML and PDF rendering must remain unaffected."""
		import shutil

		html = frappe.get_print("Sales Order", "E202627-0397", print_format="WORK ORDER-V1", as_pdf=False)
		self.assertIn("WORK ORDER", html)
		self.assertIn("202627/KS-50/108", html)
		self.assertIn("6240", html)
		self.assertIn("20", html)

		if shutil.which("wkhtmltopdf"):
			saved_response = frappe._dict(getattr(frappe.local, "response", {}) or {})
			try:
				frappe.local.response = frappe._dict()
				download_pdf("Sales Order", "E202627-0397", format="WORK ORDER-V1")
				pdf_bytes = frappe.response.get("filecontent")
				self.assertTrue(pdf_bytes)
				self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
			finally:
				frappe.local.response = saved_response
		else:
			import weasyprint

			pdf_bytes = weasyprint.HTML(string=html).write_pdf()
			self.assertTrue(pdf_bytes.startswith(b"%PDF-"))

	def test_print_js_button_visibility_logic(self):
		"""Excel button should appear ONLY for Sales Order with WORK ORDER-V1 selected."""
		js_path = Path(__file__).resolve().parents[1] / "public" / "js" / "print.js"
		script = f"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

let openedUrl = null;
const makeBtn = () => ({{
	visible: true,
	classes: [],
	addClass(c) {{ this.classes.push(c); return this; }},
	hide() {{ this.visible = false; return this; }},
	toggle(v) {{ this.visible = Boolean(v); return this; }},
}});

const sandbox = {{
	__: (s) => s,
	window: {{ open: (u) => {{ openedUrl = u; return {{}}; }} }},
	frappe: {{
		msgprint: () => {{}},
		urllib: {{ get_full_url: (u) => "http://localhost:8001" + u }},
		ui: {{
			form: {{
				PrintView: function PrintView() {{}},
			}},
		}},
	}},
}};

sandbox.frappe.ui.form.PrintView.prototype = {{
	setup_toolbar() {{}},
	show() {{ return Promise.resolve(); }},
	refresh_print_format() {{}},
	preview() {{}},
	is_raw_printing() {{ return false; }},
	selected_format() {{ return this._fmt; }},
	page: {{
		add_button(label, cb) {{
			const b = makeBtn();
			b.label = label;
			b.cb = cb;
			sandbox._lastBtn = b;
			return b;
		}},
	}},
}};

vm.runInNewContext(fs.readFileSync({json.dumps(str(js_path))}, "utf8"), sandbox);
const pv = new sandbox.frappe.ui.form.PrintView();
pv.setup_toolbar();
assert.strictEqual(sandbox._lastBtn.visible, false, "Hidden initially");

pv.frm = {{ doctype: "Sales Order", doc: {{ name: "E202627-0397" }} }};
pv._fmt = "WORK ORDER-V1";
pv.refresh_print_format();
assert.strictEqual(sandbox._lastBtn.visible, true, "Visible for Sales Order + WORK ORDER-V1");

sandbox._lastBtn.cb();
assert.ok(openedUrl.includes("download_work_order_excel"), "Triggers Excel endpoint");
assert.ok(openedUrl.includes("docname=E202627-0397"), "Passes Sales Order name");

pv._fmt = "SALES ORDER-V1";
pv.refresh_print_format();
assert.strictEqual(sandbox._lastBtn.visible, false, "Hidden for other Sales Order print format");

pv.frm = {{ doctype: "Delivery Note", doc: {{ name: "DN-001" }} }};
pv._fmt = "WORK ORDER-V1";
pv.refresh_print_format();
assert.strictEqual(sandbox._lastBtn.visible, false, "Hidden for non-Sales Order doctype");
console.log("PRINT_JS_OK");
"""
		proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
		self.assertIn("PRINT_JS_OK", proc.stdout)
