# *********************************************************
# Script Name : systemreport_parser.py
# Purpose     : Extracts and formats systemGeneralReport.html data
#               from nested MobileView system report ZIP files into
#               a structured HTML summary.
#
# Author      : Lonnie Hailey
#
# *********************************************************
# CHANGE LOG
# 2025-09-12  Lonnie  Added Gateway Port Numbers to Gateway IPs Section
# 2025-09-13  Lonnie  Added DB Port Number and DB Name to Database Metadata Section
# 2025-09-20  Lonnie  Added DB User Name
# 2025-09-21  Lonnie  Added Installed Applications Section
# 2025-09-22  Lonnie  Print Exciters only if value is > 0 
# 2025-09-22  Lonnie  Added code to open inner zip file, e.g., 162.3.10.36.zip
# 
# *********************************************************
# To Do: 
# 2025-10-06 Bob  Add, "No Known integrations Apparant"
# 2025-10-06 Bob  Add, "SQL DB Service Pack Version"
# Note: So, applying KB5063814 (the security update) over CU20 (16.0.4205.1) produces build 16.0.4210.x, which is exactly what you have.
# *********************************************************

import os, re, sys, io, zipfile, difflib, json, html
from pathlib import Path
from datetime import datetime
from bs4 import BeautifulSoup
from bs4.element import Tag
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

# ---------- Styling for text dividers ----------
DIVIDER_WIDTH = 70  # adjust to taste

# ---------- (optional) learning knobs ----------
LEARNING_ENABLED = True
FUZZY_THRESHOLD = 0.82

# Holds the selected OUTER zip path so parsers can read inner zips
_outer_zip_selected = ""

try:
    _script_dir = Path(__file__).resolve().parent
except Exception:
    _script_dir = Path.cwd()
LEARN_FILE = str(_script_dir / "learned_aliases.json")

def _load_learned_aliases():
    p = Path(LEARN_FILE)
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}

def _save_learned_aliases(data):
    try:
        Path(LEARN_FILE).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

# ---------- helpers ----------
def _canon(s: str) -> str:
    return " ".join((s or "").strip().split()).lower().rstrip(":")

def _normkey(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())

def _best_label_match(raw_label: str, display_order):
    raw_norm = _canon(raw_label)
    candidates = [_canon(d) for d in display_order]
    if not candidates:
        return None, 0.0
    match = difflib.get_close_matches(raw_norm, candidates, n=1, cutoff=FUZZY_THRESHOLD)
    if not match:
        return None, 0.0
    best_norm = match[0]
    for disp in display_order:
        if _canon(disp) == best_norm:
            sm = difflib.SequenceMatcher(a=raw_norm, b=best_norm)
            return disp, sm.ratio()
    return None, 0.0

def _find_heading(soup, title: str):
    tcanon = _canon(title)
    node = soup.find(
        lambda t: getattr(t, "name", None) in ("h1","h2","h3","h4","h5","div","span","a")
        and _canon(t.get_text(" ", strip=True)) == tcanon
    )
    if node: return node
    node = soup.find(
        lambda t: getattr(t, "name", None) in ("h1","h2","h3","h4","h5","div","span","a")
        and ((t.get("id") and _canon(t.get("id")) == tcanon)
             or (t.get("name") and _canon(t.get("name")) == tcanon))
    )
    if node: return node
    node = soup.find(
        lambda t: getattr(t, "name", None) in ("h1","h2","h3","h4","h5","div","span","a")
        and (tcanon in _canon(t.get_text(" ", strip=True)))
    )
    return node

def _find_heading_any(soup, titles):
    if isinstance(titles, (list, tuple)):
        for t in titles:
            n = _find_heading(soup, t)
            if n: return n
        return None
    return _find_heading(soup, titles)

def _extract_sqlserver_host(jdbc_url: str) -> str:
    s = (jdbc_url or "").strip()
    m = re.search(r"^jdbc:sqlserver://([^;:/\s]+)", s, flags=re.IGNORECASE)
    return m.group(1) if m else ""

def _extract_host_generic(v: str) -> str:
    v = (v or "")
    m = re.search(r'\b(?:\d{1,3}\.){3}\d{1,3}\b', v)
    if m: return m.group(0)
    m = re.search(r'\b[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\b', v)
    return m.group(0) if m else ""

def extract_am_node_ip(soup):
    """Extract AM Node ID IPv4 from the HTML."""
    txt = soup.get_text(" ", strip=True)
    m = re.search(r'AM\s*Node\s*ID\s*[:=]\s*(\d{1,3}(?:\.\d{1,3}){3})', txt, re.I)
    return m.group(1) if m else None


def _decode_sqlserver_version(vstr: str):
    m = re.match(r"\s*(\d+)(?:\.(\d+))?", vstr or "")
    if not m: return None
    major = int(m.group(1)); minor = int(m.group(2) or 0)
    if major == 10 and minor >= 50:
        return "Microsoft SQL Server 2008 R2"
    mapping = {
        8: "Microsoft SQL Server 2000",
        9: "Microsoft SQL Server 2005",
        10: "Microsoft SQL Server 2008",
        11: "Microsoft SQL Server 2012",
        12: "Microsoft SQL Server 2014",
        13: "Microsoft SQL Server 2016",
        14: "Microsoft SQL Server 2017",
        15: "Microsoft SQL Server 2019",
        16: "Microsoft SQL Server 2022",
        17: "Microsoft SQL Server vNext",
    }
    return mapping.get(major)

def _pick_best_sqlserver_version(text: str) -> str:
    if not text:
        return ""
    low = text.lower()
    best = ("", -10)
    for m in re.finditer(r'\b(\d{1,2})\.(\d{1,2})\.(\d{3,5})(?:\.\d+)?\b', text):
        maj = int(m.group(1)); minr = int(m.group(2)); build = m.group(3)
        start = m.start()
        window = low[max(0, start-80): start+80]
        score = 0
        if "sql server" in window: score += 3
        if minr == 0: score += 2
        if maj == 10 and minr == 50: score += 2
        if 8 <= maj <= 17: score += 1
        if re.search(r'\b(mobileview|driver\s*version|jre|java|jvm|tomcat|spring|client|ui)\b', window, re.I):
            score -= 2
        if score > best[1]:
            best = (f"{maj:02d}.{minr:02d}.{build}", score)
    return best[0] if best[1] >= 2 else ""

def _render_html(label: str, sections_output, internal_ip: str, output_path: str = "") -> str:
    ts = datetime.now().strftime("%Y-%m-%d %I:%M %p")
    try:
        script_name = os.path.abspath(__file__)
    except NameError:
        script_name = os.path.basename(sys.argv[0]) if getattr(sys, "argv", None) else "unknown"
        
    out_path_obj = Path(output_path)
    output_folder = out_path_obj.parent.name
    output_file = out_path_obj.name

    # friendly_location = f"<br>{out_path_obj.parent.name} / {out_path_obj.name}"
    # friendly_location = out_path_obj.name


    parts = [
        f'<html><head><meta charset="utf-8"><title>SYS RPT – {internal_ip}</title><style>',
        'body{font-family:Arial, sans-serif; zoom:1.4;}h1{margin-bottom:4px} h2{margin:18px 0 8px}',
        '.pre{white-space:pre-wrap;font-family:ui-monospace,Consolas,monospace}',
        'table{font-size:0.9em; font-family:Arial, sans-serif; border-collapse:collapse}',
        'td,th{padding:2px 6px; border:none; font-size:0.9em}',
        '</style></head><body>',
        
        f"<h1>PARSED SYSTEM REPORT – {internal_ip}</h1>",

        f"<div>",

        f"<b><br>Output File:</b> {output_file}<br><br>",

        f"Script Location: {script_name}<br><br>",
        f"Source Zip: {_outer_zip_selected}<br><br>",
        f"Output File (full path): {output_path}<br><br>",
        f"Generated: {ts}",
        f"</div>",
    ]


    last_title = None

    for sec in sections_output:
        title = sec["title"]

        if title != last_title:
            parts.append(f"<h2>{html.escape(title)}</h2>")
            last_title = title

        if sec.get("kind") == "raw":
            parts.append(sec.get("html", ""))
        else:
            text = "\n".join(sec.get("lines", [])) if sec.get("lines") else "—"
            parts.append('<pre class="pre">' + html.escape(text) + "</pre>")

    parts.append("</body></html>")
    return "".join(parts)

# ---------- tolerant label/value extraction ----------
def _read_label_value_from_text(text):
    m = re.match(r'\s*([^:=–\-]{2,80})\s*[:=–\-]\s*(.+?)\s*$', text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return None, None

def _yield_label_values_from_region(region):
    # div/span
    for div in region.find_all("div", recursive=True):
        spans = div.find_all("span")
        if len(spans) >= 2:
            lab = spans[0].get_text(" ", strip=True).rstrip(":")
            val = spans[-1].get_text(" ", strip=True)
            if lab or val:
                yield lab, val
        else:
            t = div.get_text(" ", strip=True)
            lab, val = _read_label_value_from_text(t)
            if lab and val:
                yield lab, val
    # tables
    for table in region.find_all("table", recursive=True):
        for tr in table.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            if not cells: continue
            lab = cells[0].get_text(" ", strip=True).rstrip(":")
            val = cells[-1].get_text(" ", strip=True) if len(cells) >= 2 else ""
            if not val and len(cells) == 1:
                t = cells[0].get_text(" ", strip=True)
                lab2, val2 = _read_label_value_from_text(t)
                if lab2 and val2:
                    yield lab2, val2
                    continue
            yield lab, val
    # dl/dt/dd
    for dl in region.find_all("dl", recursive=True):
        for dt, dd in zip(dl.find_all("dt"), dl.find_all("dd")):
            lab = dt.get_text(" ", strip=True).rstrip(":")
            val = dd.get_text(" ", strip=True)
            yield lab, val
    # p/li with inline "Label: Value"
    for node in region.find_all(["p", "li"], recursive=True):
        for line in node.get_text("\n", strip=True).splitlines():
            lab, val = _read_label_value_from_text(line)
            if lab and val:
                yield lab, val

# ---------- parsers ----------


# This update will capture the full engine header line along with all Engine IP Addresses 

def parse_engine_web_ip(soup):

    head = _find_heading_any(soup, ["Engine statistics and configurations",
                                    "Engine statistics & configurations"])
    if not head:
        return ["No 'Engine statistics and configurations' section found"]

    # If the heading is inside a <details>, use that <details> (prevents jumping to the wrong section)
    details = head.find_parent("details") or head.find_next("details") or head

    text = details.get_text("\n", strip=True).replace("\t", " ")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    ip_any      = re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b')
    url_host_ip = re.compile(r'(?i)https?://(\d{1,3}(?:\.\d{1,3}){3})(?::\d+)?/')
    # MATCHES: "MV App", "MV App1", "MV App 1", etc.
    # mv_re       = re.compile(r'(?i)\bMV\s*App(?:\s*\d+)?\b')
    mv_re = re.compile(r'(?i)(\bMV\s*App(?:\s*\d+)?\b|gateway-web|gatewayService)')

    out = []

    for i, ln in enumerate(lines):
        if not mv_re.search(ln):
            continue

        header = ln

        # Gateway URL host IP (exclude it if present)
        m_url = url_host_ip.search(ln)
        gateway_ip = m_url.group(1) if m_url else None

        engine_ip = None

        # Scan forward a bit to find the engine IP (often appears after "IP Address:")
        for j in range(i, min(i + 30, len(lines))):
            if re.search(r'(?i)^ip address\b', lines[j]):
                # Next few lines usually contain the IP
                for k in range(j, min(j + 8, len(lines))):
                    m = ip_any.search(lines[k])
                    if m and m.group(0) != gateway_ip:
                        engine_ip = m.group(0)
                        break
                if engine_ip:
                    break

            # Fallback: any IP in the window that isn't the gateway host
            m = ip_any.search(lines[j])
            if m and m.group(0) != gateway_ip:
                engine_ip = m.group(0)
                break

        out.append(f"{header} | IP Address: {engine_ip if engine_ip else 'N/A'}")
        out.append("")

        # ---- MAPS (scoped to this engine block) ----
        MAP_KEYS = [
            "Total Campuses",
            "Total Buildings",
            "Total Floors",
            "Total Maps",
            "Total APs",
            "Total Unreachable APs",
            "Total LRs",
            "Auto Calibration",
            "Max AP Per Map",
            "Max Map Image Size",
            "Max Map Grid Size",
        ]

        found_maps = {}


        found_maps = {}

        # Use DOM-based extractor (same logic used elsewhere)
        for lab, val in _yield_label_values_from_region(details):
            lab_clean = lab.rstrip(":").strip()
            if lab_clean in MAP_KEYS and lab_clean not in found_maps:
                found_maps[lab_clean] = val.strip()

        # ---- PRINT MAPS ONCE PER ENGINE ----
        if found_maps:
            for key in MAP_KEYS:
                out.append(f"{key}: {found_maps.get(key, 'N/A')}")
        else:
            for key in MAP_KEYS:
                out.append(f"{key}: N/A")

        out.append("")
 

    return out or ["No MV App entries/IPs found (report format may differ)"]




def parse_spans(soup, section_name, labels):
    head = _find_heading_any(soup, section_name)
    if not head: return []
    details = head.find_next("details")
    if not details: return []
    want_map = {_canon(k): k.rstrip(":") for k in (labels or [])}
    found = {}
    for lab, val in _yield_label_values_from_region(details):
        ck = _canon(lab)
        if not labels:
            if lab: found[lab] = val
        elif ck in want_map and (want_map[ck] not in found):
            found[want_map[ck]] = val
    if labels:
        return [f"{lab}: {found.get(lab, '')}" for lab in labels]
    return [f"{k}: {v}" for k, v in found.items()]

def parse_table_kv(soup, section_name, labels):
    head = _find_heading(soup, section_name)
    if not head: return []
    details = head.find_next("details")
    if not details: return []
    want_map = {_canon(k): k.rstrip(":") for k in (labels or [])}
    found = {}
    for lab, val in _yield_label_values_from_region(details):
        ck = _canon(lab)
        if not labels:
            if lab: found[lab] = val
        elif ck in want_map and (want_map[ck] not in found):
            found[want_map[ck]] = val
    if labels:
        return [f"{lab}: {found.get(lab, '')}" for lab in labels]
    return [f"{k}: {v}" for k, v in found.items()]

def parse_license(soup):
    lines = []
    head = _find_heading(soup, "License")
    if not head: return lines
    details = head.find_next("details")
    if not details: return lines
    text = details.get_text(" ", strip=True)
    m = re.search(r"\{([^{}]*)\}", text, re.S)
    scan_text = m.group(1) if m else text
    pairs = re.findall(r'([A-Za-z0-9_]+)\s*[:=]\s*([^,;}\s]*)', scan_text)
    kv = {}
    for k, v in pairs:
        if k not in kv:
            kv[k.strip()] = v.strip()
    PRIORITY_KEY = "INTERNAL_HUGS_KEY"
    ALWAYS_KEYS  = ("INTERNAL_PATIENT_PROTECTION_KEY", "INTERNAL_CONTACT_TRACING_KEY")
    def _is_non_null(v: str) -> bool:
        s = (v or "").strip()
        return bool(s) and s.lower() not in {"null", "none", "undefined", "na", "n/a"}
    v = kv.get(PRIORITY_KEY)
    if isinstance(v, str) and v.lower() == "true":
        lines.append(f"{PRIORITY_KEY}: true")
    for k in ALWAYS_KEYS:
        v = kv.get(k, "")
        if re.search(r'(_KEY|_APPLICATION)$', k) and _is_non_null(v):
            lines.append(f"{k}: {v}")
    for k, v in kv.items():
        if k in (PRIORITY_KEY, *ALWAYS_KEYS): continue
        if not re.search(r'(_KEY|_APPLICATION)$', k): continue
        if _is_non_null(v):
            lines.append(f"{k}: {v}")
    return lines

def parse_license_analytics_enabled(soup):
    """
    Emits:
      ANALYTICS_ENABLED=Yes  (iff raw ANALYTICS_ENABLED=true)
      Actual Line from License reads: ANALYTICS_ENABLED<sep><raw>
    """
    lines = []
    head = _find_heading(soup, "License")
    if not head:
        lines.append("ANALYTICS_ENABLED=No")
        lines.append("Actual Line from License reads: ANALYTICS_ENABLED=")
        return lines

    details = head.find_next("details")
    if not details:
        lines.append("ANALYTICS_ENABLED=No")
        lines.append("Actual Line from License reads: ANALYTICS_ENABLED=")
        return lines

    text = details.get_text(" ", strip=True)
    m = re.search(r"\{([^{}]*)\}", text, re.S)
    scan_text = m.group(1) if m else text

    pairs = re.findall(r'([A-Za-z0-9_]+)\s*[:=]\s*([^,;}\s]*)', scan_text)
    kv = {k.strip(): v.strip() for k, v in pairs}

    v = (kv.get("ANALYTICS_ENABLED", "") or "").strip().lower()
    enabled = "Yes" if v == "true" else "No"
    lines.append(f"ANALYTICS_ENABLED={enabled}")

    m2 = re.search(r'(?i)\bANALYTICS_ENABLED\b\s*([:=])\s*([^\s,;}]*)', scan_text)
    sep = m2.group(1) if m2 else "="
    raw_val = m2.group(2) if m2 else ""
    lines.append(f"Actual Line from License reads: ANALYTICS_ENABLED{sep}{raw_val}")

    return lines

def parse_raw_details_flat(soup, section_name: str) -> str:
    head = _find_heading(soup, section_name)
    if not head: return ""
    details = head.find_next("details")
    if not details: return ""
    summary = details.find("summary")
    summary_text = summary.get_text(" ", strip=True) if summary else ""
    inner_html = "".join(
        str(node) for node in details.contents
        if not (isinstance(node, Tag) and node.name == "summary")
    )
    summary_html = f"<div class='summary-like'>{html.escape(summary_text)}</div>" if summary_text else ""
    return f"<div class='details-flat'>{summary_html}{inner_html}</div>"

def parse_exciter_gateways(soup, section_name: str):
    head = _find_heading(soup, section_name)
    if not head: return []
    details = head.find_next("details")
    if not details: return []
    def _is_gateway_header(text: str) -> bool:
        tl = text.lower()
        return ("gatewayservice" in tl) or ("/gateway-web" in tl) or (" gateway" in tl) or ("gtw" in tl)
    keep_patterns = [r"^(EX\d{3,4}\w*)$", r"^(GW\d{3,4}(?:/GW\d{4})?)$", r"^(DC1000)$", r"^(Unsupported Type)$", r"^(Unknown Type Devices)$"]
    keep_regs = [re.compile(p, re.I) for p in keep_patterns]
    def _collect_from_region(region):
        device_lines = []; ip_val = ""
        for lab, val in _yield_label_values_from_region(region):
            if any(r.match(lab) for r in keep_regs):
                device_lines.append(f"{lab}: {val}")
            if not ip_val and _canon(lab) == "ip address":
                ip_val = val.strip()
        return device_lines, ip_val
    lines = []
    headers = [h for h in details.find_all(["h1","h2","h3","h4"], recursive=True)]
    for h in headers:
        hdr_text = h.get_text(" ", strip=True)
        if not _is_gateway_header(hdr_text):
            continue
        region_nodes = []
        for sib in h.next_siblings:
            if isinstance(sib, Tag) and sib.name in ("h1","h2","h3","h4"): break
            region_nodes.append(sib)
        from bs4 import BeautifulSoup as _BS
        region = _BS("".join(str(n) for n in region_nodes), "html.parser")
        group = [f"Gateway: {hdr_text}"]
        device_lines, ip_value = _collect_from_region(region)
        if device_lines:
            group.extend(device_lines)
            if ip_value:
                inserted = False
                for idx, line in enumerate(group[1:], start=1):
                    if re.match(r'^(EX\d{3,4}\w*|GW\d{3,4}(?:/GW\d{4})?|DC1000):', line, re.I):
                        group.insert(idx + 1, f"IP Address: {ip_value}"); inserted = True; break
                if not inserted:
                    group.append(f"IP Address: {ip_value}")
        else:
            if ip_value:
                group.append(f"IP Address: {ip_value}")
        if group:
            if lines: lines.append("")
            lines.extend(group)
    return lines

# --- Gateways → collect "gateway" URL host (IP) and Port (if present) — no arrow symbol ---
def parse_gateway_ips(soup, section_name: str) -> list[str]:
    """
    Returns lines as:  <IP>;  Port: <port or N/A>
    Extracted ONLY from the 'gateway' URL column in the Gateways table (ignores engineIp).
    Falls back to scanning the document for gateway-web URLs.
    """
    def _canon_local(s: str) -> str:
        return re.sub(r"\s+", " ", (s or "").strip().lower())

    head = _find_heading(soup, section_name)
    if not head:
        return []

    # Candidate tables near the heading
    tables = []
    det = head.find_next("details")
    if det:
        t = det.find("table")
        if t:
            tables.append(t)
    t2 = head.find_next("table")
    if t2:
        tables.append(t2)
    for sib in head.next_siblings:
        if isinstance(sib, Tag) and sib.name in ("h1", "h2", "h3"):
            break
        if isinstance(sib, Tag):
            tables.extend(sib.find_all("table"))

    # de-dupe tables
    uniq = []
    seen = set()
    for t in tables:
        if id(t) not in seen:
            seen.add(id(t))
            uniq.append(t)

    pairs = set()  # (ip, port or "N/A")

    def _extract_ip_port(text: str):
        m = re.search(r'(?i)\w+://([^/:]+)(?::(\d+))?/', text)
        if not m:
            m = re.search(r'(?i)\w+://([^/:]+)(?::(\d+))?(?:\s|$)', text)
        if not m:
            return None, None
        host, port = m.group(1), m.group(2)
        if not re.match(r'^\d{1,3}(?:\.\d{1,3}){3}$', host):
            return None, None
        return host, (port if port else "N/A")

    # Parse tables
    for table in uniq:
        gateway_col_idx = None
        thead = table.find("thead")
        if thead:
            tr = thead.find("tr")
            if tr:
                hdrs = [th.get_text(" ", strip=True) for th in tr.find_all(["th","td"], recursive=False)]
                for i, h in enumerate(hdrs):
                    if _canon_local(h) == "gateway":
                        gateway_col_idx = i
                        break

        tbody = table.find("tbody") or table
        for tr in tbody.find_all("tr"):
            cell = None
            if gateway_col_idx is not None:
                tds = tr.find_all(["td","th"], recursive=False)
                if gateway_col_idx < len(tds):
                    cell = tds[gateway_col_idx]
            if cell is None:
                cell = tr.find("td", attrs={"title": "gateway"})
            if not cell:
                continue

            txt = cell.get_text(" ", strip=True)
            ip, port = _extract_ip_port(txt)
            if ip:
                pairs.add((ip, port or "N/A"))

    # Fallback: scan whole document for gateway-web URLs
    if not pairs:
        text = soup.get_text(" ", strip=True)
            
        for m in re.finditer(r'(?i)https?://(\d{1,3}(?:\.\d{1,3}){3})(?::(\d+))?/[^ \t]*gateway[^/ \t]*', text):
            ip = m.group(1); port = m.group(2) or "N/A"
            pairs.add((ip, port))
            
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # match ANY gateway-* variant
            if re.search(r'gateway[^/ \t]*', href, re.I):
                m = re.search(r'(?i)https?://(\d{1,3}(?:\.\d{1,3}){3})(?::(\d+))?', href)
                if m:
                    pairs.add((m.group(1), m.group(2) or "N/A"))

    if not pairs:
        return []

    # Numeric IP then port (N/A last)
    def _sort_key(t):
        ip, port = t
        ipk = tuple(int(p) for p in ip.split("."))
        pk = (999999 if port == "N/A" else int(port))
        return (ipk, pk)

    lines = []
    for ip, port in sorted(pairs, key=_sort_key):
        lines.append(f"{ip};  Port: {port}")
    return lines

# --- Queues Sizes: HttpPostChannel extractor ---
def parse_queues_sizes_httppost(soup, section_name: str | list[str]) -> list[str]:
    head = _find_heading_any(soup, section_name)
    if not head:
        return ["Queues Sizes: No integrations exists"]

    details = head.find_next("details")
    region = details if details else head

    text = region.get_text("\n", strip=True)
    matches = re.findall(r'(?im)^\s*(HttpPostChannel[^\r\n]*)', text)

    if matches:
        return [f"Yes. Integration exists -> {m.strip()}" for m in matches]
    else:
        return ["No. Integration does not exist"]

def parse_find_label(soup, section_name, labels, label_aliases=None):
    def _na_all():
        if labels in (None, [], "__AUTO__"):
            return []
        return [f"{lab.rstrip(':')}: N/A" for lab in (labels or [])]

    head = _find_heading_any(soup, section_name)
    if not head: return _na_all()
    details = head.find_next("details")
    if not details: return _na_all()

    if labels == "__AUTO__":  # auto-discover
        seen = set(); discovered = []
        for lab, _ in _yield_label_values_from_region(details):
            if lab and lab not in seen:
                discovered.append(lab); seen.add(lab)
        labels = discovered

    display_order = [disp.rstrip(":") for disp in (labels or [])]

    learned = _load_learned_aliases() if LEARNING_ENABLED else {}
    section_key = section_name if isinstance(section_name, str) else (section_name[0] if section_name else "")
    learned_map = learned.get(section_key, {})

    # Alias map: alias -> canonical display label
    wanted_norm_to_disp = {}
    for disp in display_order:
        wanted_norm_to_disp[_normkey(disp)] = disp
        if label_aliases and disp in label_aliases:
            for alias in (label_aliases[disp] or []):
                wanted_norm_to_disp[_normkey(alias)] = disp
        if disp in learned_map:
            for alias in (learned_map[disp] or []):
                wanted_norm_to_disp[_normkey(alias)] = disp

    found = {}

    def _maybe_learn(disp_target, raw_label):
        if not LEARNING_ENABLED or not raw_label or disp_target not in display_order:
            return
        if label_aliases and disp_target in label_aliases:
            if any(_normkey(raw_label) == _normkey(a) for a in label_aliases[disp_target]):
                return
        learned.setdefault(section_key, {}); learned[section_key].setdefault(disp_target, [])
        if all(_normkey(raw_label) != _normkey(a) for a in learned[section_key][disp_target]):
            learned[section_key][disp_target].append(raw_label); _save_learned_aliases(learned)

    # Scan details region
    for lab, val in _yield_label_values_from_region(details):
        if not lab:
            continue
        key = _normkey(lab)
        if key in wanted_norm_to_disp:
            disp = wanted_norm_to_disp[key]
            if (disp not in found) or (str(found.get(disp, "")).strip() == ""):
                found[disp] = val
            continue
        disp_guess, score = _best_label_match(lab, display_order)
        if disp_guess and score >= FUZZY_THRESHOLD:
            if (disp_guess not in found) or (str(found.get(disp_guess, "")).strip() == ""):
                found[disp_guess] = val
                _maybe_learn(disp_guess, lab)

    # Optional fallbacks
    FALLBACKS = {
        "Reserved CPU Clock Speed":           ["CPU Clock Speed", "Required CPU Clock Speed(Per Core)"],
        "Required Reserved Number of Cores":  ["Required Number Of Cores"],
        "Reserved Memory":                    ["Memory Gb"],
        "Required Reserved Memory":           ["Required Memory Gb"],
    }
    for target, sources in FALLBACKS.items():
        if target in (labels or []) and not (found.get(target) or "").strip():
            for src in sources:
                v = (found.get(src) or "").strip()
                if v:
                    found[target] = v
                    break

    # Emit lines with sentinels
    out = []
    for disp in display_order:
        if disp in {"__BREAK__", "__BLANK__", "<br>", "<BR>"}:
            out.append(""); continue
        if disp in {"__LINE__", "<hr>", "<HR>"}:
            out.append("─" * DIVIDER_WIDTH); continue
        if disp in {"__LINE_THICK__", "__HR_THICK__"}:
            bar = "═" * DIVIDER_WIDTH
            out.extend([bar, bar]); continue

        val = (found.get(disp, "") or "").strip()
        out.append(f"{disp}: {val if val else 'N/A'}")
    return out

def parse_db_meta(soup, section_name, labels):
    head = _find_heading_any(soup, section_name)
    if head:
        det = head.find_next("details")
        if det:
            region = det
        else:
            sib_html = []
            for sib in head.next_siblings:
                if isinstance(sib, Tag) and sib.name in ("h1","h2","h3","h4"):
                    break
                sib_html.append(str(sib))
            region = BeautifulSoup("".join(sib_html), "html.parser")
    else:
        region = soup

    whole = soup.get_text("\n", strip=True)
    found = {}
    server_host = ""

    # Normalize helpers
    def _normalize_url(v: str): 
        return (v or "").strip()

    def _infer_driver_name(text: str):
        m = re.search(r'Microsoft\s+JDBC\s+Driver\s+\d+(?:\.\d+)?\s+for\s+SQL\s*Server', text, re.I)
        if m: 
            return " ".join(m.group(0).split())
        return ""

    # --- Scan KV pairs ---
    for lab, val in _yield_label_values_from_region(region):
        lk = _normkey(lab)
        if lk == "username":
            found["userName"] = val.strip()
        elif lk in ("url", "uri", "jdbcurl", "connectionurl"):
            found["URL"] = _normalize_url(val)
        elif lk in ("drivername", "jdbcdriver", "driverclass"):
            found["driverName"] = _infer_driver_name(val) or val.strip()
        elif lk == "databasename":
            found["databaseName"] = val.strip()
        elif lk in ("databaseproductversion", "dbproductversion"):
            found["databaseProductVersion"] = val.strip()
        elif lk in ("databaseproductname", "productname"):
            found["databaseProductName"] = val.strip()
        elif lk in ("server", "hostname", "datasource"):
            h = _extract_host_generic(val)
            if h: 
                server_host = h

    blob = region.get_text("\n", strip=True)

    # -----------------------------
    #  URL FIX — ALWAYS PICK CORRECT ONE
    # -----------------------------
    all_urls = re.findall(r'jdbc:sqlserver://[^ \t<>"\']+', whole, flags=re.I)

    clean = None
    for u in all_urls:
        if re.search(r'//[^/:]+:\d+', u):
            clean = u
            break

    if not clean and all_urls:
        clean = all_urls[-1]

    if clean:
        m = re.match(r'(jdbc:sqlserver://[^;:]+:\d+)', clean)
        if m:
            clean = m.group(1)
        if not clean.endswith(";"):
            clean += ";"
        found["URL"] = clean

    # -----------------------------
    #  databaseName FIX
    # -----------------------------
    dbname = ""

    # 1. From URL
    url_val = found.get("URL", "")
    m = re.search(r'databaseName\s*=\s*([A-Za-z0-9_-]+)', url_val, re.I)
    if m:
        dbname = m.group(1).strip()

    # 2. JDBC config blocks
    if not dbname:
        config_blocks = re.findall(
            r'statementPooling=.*?applicationIntent=.*?;',
            whole,
            flags=re.I | re.S
        )
        for block in config_blocks:
            m = re.search(r'databaseName\s*=\s*([A-Za-z0-9_-]+)', block, re.I)
            if m:
                dbname = m.group(1).strip()
                break

    # 3. Fallback (exclude BI/reporting DBs)
    if not dbname:
        all_names = re.findall(r'\bdatabaseName\s*=\s*([A-Za-z0-9_-]+)', whole, re.I)
        for name in all_names:
            if name.lower() not in ("bi_section", "analytics", "reporting"):
                dbname = name.strip()
                break

    found["databaseName"] = dbname if dbname else "N/A"

    # -----------------------------
    #  Driver name fallback
    # -----------------------------
    if not found.get("driverName"):
        d = _infer_driver_name(blob) or _infer_driver_name(whole)
        if d:
            found["driverName"] = d

    # -----------------------------
    #  Product version fallback
    # -----------------------------
    if not found.get("databaseProductVersion"):
        v = _pick_best_sqlserver_version(blob) or _pick_best_sqlserver_version(whole)
        if v:
            found["databaseProductVersion"] = v

    # -------------------------------------------------
    #  SQL VERSION TRANSLATION FUNCTION (LOCAL HELPER)
    # -------------------------------------------------
    def _translate_sql_version(ver: str):
        m = re.match(r"(\d+)\.(\d+)\.(\d+)", ver or "")
        if not m:
            return "Unknown SQL Version"

        major = int(m.group(1))
        build = int(m.group(3))

        major_map = {
            8: "SQL Server 2000",
            9: "SQL Server 2005",
            10: "SQL Server 2008",
            11: "SQL Server 2012",
            12: "SQL Server 2014",
            13: "SQL Server 2016",
            14: "SQL Server 2017",
            15: "SQL Server 2019",
            16: "SQL Server 2022"
        }
        base = major_map.get(major, "Unknown SQL Version")

        cu_map = {
            4198: "CU18 or later",
            4210: "CU20 (includes KB5063814 patch)"
        }
        cu = cu_map.get(build, f"Build {build}")

        return f"{base} – {cu}"

    # -----------------------------
    #  FINAL FORMATTED OUTPUT BLOCK
    # -----------------------------
    lines = []
    for lab in labels:
        if lab == "databaseName":
            lines.append(f"databaseName={found.get('databaseName')};")

        elif lab == "databaseProductVersion":
            raw = found.get("databaseProductVersion", "N/A")
            translated = _translate_sql_version(raw)
            lines.append(f"databaseProductVersion: {raw}")
            lines.append(f"databaseProductVersion (translated): {translated}")

        else:
            v = found.get(lab, "N/A")
            lines.append(f"{lab}: {v}")

    return lines

def parse_inner_zip_ips(soup, _unused) -> list[str]:
    """
    Summarize inner ZIP names that are IPs (for HA detection).
    """
    if not _outer_zip_selected:
        return ["No IP-named inner ZIPs found"]

    ips = _list_ip_inner_zips(_outer_zip_selected)

    if not ips:
        return ["No IP-named inner ZIPs found"]
    if len(ips) == 1:
        return [f"IP Address 1: {ips[0]}  (Single node)"]

    return [
        f"IP Address 1: {ips[0]}",
        f"IP Address 2: {ips[1]}",
        "Probable High Availability System",
    ]

def parse_heartbeat_ips(soup, section_name: str):
    ip_re = re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b')
    ips = set()

    head = _find_heading_any(soup, section_name)
    details = head.find_next("details") if head else None
    regions = [r for r in (details, head) if r]

    def _scan_tables(region):
        nonlocal ips
        for table in region.find_all("table", recursive=True):
            header_idx = None
            saw_header = False
            for tr in table.find_all("tr"):
                cells = tr.find_all(["th", "td"])
                if not cells:
                    continue
                if (not saw_header) and tr.find_all("th"):
                    saw_header = True
                    texts = [c.get_text(" ", strip=True) for c in cells]
                    for i, t in enumerate(texts):
                        if _normkey(t) in ("nodeid", "nodeip", "node", "id"):
                            header_idx = i
                            break
                    continue
                if header_idx is not None and len(cells) > header_idx:
                    cell = cells[header_idx]
                    text = cell.get("title") or cell.get_text(" ", strip=True)
                    m = ip_re.search(text)
                    if not m:
                        for child in cell.find_all(True):
                            tt = child.get("title") or child.get_text(" ", strip=True)
                            mm = ip_re.search(tt)
                            if mm:
                                m = mm
                                break
                    if m:
                        ips.add(m.group(0))
                else:
                    row_text = " ".join(c.get_text(" ", strip=True) for c in cells)
                    m = ip_re.search(row_text)
                    if m:
                        ips.add(m.group(0))

    for region in regions:
        _scan_tables(region)

    if not ips:
        for el in soup.find_all(True):
            ttl = el.get("title")
            if ttl and _canon(ttl) == "nodeid":
                val = el.get_text(" ", strip=True)
                m = ip_re.search(val)
                if m:
                    ips.add(m.group(0))

    if not ips:
        raw = soup.decode()
        for m in re.finditer(r"title\s*=\s*['\"]nodeid['\"][^>]*>([^<]+)<", raw, re.I):
            val = m.group(1).strip()
            mm = ip_re.search(val)
            if mm:
                ips.add(mm.group(0))

    if not ips:
        return ["N/A"]

    def _ipkey(ip):
        return tuple(int(p) for p in ip.split("."))

    return [ip for ip in sorted(ips, key=_ipkey)]

# ---------- pickers ----------
def pick_output_dir(cli_default: str = "") -> str:
    if len(sys.argv) >= 3 and os.path.isdir(sys.argv[2]):
        return sys.argv[2]
    messagebox.showinfo("Output folder", "Please select your output folder")
    d = filedialog.askdirectory(title="Choose output folder", mustexist=True, initialdir=cli_default or os.getcwd())
    return d or ""

def _pick_from_list(title: str, items, prompt="Select one item"):
    if not items: return None
    sel = {"value": None}
    win = tk.Toplevel()
    win.title(title); win.geometry("520x360"); win.grab_set()
    tk.Label(win, text=prompt).pack(anchor="w", padx=10, pady=(10, 4))
    frame = tk.Frame(win); frame.pack(fill="both", expand=True, padx=10, pady=4)
    scrollbar = tk.Scrollbar(frame); scrollbar.pack(side="right", fill="y")
    lb = tk.Listbox(frame, yscrollcommand=scrollbar.set, selectmode="single")
    for i in items: lb.insert("end", i)
    lb.pack(side="left", fill="both", expand=True); scrollbar.config(command=lb.yview)
    if items: lb.selection_set(0)
    btns = tk.Frame(win); btns.pack(pady=10)
    def _ok():
        idx = lb.curselection(); sel["value"] = items[idx[0]] if idx else None; win.destroy()
    def _cancel():
        sel["value"] = None; win.destroy()
    tk.Button(btns, text="OK", command=_ok, width=10).pack(side="left", padx=5)
    tk.Button(btns, text="Cancel", command=_cancel, width=10).pack(side="left", padx=5)
    win.wait_window()
    return sel["value"]

def _select_report_in_inner_zip(inner_zip: zipfile.ZipFile, target_filename="systemGeneralReport.html"):
    target_lower = target_filename.lower()
    candidates = [n for n in inner_zip.namelist() if n.split("/")[-1].lower() == target_lower]
    if not candidates: return None
    if len(candidates) == 1: return candidates[0]
    return _pick_from_list("Pick systemGeneralReport.html", candidates,
                           f"Multiple '{target_filename}' found. Select one:")

# --- Discover IP-named inner ZIPs from OUTER zip ---
def _list_ip_inner_zips(outer_zip_path: str) -> list[str]:
    """
    Returns a list of unique IPv4 strings taken from inner zip names inside the OUTER zip.
    Preserves the original order of appearance.
    """
    ip_rx = re.compile(r'^\s*(\d{1,3}(?:\.\d{1,3}){3})\s*$')
    ips = []
    seen = set()
    with zipfile.ZipFile(outer_zip_path, "r") as z:
        for name in z.namelist():
            if not name.lower().endswith(".zip"):
                continue
            base = name.split("/")[-1].rsplit(".", 1)[0]  # strip path + .zip
            m = ip_rx.match(base)
            if m:
                ip = m.group(1)
                if ip not in seen:
                    seen.add(ip); ips.append(ip)
    return ips

# ---------- CONFIG ----------
SECTION_CONFIG = [
    # System — exact labels (with aliases)
    {"name":"System","display":"System","parser":"find_label",
     "labels":[
        "Database type",
        "Deployment Size",
        "Free Disk Space",
        "AM Node ID",
        "__BREAK__",
        "Reserved CPU Clock Speed",
        "Required Reserved Number of Cores",
        "Reserved Memory",
        "Required Reserved Memory",
        "__BREAK__",
        "Number of Cores",
        "Required CPU Clock Speed(Per Core)",
        "Required Number Of Cores",
        "Required Memory Gb",
        "CPU Clock Speed",
        "Memory Gb",
     ],
     "label_aliases":{
        "Database type": ["Database type","Database Type","DB Type"],
        "Deployment Size": ["Deployment Size","Deployment size"],
        "CPU Clock Speed": ["CPU Clock Speed","CPU Clock Speed (GHz)","CPU Clock Speed (Ghz)"],
        "Number of Cores": ["Number of Cores","Number Of Cores","# of Cores","Cores"],
        "Memory Gb": ["Memory Gb","Memory GB","Memory (GB)"],
        "Free Disk Space": ["Free Disk Space","Free Disk Space (GB)","Free Disk Space (Gb)","FreeDiskSpace"],
        "Required CPU Clock Speed(Per Core)": [
            "Required CPU Clock Speed(Per Core)","Required CPU Clock Speed (Per Core)",
            "Required CPU Clock Speed per core","CPU Clock Speed Per Core"
        ],
        "Required Number Of Cores": [
            "Required Number Of Cores","Required Number of Cores","Required # of Cores","Required Cores"
        ],
        "Required Memory Gb": ["Required Memory Gb","Required Memory GB","Required Memory (GB)","Required Memory"],
        "Reserved CPU Clock Speed": [
            "Reserved CPU Clock Speed","Reserved CPU Clock Speed (GHz)","Reserved CPU Clock Speed (Ghz)"]
        ,
        "Required Reserved Number of Cores": [
            "Required Reserved Number of Cores","Required Reserved # of Cores"
        ],
        "Reserved Memory": [
            "Reserved Memory","Reserved Memory Gb","Reserved Memory GB","Reserved Memory (GB)"
        ],
        "Required Reserved Memory": [
            "Required Reserved Memory","Reserved Required Memory","Required Reserved Memory (GB)"
        ],
        "AM Node ID": ["AM Node ID","AM Node Id","AMNodeID","AM Node IP","AM Node Ip","AM Node Address"],
     }},

    # MobileView Version
    {"name":"System","display":"MobileView Version","parser":"find_label","labels":["MobileView Version"]},

    # Engine statistics & configurations (Cisco + AP Vendor)
    {
      "name":"Engine statistics and configurations",
      "display":"Engine statistics and configurations",
      "parser":"find_label",
      "labels":[
         "Engine Version",
         "Cisco Product",
         "Cisco Product Data",
         "AP Vendor",
         "High Availability",
         "Engine Type",
         "Aruba AirWave",
         "Sonitor integration"
      ],
      "label_aliases":{
        "Engine Version": ["engineVersion","EngineVersion","Engine-Version","Version"],
        "Cisco Product": [
            "ciscoProduct","CiscoProduct","CMX","Cisco CMX",
            "Cisco Connected Mobile Experiences","Cisco MSE","MSE",
            "CMX Product","CMX Version","Cisco CMX Version","Cisco CMX Product"
        ],
        "Cisco Product Data": [
            "Cisco Product Data","Cisco Data",
            "External Account ID","ExternalAccountID","ExternalAccountId",
            "Cisco Account","Cisco Account ID","Cisco External Account ID",
            "Account ID","CMX Account","CMX Account ID","CMX External Account ID"
        ],
        "AP Vendor": [
            "AP Vendor","APVendor","AP Vendor(s)","AP Vendors",
            "Wireless AP Vendor","Access Point Vendor","Access Points Vendor",
            "Wi-Fi AP Vendor","WiFi AP Vendor","Wireless Vendor"
        ],
        "High Availability": ["highAvailability","HA","High-Availability","High Availability Status"],
        "Engine Type": ["EngineType","engineType","Engine-Type","Type"],
        "Aruba AirWave": ["AirWave","ArubaAirWave","Aruba Air Wave","Aruba-AirWave"],
        "Sonitor integration": ["sonitorIntegration","Sonitor","SonitorConnector","Sonitor Integration:"]
      }
    },

    # NEW: Engine Web + Engine IP section

    {
        "name": "Engine statistics and configurations",
        "display": "Engine Statistics, IP Address and Maps",
        "parser": "engine_web_ip"
    },




    # Gateways (IP + Port extracted from 'gateway' URL) — no arrow symbol in output
    {"name":"Gateways","display":"Gateways Section / Gateway IPs","parser":"gateway_ips"},

    # Queues Sizes (HTTPPostChannel)
    {"name": ["Queues Sizes", "Queue Sizes", "QueuesSizes", "Queues size", "Queue size"],
     "display": "Queues Sizes Section / Does Integration Exist?",
     "parser": "queues_sizes_httppost"},

    # Installed Applications
    {"name":"Installed Applications",
     "display":"Installed Applications",
     "parser":"raw_details_flat"},

    # License
    {"name":"License","display":"License Section / List ALL MobileView Applications used","parser":"license","labels":None},

    # Analytics enabled (right after License)
    {"name":"License","display":"License Section / Is Database Analytics Enabled?","parser":"license_analytics_enabled","labels":None},

    # Database Metadata  🔹 includes databaseName
    {"name":["Database Connections","Database MetaData","Database Metadata","DatabaseMetaData","Database"],
     "display":"Database Metadata","parser":"db_meta",
     "labels":["userName","URL","databaseName","databaseProductVersion","driverName","databaseProductName"]},

    # JMS/JVM (example placeholder)
    {"name":["JMS - JVM Params","JMS Params","JVM Params","JMS","JVM"],
     "display":"JMS - JVM Params","parser":"find_label","labels":["os.name"]},

    # Node Heartbeat (raw)
    {"name":"Node Heartbeat","parser":"raw_details_flat"},

    # High Availability Node IDs (one per line)
    {"name":"Node Heartbeat","display":"Node IDs from Node Heartbeat","parser":"heartbeat_ips"},

    # Inner ZIP IPs (prints right under High Availability Node IDs)
    {"name":"Inner ZIP IPs","display":"Inner IP Addresses inside SystemReport Zip File","parser":"inner_zip_ips"},

    # Exciter Summary
    {"name":"Engine statistics and configurations","display":"Exciter Summary","parser":"exciter_gateways"},
]

# ---------- main ----------
def main():
    root = tk.Tk(); root.withdraw()

    # label = input("Please Enter Output FileName : ").strip() or "File1"

    # Step 1: OUTER zip
    messagebox.showinfo("Step 1", "Select the OUTER .zip file")
    outer_zip_path = filedialog.askopenfilename(
        title="Select OUTER ZIP",
        filetypes=[("Zip files", "*.zip"), ("All files", "*.*")]
    )
    if not outer_zip_path:
        return

    # Make the OUTER zip path visible to the inner-zip parser
    global _outer_zip_selected
    _outer_zip_selected = outer_zip_path

    # Step 2: pick INNER zip from outer
    with zipfile.ZipFile(outer_zip_path, "r") as outer_z:
        inner_zip_entries = [n for n in outer_z.namelist() if n.lower().endswith(".zip")]

        if inner_zip_entries:
            # --- Case 1: Systemreport zip (contains inner zips) ---
            inner_choice = _pick_from_list("Step 2 — Inner ZIP",
                                           inner_zip_entries,
                                           "Select the INNER .zip inside the OUTER zip:")
            if not inner_choice:
                return
            inner_bytes = outer_z.read(inner_choice)
            inner_zip = zipfile.ZipFile(io.BytesIO(inner_bytes), "r")

            html_inside = _select_report_in_inner_zip(inner_zip, target_filename="systemGeneralReport.html")
            if not html_inside:
                messagebox.showerror("Missing HTML", "Could not find 'systemGeneralReport.html' in the INNER zip.")
                return
            report_file = inner_zip.open(html_inside, "r")

        else:
            # --- Case 2: IP zip (no inner zips, but has systemGeneralReport.html directly) ---
            html_entries = [n for n in outer_z.namelist() if n.lower().endswith("systemgeneralreport.html")]
            if not html_entries:
                messagebox.showerror("Missing HTML", "Could not find 'systemGeneralReport.html' in the zip.")
                return
            html_inside = _pick_from_list("Step 2 — Report",
                                          html_entries,
                                          "Select the systemGeneralReport.html inside the zip:")
            if not html_inside:
                return
            report_file = outer_z.open(html_inside, "r")

    # Read HTML and parse
    html_bytes = report_file.read()
    soup = BeautifulSoup(html_bytes.decode("utf-8", errors="ignore"), "html.parser")

    # Prefer AM Node ID IP first
    am_ip = extract_am_node_ip(soup)

    # Fallback to inner ZIP IP if AM Node ID missing
    inner_ips = _list_ip_inner_zips(_outer_zip_selected)
    internal_ip = am_ip or (inner_ips[0] if inner_ips else "unknownIP")

    # Output base folder (user-selected)
    # output_dir_str = pick_output_dir(os.path.dirname(outer_zip_path))
    # Prompt for output name JUST BEFORE selecting output folder

    label = simpledialog.askstring(
        title="Output Name",
        prompt="Enter Output File Name:"
    )

    if not label:
        label = "File1"



    # Output base folder (user-selected)
    output_dir_str = pick_output_dir(os.path.dirname(outer_zip_path))

    
    if not output_dir_str:
        print("No folder selected. Exiting.")
        return

    base_out_dir = Path(output_dir_str).resolve()

    # Sanitize user input for folder + file name
    safe_label = re.sub(r'[<>:"/\\|?*]+', "_", label)

    # Timestamp (prevents overwrite)
    ts_file = datetime.now().strftime("%m-%d-%Y_%I-%M_%p")


    # Create NEW subfolder named after user input
    out_dir = base_out_dir / safe_label
    out_dir.mkdir(parents=True, exist_ok=True)

    # Final output file path
    out_path = out_dir / f"{safe_label}_{ts_file}.html"

    
    

    # Build sections
    sections_output = []
    for cfg in SECTION_CONFIG:
        if cfg.get("enabled") is False: 
            continue
        source_name  = cfg.get("source", cfg["name"])
        display_name = cfg.get("display", cfg["name"] if isinstance(cfg["name"], str) else (cfg.get("display") or ""))
        parser       = cfg["parser"]
        labels       = cfg.get("labels")

        if parser == "spans":
            lines = parse_spans(soup, source_name, labels or [])
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "table":
            lines = parse_table_kv(soup, source_name, labels or [])
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "license":
            lines = parse_license(soup)
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "license_analytics_enabled":
            lines = parse_license_analytics_enabled(soup)
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "raw_details_flat":
            raw_html = parse_raw_details_flat(soup, source_name)
            sections_output.append({"title": display_name, "kind": "raw", "html": raw_html})

        elif parser == "find_label":
            lines = parse_find_label(soup, source_name, labels, label_aliases=cfg.get("label_aliases"))
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "db_meta":
            lines = parse_db_meta(soup, section_name=source_name, labels=labels or [])
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "exciter_gateways":
            lines = parse_exciter_gateways(soup, section_name=source_name)
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "gateway_ips":
            lines = parse_gateway_ips(soup, source_name)
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "engine_web_ip":
            lines = parse_engine_web_ip(soup)
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "heartbeat_ips":
            lines = parse_heartbeat_ips(soup, source_name)
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "queues_sizes_httppost":
            lines = parse_queues_sizes_httppost(soup, section_name=source_name)
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        elif parser == "inner_zip_ips":
            lines = parse_inner_zip_ips(soup, source_name)
            sections_output.append({"title": display_name, "kind": "lines", "lines": lines})

        else:
            sections_output.append({"title": display_name, "kind": "lines", "lines": []})

    # --- FINAL PATCH: if userName still N/A, try regex fallback ---
    try:
        m = re.search(r'\buser\s*name\s*[:=]\s*([A-Za-z0-9_\\.-]+)', soup.get_text(" ", strip=True), re.I)
        if m:
            u_fallback = m.group(1).strip()
            for sec in sections_output:
                if sec.get("title") == "Database Metadata" and sec.get("kind") == "lines":
                    for i, line in enumerate(sec["lines"]):
                        if line.lower().startswith("username:") or line.lower().startswith("username:".lower()):
                            sec["lines"][i] = f"userName: {u_fallback}"
                            break
    except Exception:
        pass

    # --- Exciter Summary: split into per-engine sections ---
    new_sections = []
    for sec in sections_output:
        if sec.get("title") == "Exciter Summary" and sec.get("kind") == "lines":
            current_title = None
            current_items = []
            produced = False

            def flush():
                nonlocal produced
                if current_title:
                    if current_items:
                        lines_out = current_items[:]
                    else:
                        lines_out = ["No Exciters Present"]
                    new_sections.append({
                        "title": current_title,
                        "kind": "lines",
                        "lines": lines_out
                    })
                    produced = True

            for line in sec["lines"]:
                t = line.strip()
                if not t:
                    continue 

                if re.match(r'^\s*gateway\b', t, re.I):
                    flush()
                    current_title = t.strip()
                    current_items = []
                    continue

                if t.lower().startswith("ip address:"):
                    continue

                m_simple = re.match(r'^(?P<label>EX[0-9A-Za-z/]+)\s*:\s*(?P<num>-?\d+)\s*$', t)
                if m_simple:
                    num = int(m_simple.group("num"))
                    if num > 0:
                        current_items.append(f"{m_simple.group('label')}: {num}")
                    continue

                m_ex = re.match(r'^(?P<ex>EX[0-9A-Za-z/]+)\s*:\s*(?P<body>.+)$', t)
                if m_ex:
                    ex = m_ex.group("ex").strip()
                    body = m_ex.group("body")
                    parts = [p.strip() for p in body.split(",") if p.strip()]
                    for p in parts:
                        if ":" not in p: 
                            continue
                        k, v = p.split(":", 1)
                        k = k.strip()
                        v = v.strip()
                        if k.lower() == "total":
                            continue
                        if re.match(r'^[1-9]\d*$', v):
                            current_items.append(f"{ex}: {k}: {v}")
                            break
                    continue

                m_rollup = re.match(r'^(Unknown Type Devices)\s*:\s*(?P<body>.+)$', t)
                if m_rollup:
                    body = m_rollup.group("body")
                    parts = [p.strip() for p in body.split(",") if p.strip()]
                    for p in parts:
                        if ":" not in p:
                            continue
                        k, v = p.split(":", 1)
                        k = k.strip()
                        v = v.strip()
                        if k.lower() == "total":
                            continue
                        if re.match(r'^[1-9]\d*$', v):
                            current_items.append(f"{k}: {v}")
                    continue

            flush()
            if not produced:
                new_sections.append(sec)
        else:
            new_sections.append(sec)

    sections_output = new_sections

    # Render and write
    html_out = _render_html(label, sections_output, internal_ip, output_path=str(out_path))

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html_out)
    print(f"✅ Output written to {out_path}")

    # --- Automatically open output HTML in default browser ---
    import time, webbrowser

    time.sleep(0.3)

    try:
        # Most reliable on Windows
        os.startfile(out_path)
    except Exception:
        # Fallback if os.startfile fails
        webbrowser.open(f"file:///{out_path}")

if __name__ == "__main__":
    main()
