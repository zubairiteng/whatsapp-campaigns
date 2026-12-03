"""Contact import: CSV / XLS / XLSX / pasted numbers -> normalised WhatsApp numbers."""
import csv
import io
import json
import re

import phonenumbers

PHONE_HINTS = ("whatsapp", "phone", "mobile", "number", "cell", "contact", "tel")
NAME_HINTS = ("full name", "name", "customer")


def normalize_phone(raw, region: str = ""):
    """Return digits-only international number (e.g. 923001234567) or None."""
    if raw is None:
        return None
    if isinstance(raw, float):
        raw = str(int(raw))
    s = str(raw).strip()
    if not s:
        return None
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".")[0]
    if re.fullmatch(r"[\d.]+[eE]\+?\d+", s):  # 9.23001234567E11 from Excel
        try:
            s = str(int(float(s)))
        except ValueError:
            return None
    s = re.sub(r"[\s\-().]", "", s)
    if s.startswith("00"):
        s = "+" + s[2:]
    candidates = []
    if s.startswith("+"):
        candidates.append((s, None))
    else:
        if region:
            candidates.append((s, region.upper()))
        candidates.append(("+" + s.lstrip("0"), None))
    for text, reg in candidates:
        try:
            num = phonenumbers.parse(text, reg)
            if phonenumbers.is_valid_number(num):
                return f"{num.country_code}{num.national_number}"
        except phonenumbers.NumberParseException:
            continue
    return None


def _clean_key(h):
    return re.sub(r"[^a-z0-9]+", "_", str(h or "").strip().lower()).strip("_")


def read_table(filename: str, data: bytes):
    """Return list of rows (each a list of cell values)."""
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "csv" or ext == "txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return [row for row in csv.reader(io.StringIO(text), dialect)]
    if ext == "xlsx" or ext == "xlsm":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        return [list(r) for r in ws.iter_rows(values_only=True)]
    if ext == "xls":
        import xlrd
        wb = xlrd.open_workbook(file_contents=data)
        sh = wb.sheet_by_index(0)
        rows = []
        for i in range(sh.nrows):
            row = []
            for v in sh.row_values(i):
                row.append(v)
            rows.append(row)
        return rows
    raise ValueError("Unsupported file type. Please upload .csv, .xls or .xlsx")


def parse_rows(rows, region=""):
    """Detect columns, normalise phones. Returns (contacts, invalid_samples, duplicates)."""
    rows = [r for r in rows if any(str(c).strip() for c in r if c is not None)]
    if not rows:
        return [], [], 0
    first = rows[0]
    headers = [_clean_key(h) for h in first]
    first_is_header = not any(normalize_phone(c, region) for c in first if c not in (None, ""))
    body = rows[1:] if first_is_header else rows
    if not first_is_header:
        headers = ["phone", "name"] + [f"col{i}" for i in range(2, len(first))]

    phone_idx = None
    for hint in PHONE_HINTS:
        for i, h in enumerate(headers):
            if hint in h:
                phone_idx = i
                break
        if phone_idx is not None:
            break
    if phone_idx is None:  # pick the column where most values look like phones
        best = (0, 0)
        for i in range(len(headers)):
            hits = sum(1 for r in body[:30] if i < len(r) and normalize_phone(r[i], region))
            if hits > best[0]:
                best = (hits, i)
        phone_idx = best[1]

    name_idx = None
    for hint in NAME_HINTS:
        for i, h in enumerate(headers):
            if hint.replace(" ", "_") in h and i != phone_idx:
                name_idx = i
                break
        if name_idx is not None:
            break

    contacts, invalid, seen, dupes = [], [], set(), 0
    for r in body:
        raw = r[phone_idx] if phone_idx < len(r) else None
        if raw in (None, ""):
            continue
        phone = normalize_phone(raw, region)
        if not phone:
            if len(invalid) < 200:
                invalid.append(str(raw))
            continue
        if phone in seen:
            dupes += 1
            continue
        seen.add(phone)
        name = str(r[name_idx]).strip() if name_idx is not None and name_idx < len(r) and r[name_idx] is not None else ""
        fields = {}
        for i, h in enumerate(headers):
            if i in (phone_idx,) or not h or i >= len(r) or r[i] in (None, ""):
                continue
            v = r[i]
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            fields[h] = str(v).strip()
        if name:
            fields.setdefault("name", name)
        contacts.append({"phone": phone, "name": name, "fields": fields})
    return contacts, invalid, dupes


def parse_manual(text: str, region=""):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        tokens = [t.strip() for t in re.split(r"[,;\t]", line) if t.strip()]
        if any(re.search(r"[A-Za-z]", t) for t in tokens):
            rows.append([tokens[0], tokens[1] if len(tokens) > 1 else ""])
        else:
            rows.extend([[t, ""] for t in tokens])
    return parse_rows([["phone", "name"]] + rows, region)


def insert_contacts(c, campaign_id, contacts):
    """Insert into DB, return (added, already_in_campaign, opted_out)."""
    from .db import utcnow
    optouts = {r["phone"] for r in c.execute("SELECT phone FROM optouts")}
    before = c.total_changes
    now = utcnow()
    skipped = 0
    rows = []
    for ct in contacts:
        if ct["phone"] in optouts:
            skipped += 1
            rows.append((campaign_id, ct["phone"], ct["name"], json.dumps(ct["fields"]),
                         "skipped", "OPTED_OUT", "Contact has opted out of messages", now))
        else:
            rows.append((campaign_id, ct["phone"], ct["name"], json.dumps(ct["fields"]),
                         "pending", None, None, now))
    c.executemany(
        "INSERT OR IGNORE INTO contacts(campaign_id,phone,name,fields,status,error_code,error_text,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?)", rows)
    added = c.total_changes - before
    return added, len(contacts) - added, skipped
