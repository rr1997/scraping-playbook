#!/usr/bin/env python3
"""Find, check and de-duplicate contact details in scraped text, keeping the exact line each one came from.

  # emails and phone numbers from pages or email bodies (JSON/JSONL with a text field)
  python3 contacts.py extract pages.jsonl --text-field text --links-field links --id-field url \
      --own me@example.com --own "+91 90000 00000" --out contacts.json [--csv contacts.csv]

  # does each domain accept mail? (dig MX, falling back to A; cached)
  python3 contacts.py mx --from contacts.json            or     python3 contacts.py mx acme.in example.com

  # one row per company: same website domain, else same company email domain, else same name
  python3 contacts.py dedupe prospects.csv --out prospects_dedup.csv

Rules that came from real runs:
- A phone number is kept only if its line does not look like a meeting dial-in, an ID, a date or a price, and it
  is not one of your own numbers (--own). Every kept number carries its source line so a person can check it.
- no-reply and notification addresses are dropped unless --keep-automated; role mailboxes (careers@, hr@, info@)
  are kept but flagged "role", and --drop careers,hr,accounts removes the ones you do not want.
- Free-mail and directory domains (gmail.com, linkedin.com, justdial.com...) never identify a company.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                   r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,24}(?![\w-])")
PHONE = re.compile(r"(?<![\w+])(\+?\d[\d \t().\-]{7,19}\d)(?![\w])")
AUTOMATED = re.compile(r"^(?:no-?reply|do-?not-?reply|donotreply|mailer-daemon|postmaster|bounce[s]?|notifications?|"
                       r"alerts?|news(?:letter)?|digest|updates?|auto-?confirm|calendar-notification)\b", re.I)
ROLE = {"careers", "career", "jobs", "job", "hr", "hrd", "recruitment", "recruiting", "talent", "accounts", "account",
        "billing", "invoice", "invoices", "payroll", "info", "sales", "support", "admin", "office", "contact",
        "hello", "enquiry", "enquiries", "inquiry", "marketing", "help", "team", "mail", "export", "exports",
        "import", "imports", "operations", "ops", "docs", "documentation"}
JUNK_DOMAIN = re.compile(r"(?:example\.(?:com|org|net)|sentry\.io|wixpress\.com|domain\.com|email\.com|"
                         r"yourdomain|test\.com)$", re.I)
FILE_TAIL = re.compile(r"\.(?:png|jpe?g|gif|webp|svg|bmp|ico|css|js)$", re.I)
FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "ymail.com", "outlook.com",
             "outlook.in", "hotmail.com", "live.com", "msn.com", "rediffmail.com", "rediff.com", "icloud.com",
             "me.com", "aol.com", "protonmail.com", "proton.me", "zoho.com", "zohomail.in", "gmx.com", "mail.com",
             "yandex.com"}
DIRECTORIES = {"linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com",
               "justdial.com", "indiamart.com", "tradeindia.com", "naukri.com", "google.com", "goo.gl",
               "sites.google.com", "wa.me", "whatsapp.com", "blogspot.com", "wordpress.com", "wixsite.com",
               "crunchbase.com", "zaubacorp.com", "tofler.in", "glassdoor.com", "ambitionbox.com", "bit.ly"}
NOT_A_PHONE_LINE = re.compile(r"meeting|conference|dial[- ]?in|passcode|\bpin\b|zoom|teams|webex|bridge|access code|"
                              r"participant|join by phone|one tap|meet\.google", re.I)
ID_BEFORE = re.compile(r"(?:\b(?:id|ref|req|requisition|job|order|invoice|ticket|application|candidate|employee|"
                       r"account|a/c|gst(?:in)?|pan|cin|iec|awb|b/?l|container|booking|transaction|txn|otp|code)"
                       r"\b\.?\s*(?:no\.?|number|num|#)?\s*[:#-]?\s*)$", re.I)
PRICE_BEFORE = re.compile(r"(?:₹|\$|€|£|\brs\.?|\binr|\busd|\beur)\s*$", re.I)
DATE_LIKE = re.compile(r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}$")


def line_of(text, start, end):
    a = text.rfind("\n", 0, start) + 1
    b = text.find("\n", end)
    return text[a: b if b != -1 else len(text)].strip()[:300]


def registrable(domain):
    """acme.co.in from mail.acme.co.in (good enough for company matching)."""
    parts = domain.lower().strip(".").split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "net", "org", "gov", "ac", "edu", "firm", "gen", "ind"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def domain_of(url_or_email):
    """The company domain behind a website or email, or "" for free mail, directories and non-domains."""
    s = (url_or_email or "").strip().lower()
    if not s or s in ("not found", "n/a", "-", "none"):
        return ""
    if "@" in s and "/" not in s:
        d = s.rsplit("@", 1)[1]
    else:
        d = urlsplit(s if "//" in s else "//" + s).netloc.split(":")[0]
    d = d.removeprefix("www.")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d):
        return ""
    reg = registrable(d)
    return "" if reg in FREE_MAIL or reg in DIRECTORIES or d in FREE_MAIL or d in DIRECTORIES else reg


def digits_of(own):
    return {re.sub(r"\D", "", o)[-10:] for o in own if sum(ch.isdigit() for ch in o) >= 7}


def find_emails(text, own=(), keep_automated=False, drop=()):
    out, seen = [], set()
    own = {o.lower() for o in own if "@" in o}
    for m in EMAIL.finditer(text or ""):
        e = m.group(0).strip(".").lower()
        local, _, dom = e.partition("@")
        if e in seen or e in own or FILE_TAIL.search(e) or JUNK_DOMAIN.search(dom):
            continue
        if not keep_automated and AUTOMATED.search(local):
            continue
        base = re.split(r"[._+-]", local)[0]
        if base in drop or local in drop:
            continue
        seen.add(e)
        out.append({"email": e, "role": local in ROLE or base in ROLE, "line": line_of(text, m.start(), m.end())})
    return out


def find_phones(text, own=(), country=None):
    out, seen = [], set()
    mine = digits_of(own)
    for m in PHONE.finditer(text or ""):
        raw = m.group(1).strip()
        digits = re.sub(r"\D", "", raw)
        line = line_of(text, m.start(), m.end())
        before = text[max(0, m.start() - 40): m.start()]
        if not 10 <= len(digits) <= 13 or DATE_LIKE.match(raw) or NOT_A_PHONE_LINE.search(line):
            continue
        if ID_BEFORE.search(before) or PRICE_BEFORE.search(before):
            continue
        if len(set(digits[-10:])) <= 2 or digits[-10:] in "01234567890123456789" or digits[-10:] in mine:
            continue
        if re.search(r"\d{2}:\d{2}", raw):
            continue
        if raw.startswith("+"):
            phone = "+" + digits
        elif country and len(digits) == 10:
            phone = f"+{country}{digits}"
        elif country and len(digits) == 11 and digits.startswith("0"):
            phone = f"+{country}{digits[1:]}"
        elif country and len(digits) == 12 and digits.startswith(country):
            phone = "+" + digits
        else:
            phone = digits
        if phone in seen:
            continue
        seen.add(phone)
        out.append({"phone": phone, "raw": raw, "line": line})
    return out


def load_any(path):
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".csv":
        return list(csv.DictReader(text.splitlines()))
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else [data]
    except ValueError:
        return [json.loads(ln) for ln in text.splitlines() if ln.strip()]


def cmd_extract(a):
    rows = load_any(a.input)
    drop = {d.strip().lower() for d in (a.drop or "").split(",") if d.strip()}
    results, flat = [], []
    for i, r in enumerate(rows):
        texts = [str(r.get(f) or "") for f in a.text_field]
        for lk in (r.get(a.links_field) or []) if a.links_field else []:
            href = lk.get("href", "") if isinstance(lk, dict) else str(lk)
            if href.startswith(("mailto:", "tel:")):
                texts.append(f"{href.split(':', 1)[1].split('?')[0]}   (from link {href[:80]})")
        text = "\n".join(texts)
        src = r.get(a.id_field) if a.id_field else i
        emails = find_emails(text, a.own, a.keep_automated, drop)
        phones = find_phones(text, a.own, a.country)
        if emails or phones:
            results.append({"source": src, "emails": emails, "phones": phones,
                            "domains": sorted({d for d in (domain_of(e["email"]) for e in emails) if d})})
            flat += [{"source": src, "kind": "email", "value": e["email"], "role": e["role"], "line": e["line"]}
                     for e in emails]
            flat += [{"source": src, "kind": "phone", "value": p["phone"], "role": "", "line": p["line"]}
                     for p in phones]
    Path(a.out).write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["source", "kind", "value", "role", "line"])
            w.writeheader()
            w.writerows(flat)
    print(json.dumps({"inputs": len(rows), "with_contacts": len(results),
                      "emails": sum(len(r["emails"]) for r in results),
                      "phones": sum(len(r["phones"]) for r in results), "out": a.out}))
    return 0


def mx_status(domain, cache):
    if domain in cache:
        return cache[domain]
    status = "none"
    if shutil.which("dig"):
        for rtype, label in (("MX", "mx"), ("A", "a")):
            try:
                r = subprocess.run(["dig", "+short", "+time=5", "+tries=2", rtype, domain], capture_output=True,
                                   text=True, timeout=20)
            except subprocess.TimeoutExpired:
                continue
            if any(ln.strip() and not ln.startswith(";") for ln in r.stdout.splitlines()):
                status = label
                break
    else:
        try:
            socket.gethostbyname(domain)
            status = "a"
        except OSError:
            pass
    cache[domain] = status
    return status


def cmd_mx(a):
    domains = list(a.domains)
    if a.from_file:
        for r in load_any(a.from_file):
            domains += r.get("domains") or []
            domains += [domain_of(e["email"]) for e in r.get("emails") or []]
            for f in ("website", "email", "domain"):
                if r.get(f):
                    domains.append(domain_of(r[f]))
    domains = sorted({d for d in domains if d})
    cache_path = Path(a.cache)
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    res = {d: mx_status(d, cache) for d in domains}
    cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True))
    print(json.dumps(res, indent=1))
    bad = [d for d, s in res.items() if s == "none"]
    if bad:
        print(f"{len(bad)} domain(s) do not accept mail: {', '.join(bad[:20])}", file=sys.stderr)
    return 0


def norm_name(name):
    n = re.sub(r"\b(pvt|private|ltd|limited|llp|inc|co|company|india|the|and|&)\b\.?", " ", (name or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def cmd_dedupe(a):
    rows = load_any(a.input)
    if not rows:
        print("no rows", file=sys.stderr)
        return 1
    cols = list(rows[0].keys())
    merged, order, emails = {}, [], {}
    for r in rows:
        key = domain_of(r.get(a.website_col, "")) or domain_of(r.get(a.email_col, "")) or \
            ("name:" + norm_name(r.get(a.name_col, "")) if norm_name(r.get(a.name_col, "")) else None)
        if not key:
            key = f"row:{len(order)}"
        if key not in merged:
            merged[key] = dict(r)
            order.append(key)
            emails[key] = []
        else:
            for c in cols:
                if not str(merged[key].get(c) or "").strip() and str(r.get(c) or "").strip():
                    merged[key][c] = r[c]
        for e in EMAIL.findall(str(r.get(a.email_col) or "")):
            if e.lower() not in emails[key]:
                emails[key].append(e.lower())
    out_cols = cols + (["email_all"] if "email_all" not in cols else []) + ["dedupe_key"]
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=out_cols, extrasaction="ignore")
        w.writeheader()
        for k in order:
            w.writerow({**merged[k], "email_all": "; ".join(emails[k]), "dedupe_key": k})
    print(json.dumps({"rows_in": len(rows), "rows_out": len(order), "merged": len(rows) - len(order), "out": a.out}))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("extract", help="emails and phone numbers, each with its source line")
    p.add_argument("input", help="JSON, JSONL or CSV")
    p.add_argument("--text-field", action="append", default=None, help="field(s) holding text (default text)")
    p.add_argument("--links-field", help="field holding links ({href} objects or strings) for mailto:/tel:")
    p.add_argument("--id-field", help="field identifying the source (url, thread id...)")
    p.add_argument("--own", action="append", default=[], help="your own email or phone: never reported")
    p.add_argument("--drop", help="comma-separated mailbox names to drop, e.g. careers,hr,accounts")
    p.add_argument("--keep-automated", action="store_true", help="keep no-reply/notification addresses")
    p.add_argument("--country", help="calling code for 10-digit national numbers, e.g. 91")
    p.add_argument("--out", default="contacts.json")
    p.add_argument("--csv", help="also write one row per contact with its source line")
    p.set_defaults(func=cmd_extract)
    p = sub.add_parser("mx", help="check that domains accept mail (MX, else A record)")
    p.add_argument("domains", nargs="*")
    p.add_argument("--from", dest="from_file", help="contacts.json / CSV / JSON with emails or websites")
    p.add_argument("--cache", default=".mx-cache.json")
    p.set_defaults(func=cmd_mx)
    p = sub.add_parser("dedupe", help="one row per company in a CSV")
    p.add_argument("input")
    p.add_argument("--out", required=True)
    p.add_argument("--name-col", default="company")
    p.add_argument("--website-col", default="website")
    p.add_argument("--email-col", default="email")
    p.set_defaults(func=cmd_dedupe)
    a = ap.parse_args(argv)
    if getattr(a, "text_field", 1) is None:
        a.text_field = ["text"]
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
