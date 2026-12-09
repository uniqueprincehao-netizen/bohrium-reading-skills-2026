"""Read chart values with original-file anchors."""
from datetime import date, datetime
import csv
import hashlib
import math
from pathlib import Path

from core import asset, load, local


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_value(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"Non-finite numeric input: {value}")
    return value


class SourceTable:
    def __init__(self, spec, root, work):
        self.name = spec["file"]
        self.path = asset(root, work, self.name)
        self.version = sha(self.path)
        from_work = not self.path.is_relative_to(root)
        self.anchor_path = local(work, spec["anchors"]) if from_work else None
        self.anchors = load(self.anchor_path) if self.anchor_path else {}
        self.originals = {}
        self.sheet = None
        header_row = int(spec.get("header_row", 1))
        if header_row < 1:
            raise ValueError("header_row must be at least 1")
        suffix = self.path.suffix.lower()
        if suffix in (".xlsx", ".xlsm"):
            from openpyxl import load_workbook
            book = load_workbook(self.path, read_only=True, data_only=True)
            try:
                sheet_name = spec.get("sheet")
                if sheet_name is None and len(book.sheetnames) != 1:
                    raise ValueError(f"Choose a sheet from {book.sheetnames}")
                sheet = book[sheet_name or book.sheetnames[0]]
                self.sheet = sheet.title
                rows = [(n, list(map(json_value, vals))) for n, vals in
                        enumerate(sheet.iter_rows(values_only=True), 1) if n >= header_row]
            finally:
                book.close()
        elif suffix in (".csv", ".tsv"):
            rows = []
            delimiter = spec.get("delimiter", "\t" if suffix == ".tsv" else ",")
            with self.path.open(newline="", encoding=spec.get("encoding", "utf-8-sig")) as stream:
                reader = csv.reader(stream, delimiter=delimiter, strict=True)
                while True:
                    row_number = reader.line_num + 1
                    values = next(reader, None)
                    if values is None:
                        break
                    if row_number >= header_row:
                        rows.append((row_number, values))
        else:
            raise ValueError(f"Unsupported table {self.name}. Use verified tabular extract with anchors.")
        if not rows or rows[0][0] != header_row:
            raise ValueError(f"Header row {header_row} missing in {self.name}")
        headers = [str(value).strip() if value is not None else "" for value in rows[0][1]]
        if len(set(filter(None, headers))) != len(list(filter(None, headers))):
            raise ValueError(f"Duplicate column headers in {self.name}")
        self.columns = {value: idx for idx, value in enumerate(headers) if value}
        self.rows = []
        for n, values in rows[1:]:
            if not any(value is not None and value != "" for value in values):
                continue
            if len(values) != len(headers):
                raise ValueError(f"Wrong field count in {self.name}, row {n}")
            self.rows.append((n, dict(zip(headers, values))))
        if from_work and not self.anchors:
            raise ValueError("A table in work requires original-file anchors for every used value")
        if from_work:
            for locator in self.anchors.values():
                original = local(root, locator["file"])
                if not str(locator.get("locator", "")).strip():
                    raise ValueError(f"Missing original locator for {original.name}")
                if locator["file"] not in self.originals:
                    self.originals[locator["file"]] = sha(original)

    def reference(self, number, values, column):
        if column not in self.columns:
            raise ValueError(f"Column {column!r} missing in {self.name}; available: {list(self.columns)}")
        ref = {"file": self.name, "sha256": self.version, "row": number,
               "column": column, "value": values[column]}
        if self.sheet:
            from openpyxl.utils import get_column_letter
            ref.update(sheet=self.sheet, cell=f"{get_column_letter(self.columns[column] + 1)}{number}")
        if self.anchors:
            key = f"{number}:{column}"
            if key not in self.anchors:
                raise ValueError(f"Missing original locator for {self.name} {key}")
            location = self.anchors[key].copy()
            if "value" not in location:
                raise ValueError(f"Missing separately checked original value for {self.name} {key}")
            original_value = location["value"]
            if str(original_value).strip() != str(values[column]).strip():
                raise ValueError(f"Transcribed value differs from verified original value at {key}")
            location["sha256"] = self.originals[location["file"]]
            ref["original"] = location
        return ref

    def descriptor(self):
        return {"file": self.name, "sha256": self.version, "sheet": self.sheet,
                "data_rows": len(self.rows), "verified_originals": self.originals}


def number(ref):
    raw = ref["value"]
    try:
        if isinstance(raw, bool):
            raise ValueError
        value = float(raw)
        if math.isfinite(value):
            return value
    except (ValueError, TypeError):
        pass
    raise ValueError(f"Expected finite number in {ref['file']}, row {ref['row']}, "
                     f"column {ref['column']!r}; found {raw!r}")


def matches(values, filters):
    return all(name in values and str(values[name]).strip() == str(wanted).strip()
               for name, wanted in filters.items())
