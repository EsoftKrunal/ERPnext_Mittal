# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

import io
import os
import re

import frappe
from frappe import _
from frappe.utils import cstr, flt, formatdate
from frappe.utils.file_manager import get_file_path
from openpyxl import Workbook
from openpyxl.drawing.image import Image as OpenpyxlImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage

WORK_ORDER_PRINT_FORMAT = "WORK ORDER-V1"

ITEM_HEADERS = [
	"SR#",
	"BRAND",
	"BUY CODE",
	"CODE",
	"ITEM",
	"ORD QTY (PCS)",
	"TOTAL QTY (PCS)",
	"STD PKG",
	"TOTAL CTN",
	"REMARKS",
]

WORK_ORDER_COL_WIDTHS = {
	1: 6,
	2: 18,
	3: 13,
	4: 12,
	5: 28,
	6: 14,
	7: 15,
	8: 10,
	9: 11,
	10: 18,
}


@frappe.whitelist()
def download_work_order_excel(docname: str, print_format: str | None = None):
	"""Validate permissions and return the WORK ORDER-V1 Excel workbook for a Sales Order."""
	if not docname or not isinstance(docname, str):
		frappe.throw(_("Sales Order name is required."), frappe.ValidationError)

	if not frappe.db.exists("Sales Order", docname):
		frappe.throw(_("Sales Order {0} not found.").format(docname), frappe.DoesNotExistError)

	doc = frappe.get_doc("Sales Order", docname)

	if not frappe.has_permission("Sales Order", "read", doc=doc):
		frappe.throw(_("Not permitted to access Sales Order {0}.").format(doc.name), frappe.PermissionError)

	doc.check_permission("print")

	wb = build_work_order_workbook(doc)
	buffer = io.BytesIO()
	wb.save(buffer)
	buffer.seek(0)

	frappe.local.response.filename = build_safe_filename(doc)
	frappe.local.response.filecontent = buffer.getvalue()
	frappe.local.response.type = "binary"


def build_safe_filename(doc) -> str:
	"""Build a filesystem-safe download filename using the Sales Order identifier."""
	work_order_no = cstr(doc.get("custom_sales_order_no") or "").strip()
	raw_id = f"{doc.name}_{work_order_no}" if work_order_no and work_order_no != doc.name else doc.name
	safe_id = re.sub(r'[\\/:*?"<>|\s]+', "_", raw_id).strip("_") or doc.name
	return f"Work_Order_{safe_id}.xlsx"


def extract_work_order_data(doc) -> dict:
	"""Extract header, logo, item rows, and totals matching WORK ORDER-V1 Jinja logic."""
	company_logo_url = frappe.db.get_value("Company", doc.company, "company_logo") if doc.company else None

	left_fields = [
		("Work Order No.", cstr(doc.get("custom_sales_order_no") or "")),
	]
	conditional_left = [
		("Tang Colour", doc.get("custom_tang_colour")),
		("Marking", doc.get("custom_marking_type")),
		("Type of Box", doc.get("custom_type_of_boxes")),
		("Label/Artwork", doc.get("custom_labelartwork")),
		("PACKING", doc.get("custom_packing_type")),
		("Standard", doc.get("custom_standard")),
		("S/Marks", doc.get("custom_shipping_marks")),
		("", doc.get("custom_internal_code")),
	]
	for label, val in conditional_left:
		if val:
			left_fields.append((label, cstr(val)))

	country = cstr(doc.get("custom_country_of_export") or "").strip()
	port = cstr(doc.get("custom_port_of_discharge") or "").strip()
	if country and port:
		port_display = f"{country},{port}"
	else:
		port_display = f"{country}{port}"

	issued_date = formatdate(doc.transaction_date, "dd-mm-yyyy") if doc.get("transaction_date") else ""
	delivery_date = formatdate(doc.delivery_date, "dd-mm-yyyy") if doc.get("delivery_date") else ""

	items = []
	total_qty = 0.0
	total_boxes = 0

	for idx, row in enumerate(doc.get("items") or [], start=1):
		qty = flt(row.get("qty"))
		std_pkg = flt(row.get("custom_std_pkg") or 0)
		raw_boxes = (qty / std_pkg) if std_pkg else 0
		no_of_boxes = int(raw_boxes) + (1 if raw_boxes > int(raw_boxes) else 0)

		total_qty += qty
		total_boxes += no_of_boxes

		items.append(
			{
				"sr_no": idx,
				"brand": cstr(row.get("custom_inbrand") or ""),
				"buy_code": cstr(row.get("custom_buyer_item_code_") or ""),
				"code": cstr(row.get("item_code") or ""),
				"item_name": cstr(row.get("item_name") or ""),
				"ord_qty": qty,
				"total_qty": qty,
				"std_pkg": int(std_pkg) if std_pkg == int(std_pkg) else std_pkg,
				"total_ctn": no_of_boxes,
				"remarks": cstr(row.get("custom_remarks") or ""),
			}
		)

	return {
		"docname": doc.name,
		"company": cstr(doc.get("company") or ""),
		"customer": cstr(doc.get("customer_name") or doc.get("customer") or ""),
		"company_logo_url": company_logo_url,
		"work_order_no": cstr(doc.get("custom_sales_order_no") or ""),
		"left_fields": left_fields,
		"port": port_display,
		"special_instructions": cstr(doc.get("custom_special_instructions") or ""),
		"issued_date": issued_date,
		"delivery_date": delivery_date,
		"transaction_date_raw": doc.get("transaction_date"),
		"delivery_date_raw": doc.get("delivery_date"),
		"items": items,
		"total_qty": total_qty,
		"total_boxes": total_boxes,
	}


def _resolve_logo_bytes(logo_url: str | None) -> bytes | None:
	"""Resolve a Company logo URL from Frappe files into PNG/JPEG bytes for Excel embedding."""
	if not logo_url:
		return None

	candidate_paths = []
	try:
		candidate_paths.append(get_file_path(logo_url))
	except Exception:
		pass

	basename = os.path.basename(logo_url.split("?")[0])
	if basename:
		candidate_paths.append(frappe.get_site_path("public", "files", basename))
		candidate_paths.append(frappe.get_site_path("public", "files", "files", basename))
		candidate_paths.append(frappe.get_site_path("private", "files", basename))

	for path in candidate_paths:
		if path and os.path.isfile(path):
			try:
				with open(path, "rb") as f:
					return f.read()
			except OSError:
				continue

	file_name = frappe.db.get_value("File", {"file_url": logo_url}, "name")
	if file_name:
		try:
			content = frappe.get_doc("File", file_name).get_content()
			if isinstance(content, bytes):
				return content
		except Exception:
			pass

	return None


def _build_openpyxl_logo(logo_bytes: bytes, max_height_px: int = 56, max_width_px: int = 240):
	"""Normalize image bytes to PNG via Pillow and return a scaled openpyxl Image."""
	if not logo_bytes:
		return None

	try:
		pil_img = PILImage.open(io.BytesIO(logo_bytes))
		if pil_img.mode not in ("RGB", "RGBA"):
			pil_img = pil_img.convert("RGBA")
		png_buffer = io.BytesIO()
		pil_img.save(png_buffer, format="PNG")
		png_buffer.seek(0)

		xl_img = OpenpyxlImage(png_buffer)
		orig_w, orig_h = pil_img.size
		if orig_w > 0 and orig_h > 0:
			scale = min(max_height_px / orig_h, max_width_px / orig_w, 1.0)
			xl_img.width = int(round(orig_w * scale))
			xl_img.height = int(round(orig_h * scale))
		return xl_img
	except Exception:
		return None


def build_work_order_workbook(doc) -> Workbook:
	"""Create an Excel workbook with WORK ORDER FORMAT and DATA SHEET worksheets."""
	data = extract_work_order_data(doc)
	wb = Workbook()

	ws_format = wb.active
	ws_format.title = "WORK ORDER FORMAT"
	_populate_work_order_format_sheet(ws_format, data)

	ws_data = wb.create_sheet(title="DATA SHEET")
	_populate_data_sheet(ws_data, data)

	return wb


def _estimate_row_height(texts_and_widths: list[tuple[str, int]], base_height: float = 16.0) -> float:
	"""Estimate row height in points so wrapped text stays readable without clipping."""
	max_lines = 1
	for text, col_width in texts_and_widths:
		if not text:
			continue
		width = max(col_width, 8)
		lines = 0
		for paragraph in str(text).splitlines() or [""]:
			lines += max(1, (len(paragraph) + width - 1) // width)
		max_lines = max(max_lines, lines)
	return max(base_height, max_lines * 13.0 + 4.0)


def _populate_work_order_format_sheet(ws, data: dict) -> None:
	"""Build Sheet 1 visually mirroring the WORK ORDER-V1 PDF layout."""
	thin_side = Side(style="thin", color="000000")
	med_side = Side(style="medium", color="000000")

	grid_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
	blue_fill = PatternFill(start_color="5B9BD5", end_color="5B9BD5", fill_type="solid")
	gray_fill = PatternFill(start_color="E7E6E6", end_color="E7E6E6", fill_type="solid")

	font_title = Font(name="Arial", size=15, bold=True, color="000000")
	font_subtitle = Font(name="Arial", size=9, bold=False, color="000000")
	font_company = Font(name="Arial", size=9, bold=True, color="000000")
	font_hdr_label = Font(name="Arial", size=9, bold=False, color="000000")
	font_hdr_val = Font(name="Arial", size=9, bold=True, color="000000")
	font_tbl_hdr = Font(name="Arial", size=8.5, bold=True, color="000000")
	font_tbl_cell = Font(name="Arial", size=8.5, bold=False, color="000000")
	font_tbl_bold = Font(name="Arial", size=8.5, bold=True, color="000000")
	font_inst_hdr = Font(name="Arial", size=9.5, bold=True, color="000000")

	for col_idx, width in WORK_ORDER_COL_WIDTHS.items():
		ws.column_dimensions[get_column_letter(col_idx)].width = width

	# --- TOP BANNER (Rows 1-3) ---
	ws.merge_cells("A1:E2")
	ws.merge_cells("F1:J1")
	ws.merge_cells("F2:J2")
	ws.merge_cells("A3:J3")

	ws["F1"] = "WORK ORDER"
	ws["F1"].font = font_title
	ws["F1"].alignment = Alignment(horizontal="right", vertical="bottom")

	ws["F2"] = "(Operational Format)"
	ws["F2"].font = font_subtitle
	ws["F2"].alignment = Alignment(horizontal="right", vertical="top")

	ws["A3"] = data["company"].upper()
	ws["A3"].font = font_company
	ws["A3"].alignment = Alignment(horizontal="left", vertical="center")

	ws.row_dimensions[1].height = 24
	ws.row_dimensions[2].height = 22
	ws.row_dimensions[3].height = 17

	logo_bytes = _resolve_logo_bytes(data["company_logo_url"])
	xl_logo = _build_openpyxl_logo(logo_bytes) if logo_bytes else None
	if xl_logo:
		ws.add_image(xl_logo, "A1")
	else:
		ws["A1"] = data["company"].upper()
		ws["A1"].font = Font(name="Arial", size=12, bold=True, color="000000")
		ws["A1"].alignment = Alignment(horizontal="left", vertical="center")

	for col_idx in range(1, 11):
		ws.cell(row=3, column=col_idx).border = Border(bottom=med_side)

	# --- HEADER DATA SECTION ---
	left_fields = data["left_fields"]
	right_rows = [
		("PORT :", data["port"].upper(), True),
		("Spl. Instruction:", data["special_instructions"].upper(), False),
		("Issued Date :", data["issued_date"], True),
		("Delivery Date :", data["delivery_date"], True),
	]

	header_start_row = 4
	header_row_count = max(len(left_fields), len(right_rows))

	for idx in range(header_row_count):
		r = header_start_row + idx
		ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
		ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=5)

		left_val_text = ""
		if idx < len(left_fields):
			lbl, val = left_fields[idx]
			ws.cell(row=r, column=1, value=f"{lbl} :" if lbl else ":").font = font_hdr_label
			ws.cell(row=r, column=1).alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
			left_val_text = val.upper()
			c_val = ws.cell(row=r, column=3, value=left_val_text)
			c_val.font = font_hdr_val
			c_val.number_format = "@"
			c_val.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

		right_val_text = ""
		if idx < len(right_rows):
			r_lbl, r_val, is_bold_val = right_rows[idx]
			if idx in (0, 1):
				ws.merge_cells(start_row=r, start_column=6, end_row=r, end_column=10)
				right_val_text = f"{r_lbl} {r_val}".strip() if r_val else r_lbl
				rc = ws.cell(row=r, column=6, value=right_val_text)
				rc.font = font_hdr_val if is_bold_val else font_hdr_label
				rc.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
			else:
				ws.merge_cells(start_row=r, start_column=6, end_row=r, end_column=7)
				ws.merge_cells(start_row=r, start_column=8, end_row=r, end_column=10)
				ws.cell(row=r, column=6, value=r_lbl).font = font_hdr_label
				ws.cell(row=r, column=6).alignment = Alignment(horizontal="left", vertical="top")
				right_val_text = r_val
				rc = ws.cell(row=r, column=8, value=r_val)
				rc.font = font_hdr_val
				rc.alignment = Alignment(horizontal="left", vertical="top")

		ws.row_dimensions[r].height = _estimate_row_height(
			[(left_val_text, 48), (right_val_text, 48)], base_height=15.5
		)

	# --- ITEM TABLE HEADER ---
	table_header_row = header_start_row + header_row_count + 1
	ws.row_dimensions[table_header_row - 1].height = 6

	for col_idx, header in enumerate(ITEM_HEADERS, start=1):
		cell = ws.cell(row=table_header_row, column=col_idx, value=header)
		cell.font = font_tbl_hdr
		cell.fill = blue_fill
		cell.border = grid_border
		cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
	ws.row_dimensions[table_header_row].height = 24

	# --- ITEM ROWS ---
	current_row = table_header_row + 1
	for item in data["items"]:
		values = [
			item["sr_no"],
			item["brand"],
			item["buy_code"],
			item["code"],
			item["item_name"],
			item["ord_qty"],
			item["total_qty"],
			item["std_pkg"],
			item["total_ctn"],
			item["remarks"],
		]
		for col_idx, val in enumerate(values, start=1):
			cell = ws.cell(row=current_row, column=col_idx, value=val)
			cell.font = font_tbl_cell
			cell.border = grid_border

			if col_idx == 7:
				cell.fill = gray_fill

			if col_idx in (2, 3, 4, 10):
				cell.number_format = "@"
				cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
			elif col_idx == 5:
				cell.number_format = "@"
				cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
			else:
				cell.number_format = "#,##0"
				cell.alignment = Alignment(horizontal="center", vertical="center")

		ws.row_dimensions[current_row].height = _estimate_row_height(
			[
				(item["brand"], WORK_ORDER_COL_WIDTHS[2]),
				(item["item_name"], WORK_ORDER_COL_WIDTHS[5]),
				(item["remarks"], WORK_ORDER_COL_WIDTHS[10]),
			],
			base_height=18.0,
		)
		current_row += 1

	# --- TOTAL ROW ---
	total_row = current_row
	ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=5)
	ws.cell(row=total_row, column=1, value="TOTAL").font = font_tbl_bold
	ws.cell(row=total_row, column=1).alignment = Alignment(horizontal="right", vertical="center")

	total_cells = {
		6: data["total_qty"],
		7: data["total_qty"],
		8: "",
		9: data["total_boxes"],
		10: "",
	}
	for col_idx in range(1, 11):
		c = ws.cell(row=total_row, column=col_idx)
		c.border = grid_border
		if col_idx == 7:
			c.fill = gray_fill
		if col_idx in total_cells:
			val = total_cells[col_idx]
			c.value = val
			c.font = font_tbl_bold
			c.alignment = Alignment(horizontal="center", vertical="center")
			if isinstance(val, (int, float)):
				c.number_format = "#,##0"
	ws.row_dimensions[total_row].height = 20

	# --- INSTRUCTIONS FOOTER ---
	inst_header_row = total_row + 1
	ws.merge_cells(start_row=inst_header_row, start_column=1, end_row=inst_header_row, end_column=10)
	ws.cell(row=inst_header_row, column=1, value="INSTRUCTIONS TO BE FOLLOWED").font = font_inst_hdr
	ws.cell(row=inst_header_row, column=1).alignment = Alignment(horizontal="left", vertical="center")
	for col_idx in range(1, 11):
		ws.cell(row=inst_header_row, column=col_idx).border = Border(top=thin_side, bottom=thin_side)
	ws.row_dimensions[inst_header_row].height = 18

	inst_body_start = inst_header_row + 1
	inst_body_end = inst_body_start + 2
	ws.merge_cells(start_row=inst_body_start, start_column=1, end_row=inst_body_end, end_column=10)
	for r in range(inst_body_start, inst_body_end + 1):
		ws.row_dimensions[r].height = 18

	# Apply clean medium outer frame around the entire sheet (rows 1..inst_body_end, cols 1..10)
	_apply_outer_border(ws, min_row=1, max_row=inst_body_end, min_col=1, max_col=10, side=med_side)

	# Print settings for a clean printable layout
	ws.views.sheetView[0].showGridLines = False
	ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
	ws.page_setup.paperSize = ws.PAPERSIZE_A4
	ws.sheet_properties.pageSetUpPr.fitToPage = True
	ws.page_setup.fitToWidth = 1
	ws.page_setup.fitToHeight = 0


def _apply_outer_border(ws, min_row: int, max_row: int, min_col: int, max_col: int, side: Side) -> None:
	"""Apply an outer border around a rectangular cell range while preserving inner borders."""
	for r in range(min_row, max_row + 1):
		for c in range(min_col, max_col + 1):
			if r not in (min_row, max_row) and c not in (min_col, max_col):
				continue
			cell = ws.cell(row=r, column=c)
			existing = cell.border
			cell.border = Border(
				left=side if c == min_col else existing.left,
				right=side if c == max_col else existing.right,
				top=side if r == min_row else existing.top,
				bottom=side if r == max_row else existing.bottom,
			)


def _populate_data_sheet(ws, data: dict) -> None:
	"""Build Sheet 2 with structured header metadata and a filterable, frozen item table."""
	thin_side = Side(style="thin", color="BFBFBF")
	hdr_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

	title_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
	meta_label_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
	table_hdr_fill = PatternFill(start_color="5B9BD5", end_color="5B9BD5", fill_type="solid")
	zebra_fill = PatternFill(start_color="F9FAFB", end_color="F9FAFB", fill_type="solid")

	font_title = Font(name="Arial", size=12, bold=True, color="FFFFFF")
	font_meta_lbl = Font(name="Arial", size=9, bold=True, color="000000")
	font_meta_val = Font(name="Arial", size=9, bold=False, color="000000")
	font_tbl_hdr = Font(name="Arial", size=9.5, bold=True, color="000000")
	font_cell = Font(name="Arial", size=9.5, bold=False, color="000000")

	# Title Row
	ws.merge_cells("A1:J1")
	ws["A1"] = f"SALES ORDER WORK ORDER DATA — {data['docname']}"
	ws["A1"].font = font_title
	ws["A1"].fill = title_fill
	ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
	ws.row_dimensions[1].height = 24

	# Structured Header Section (no repetition in item rows)
	meta_rows = [
		[
			("Sales Order", data["docname"]),
			("Work Order No.", data["work_order_no"]),
			("Company", data["company"]),
		],
		[
			("Customer", data["customer"]),
			("Issued Date", data["issued_date"]),
			("Delivery Date", data["delivery_date"]),
		],
		[
			("Port", data["port"]),
			("Tang Colour", _get_left_value(data, "Tang Colour")),
			("Marking", _get_left_value(data, "Marking")),
		],
		[
			("Type of Box", _get_left_value(data, "Type of Box")),
			("Label/Artwork", _get_left_value(data, "Label/Artwork")),
			("Packing", _get_left_value(data, "PACKING")),
		],
		[
			("Standard", _get_left_value(data, "Standard")),
			("S/Marks", _get_left_value(data, "S/Marks")),
			("Spl. Instruction", data["special_instructions"]),
		],
	]

	for r_offset, trio in enumerate(meta_rows, start=2):
		col_positions = [((1, 2), (3, 4)), ((5, 5), (6, 7)), ((8, 8), (9, 10))]
		row_texts = []
		for ((lbl_start, lbl_end), (val_start, val_end)), (lbl, val) in zip(col_positions, trio):
			if lbl_end > lbl_start:
				ws.merge_cells(start_row=r_offset, start_column=lbl_start, end_row=r_offset, end_column=lbl_end)
			lc = ws.cell(row=r_offset, column=lbl_start, value=lbl)
			lc.font = font_meta_lbl
			lc.fill = meta_label_fill
			lc.alignment = Alignment(horizontal="left", vertical="center")
			for c in range(lbl_start, lbl_end + 1):
				ws.cell(row=r_offset, column=c).border = hdr_border
				ws.cell(row=r_offset, column=c).fill = meta_label_fill

			if val_end > val_start:
				ws.merge_cells(start_row=r_offset, start_column=val_start, end_row=r_offset, end_column=val_end)
			vc = ws.cell(row=r_offset, column=val_start, value=val)
			vc.font = font_meta_val
			vc.number_format = "@"
			vc.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
			for c in range(val_start, val_end + 1):
				ws.cell(row=r_offset, column=c).border = hdr_border
			row_texts.append((val, 26))
		ws.row_dimensions[r_offset].height = _estimate_row_height(row_texts, base_height=19.0)

	ws.row_dimensions[7].height = 10

	# Clean Item Table Header (Row 8)
	header_row = 8
	for col_idx, header in enumerate(ITEM_HEADERS, start=1):
		c = ws.cell(row=header_row, column=col_idx, value=header)
		c.font = font_tbl_hdr
		c.fill = table_hdr_fill
		c.border = hdr_border
		c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
	ws.row_dimensions[header_row].height = 24

	# Item Rows (Row 9+)
	col_max_lens = {idx: len(h) for idx, h in enumerate(ITEM_HEADERS, start=1)}
	current_row = header_row + 1

	for idx, item in enumerate(data["items"]):
		values = [
			item["sr_no"],
			item["brand"],
			item["buy_code"],
			item["code"],
			item["item_name"],
			item["ord_qty"],
			item["total_qty"],
			item["std_pkg"],
			item["total_ctn"],
			item["remarks"],
		]
		for col_idx, val in enumerate(values, start=1):
			cell = ws.cell(row=current_row, column=col_idx, value=val)
			cell.font = font_cell
			cell.border = hdr_border
			if idx % 2 == 1:
				cell.fill = zebra_fill

			if col_idx in (2, 3, 4, 5, 10):
				cell.number_format = "@"
				horiz = "left" if col_idx == 5 else "center"
				cell.alignment = Alignment(horizontal=horiz, vertical="center")
			elif col_idx == 1:
				cell.number_format = "0"
				cell.alignment = Alignment(horizontal="center", vertical="center")
			else:
				cell.number_format = "#,##0"
				cell.alignment = Alignment(horizontal="right", vertical="center")

			col_max_lens[col_idx] = max(col_max_lens[col_idx], len(cstr(val)))

		ws.row_dimensions[current_row].height = 18
		current_row += 1

	last_data_row = max(header_row, current_row - 1)
	ws.freeze_panes = f"A{header_row + 1}"
	ws.auto_filter.ref = f"A{header_row}:J{last_data_row}"

	min_widths = {1: 7, 2: 14, 3: 14, 4: 14, 5: 28, 6: 15, 7: 16, 8: 11, 9: 12, 10: 18}
	for col_idx in range(1, 11):
		computed = min(max(col_max_lens[col_idx] + 4, min_widths[col_idx]), 48)
		ws.column_dimensions[get_column_letter(col_idx)].width = computed

	ws.views.sheetView[0].showGridLines = True
	ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
	ws.page_setup.paperSize = ws.PAPERSIZE_A4
	ws.sheet_properties.pageSetUpPr.fitToPage = True
	ws.page_setup.fitToWidth = 1
	ws.page_setup.fitToHeight = 0


def _get_left_value(data: dict, label: str) -> str:
	"""Look up a header field value by label from extracted left_fields."""
	for lbl, val in data["left_fields"]:
		if lbl == label:
			return val
	return ""
