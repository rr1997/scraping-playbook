#!/usr/bin/env python3
"""Build Gmail search queries that find your threads with given companies (recruiting by default), ready for
browser/gmail_search.js. Each key is one search; long domain and name lists are split so each query stays short.

  python3 gmail_queries.py --company Google=google.com,deepmind.com --company Amazon=amazon.com,amazon.jobs \
      --after 2024/01/01 --out queries.json
  python3 gmail_queries.py --preset faang --preset india-tech --topic recruiting --out queries.json
  python3 gmail_queries.py --company Acme=acme.in --keywords '"purchase order" invoice' --no-names

Query kinds (keys): dom_N   mail from or to the company domains with the topic words
                    names_N  the company names with recruiter words, not from job boards (catches agencies)
                    ats      the company names in mail from hiring systems (Greenhouse, Lever, Workday...)
                    sent     what you sent that names the companies
                    linkedin LinkedIn message notifications that name the companies
Gmail syntax used: {a b} means a OR b, from:(x OR y), "exact phrase", -category:promotions, after:/before:.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PRESETS = {
    "faang": {"Google": ["google.com", "deepmind.com"], "Meta": ["meta.com", "fb.com", "metacareers.com"],
              "Amazon": ["amazon.com", "amazon.jobs", "amazon.in", "aws.com"], "Apple": ["apple.com"],
              "Netflix": ["netflix.com"], "Microsoft": ["microsoft.com"]},
    "bigtech": {"NVIDIA": ["nvidia.com"], "Uber": ["uber.com"], "Adobe": ["adobe.com"],
                "Salesforce": ["salesforce.com"], "Oracle": ["oracle.com"], "Atlassian": ["atlassian.com"],
                "LinkedIn": ["linkedin.com"], "Qualcomm": ["qualcomm.com"], "Intel": ["intel.com"],
                "Stripe": ["stripe.com"], "Airbnb": ["airbnb.com"], "Databricks": ["databricks.com"],
                "OpenAI": ["openai.com"], "Anthropic": ["anthropic.com"]},
    "finance": {"Goldman Sachs": ["gs.com", "goldmansachs.com"], "JPMorgan": ["jpmorgan.com", "jpmchase.com"],
                "Morgan Stanley": ["morganstanley.com"], "Tower Research": ["tower-research.com"],
                "Jane Street": ["janestreet.com"], "Citadel": ["citadel.com", "citadelsecurities.com"],
                "DE Shaw": ["deshaw.com"], "Optiver": ["optiver.com"]},
    "india-tech": {"PhonePe": ["phonepe.com"], "Flipkart": ["flipkart.com"], "Swiggy": ["swiggy.in", "swiggy.com"],
                   "Zomato": ["zomato.com", "eternal.com"], "Razorpay": ["razorpay.com"], "Paytm": ["paytm.com"],
                   "CRED": ["cred.club"], "Meesho": ["meesho.com"], "Zepto": ["zeptonow.com"],
                   "Myntra": ["myntra.com"], "Groww": ["groww.in"], "Zerodha": ["zerodha.com"]},
}
TOPICS = {
    "recruiting": ('recruiter recruiters recruiting recruitment "talent acquisition" "talent partner" sourcer '
                   'interview interviews interviewing candidate candidacy "your application" "application status" '
                   '"job application" "applied for" "thank you for applying" "thanks for applying" "your interest in" '
                   '"phone screen" "technical screen" onsite "on-site" "hiring manager" "hiring team" "offer letter" '
                   '"job offer" "coding challenge" "online assessment" "coding assessment" "job description" CTC '
                   '"notice period" "your resume" "your CV" "opportunity at" "role at" "position at" referral'),
    "interview": ('"phone screen" "technical screen" "interview loop" "virtual onsite" onsite "interview invitation" '
                  '"interview schedule" "schedule your interview" "interview confirmation" "interview availability" '
                  '"coding assessment" "online assessment" "hiring manager" "your candidacy"'),
}
RECRUITER_WORDS = ('recruiter "talent acquisition" "talent partner" sourcer "phone screen" "technical screen" '
                   '"interview loop" "interview invitation" "interview schedule" "hiring manager" "your application" '
                   '"your candidacy" "job opportunity"')
JOB_BOARDS = ("linkedin.com naukri.com indeed.com glassdoor.com instahyre.com iimjobs.com hirist.tech foundit.in "
              "shine.com wellfound.com cutshort.io ziprecruiter.com dice.com timesjobs.com apna.co unstop.com").split()
ATS = ("greenhouse.io greenhouse-mail.io lever.co myworkday.com workday.com ashbyhq.com smartrecruiters.com icims.com "
       "eightfold.ai gem.com goodtime.io hirevue.com hackerrank.com hackerrankforwork.com codesignal.com "
       "hackerearth.com mettl.com codility.com karat.com modernloop.io avature.net successfactors.com taleo.net "
       "darwinbox.in keka.com zohorecruit.com workablemail.com jobvite.com phenompeople.com beamery.com "
       "calendly.com").split()
LINKEDIN_SENDERS = ["inmail-hit-reply@linkedin.com", "hit-reply@linkedin.com", "messages-noreply@linkedin.com",
                    "messaging-digest-noreply@linkedin.com"]


def any_of(xs):
    return "(" + " OR ".join(xs) + ")"


def quoted(name):
    return f'"{name}"' if " " in name else name


def chunks(xs, n):
    return [xs[i:i + n] for i in range(0, len(xs), n)] or [[]]


def build(companies, words, after=None, before=None, exclude=(), names=True, chunk=15, name_chunk=25):
    dates = " ".join(x for x in (f"after:{after}" if after else "", f"before:{before}" if before else "") if x)
    excl = f"-from:{any_of(list(exclude))}" if exclude else ""
    tail = " ".join(x for x in (dates, excl) if x)
    domains = [d for ds in companies.values() for d in ds]
    q = {}
    for i, part in enumerate(chunks(domains, chunk), 1):
        if part:
            q[f"dom_{i}"] = f"(from:{any_of(part)} OR to:{any_of(part)}) {{{words}}} -category:promotions {tail}".strip()
    if names and companies:
        all_names = [quoted(n) for n in companies]
        for i, part in enumerate(chunks(all_names, name_chunk), 1):
            q[f"names_{i}"] = (f"{{{' '.join(part)}}} {{{RECRUITER_WORDS}}} -from:{any_of(JOB_BOARDS)} "
                               f"-category:promotions {tail}").strip()
        joined = "{" + " ".join(all_names) + "}"
        q["ats"] = f"from:{any_of(ATS)} {joined} {{{words}}} {tail}".strip()
        q["sent"] = f"in:sent {joined} {{{words}}} {dates}".strip()
        q["linkedin"] = f"from:{any_of(LINKEDIN_SENDERS)} {joined} {dates}".strip()
    return q


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--company", action="append", default=[], help="Name=domain1,domain2 (repeatable)")
    ap.add_argument("--preset", action="append", default=[], choices=sorted(PRESETS), help="add a company group")
    ap.add_argument("--topic", default="recruiting", choices=sorted(TOPICS), help="topic words (default recruiting)")
    ap.add_argument("--keywords", help="your own topic words instead of --topic (Gmail syntax, ORed)")
    ap.add_argument("--after", help="YYYY/MM/DD")
    ap.add_argument("--before", help="YYYY/MM/DD")
    ap.add_argument("--exclude-from", default="", help="comma-separated senders to leave out (newsletters...)")
    ap.add_argument("--no-names", action="store_true", help="only the domain queries")
    ap.add_argument("--chunk", type=int, default=15, help="domains per query (default 15)")
    ap.add_argument("--out", help="write JSON here (default: stdout)")
    a = ap.parse_args(argv)
    companies = {}
    for p in a.preset:
        companies.update(PRESETS[p])
    for spec in a.company:
        if "=" not in spec:
            ap.error(f"--company {spec!r} must look like Name=domain.com[,other.com]")
        name, doms = spec.split("=", 1)
        companies[name.strip()] = [d.strip().lower() for d in doms.split(",") if d.strip()]
    if not companies:
        ap.error("give --company or --preset")
    words = a.keywords or TOPICS[a.topic]
    exclude = [x.strip() for x in a.exclude_from.split(",") if x.strip()]
    q = build(companies, words, a.after, a.before, exclude, not a.no_names, a.chunk)
    text = json.dumps(q, indent=1)
    if a.out:
        Path(a.out).write_text(text)
    else:
        print(text)
    print(f"{len(q)} queries for {len(companies)} companies; longest {max(len(v) for v in q.values())} chars",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
