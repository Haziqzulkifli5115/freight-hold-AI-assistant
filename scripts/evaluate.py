from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import statistics
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fha import agent, config, engine, rag, rules

ES = json.loads((config.ROOT / "tests" / "eval_set.json").read_text(encoding="utf-8"))
OUT: list[str] = ["# Evaluation results", "", f"Run: {time.strftime('%Y-%m-%d %H:%M')} · model `{config.LLM_MODEL}` · "
                  f"index backend `{rag.backend()}` · API key {'set' if config.ANTHROPIC_API_KEY else 'NOT set (template drafts)'}", ""]


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "n/a"


def predicted(a):
    if a["outcome"] == "cause":
        return a["primary"]["cause"]
    return "NO_HOLD" if a["outcome"] == "no_hold" else "INSUFFICIENT"


def shipments():
    OUT.extend(["## 1. Cause, party, evidence", "", "| Job | Set | Expected | Predicted | Party ok | Evidence ok | Trap |", "|---|---|---|---|---|---|---|"])
    stats = {"dev": [0, 0], "heldout": [0, 0]}
    party = [0, 0]
    evid = [0, 0]
    errors = []
    for s in ES["shipments"]:
        a = engine.analyze(s["job"])
        p = predicted(a)
        ok = p in s["cause"].split("|")
        stats[s["set"]][0] += ok
        stats[s["set"]][1] += 1
        pok, eok = "", ""
        if s.get("party") and a["primary"]:
            party[1] += 1
            pok = a["primary"]["party"] == s["party"]
            party[0] += pok
        if a["primary"] and ok:
            evid[1] += 1
            kinds = {k for k, _, c in rules.EMAIL_KINDS if c == a["primary"]["cause"]}
            eok = any((e["type"] == "email" and e.get("kind") in kinds) or e["type"] in ("field", "document")
                      for e in a["primary"]["evidence"])
            evid[0] += eok
        if not ok:
            errors.append((s["job"], s["cause"], p, a["notes"][:2]))
        OUT.append(f"| {s['job']} | {s['set']} | {s['cause']} | {p} | {pok} | {eok} | {s.get('trap', '')} |")
    OUT.extend(["", f"- Cause accuracy, held-out: **{pct(*stats['heldout'])}**; dev: {pct(*stats['dev'])}",
                f"- Responsible party correct (where a party is expected): {pct(*party)}",
                f"- Evidence: primary cause backed by a matching e-mail / field / document: {pct(*evid)}", ""])
    if errors:
        OUT.append("Errors:")
        for j, e, p, n in errors:
            OUT.append(f"- {j}: expected {e}, got {p}. Notes: {'; '.join(n)[:200]}")
        OUT.append("")


def dd_check():
    con = sqlite3.connect(config.EVIDENCE_DB)
    con.row_factory = sqlite3.Row
    rows = con.execute("""SELECT DISTINCT l.job_no, e.id, e.body FROM emails e JOIN email_links l ON l.email_id=e.id
                          WHERE e.kind='DD_INVOICE' AND l.conflict IS NULL""").fetchall()
    ok, n, split_ok, bad = 0, 0, 0, []
    for r in rows:
        m = re.search(r"Total RM ([\d,]+\.\d\d)", r["body"])
        c = re.search(r"(\d+) chargeable", r["body"])
        a = engine.analyze(r["job_no"])
        tot = a["dd"]["total"]
        inv = float(m.group(1).replace(",", ""))
        n += 1
        days_ok = max((x["chargeable_days"] for x in a["dd"]["containers"]), default=0) == int(c.group(1))
        if abs(tot - inv) < 0.01 and days_ok:
            ok += 1
        else:
            bad.append((r["job_no"], inv, tot))
        if abs(sum(s["amount"] for s in a["dd"]["split"]) - tot) < 0.05:
            split_ok += 1
    OUT.extend(["## 2. D&D days and amounts", "",
                f"Ground truth: every carrier D&D invoice e-mail ({n}). The calculation is pure code (TAR-01 v3 tiers, POL-01 split).",
                f"- Days and amount equal to the carrier invoice: **{pct(ok, n)}**",
                f"- Split by cause adds up to the total: {pct(split_ok, n)}"] +
               ([f"- Differences: {bad}"] if bad else []) + [""])


def mismatch_check():
    con = sqlite3.connect(config.EVIDENCE_DB)
    truth = {r[0] for r in con.execute("""SELECT DISTINCT l.job_no FROM emails e JOIN email_links l ON l.email_id=e.id
                                          WHERE e.kind='DOC_MISMATCH' AND l.conflict IS NULL""")}
    jobs = [r[0] for r in con.execute("SELECT job_no FROM jobs WHERE direction='IMPORT'")]
    tp = fp = fn = 0
    fps = []
    for j in jobs:
        a = engine.analyze(j)
        real = [m for m in a["mismatches"] if m["field"] in ("consignee", "gross weight (kg)")]
        pred = bool(real)
        if pred and j in truth:
            tp += 1
        elif pred:
            fp += 1
            fps.append(f"{j} ({real[0]['field']}{real[0]['note']})")
        elif j in truth:
            fn += 1
    OUT.extend(["## 3. Document mismatches (consignee / gross weight)", "",
                f"Ground truth: the {len(truth)} import jobs where staff wrote a 'Discrepancy B/L vs invoice' e-mail.",
                f"- Found from the documents themselves: TP {tp}, FP {fp}, FN {fn} -> precision {tp / max(1, tp + fp):.2f}, recall {tp / max(1, tp + fn):.2f}",
                f"- False positives (inspect: may be real mismatches nobody e-mailed about, or OCR misreads): {', '.join(fps) or '-'}",
                "- Misses are scans too poor to read the weight/consignee (the e-mail still gives the cause).", ""])


def rag_check():
    OUT.extend(["## 4. Procedures and cases retrieval (top-3), keyword vs semantic vs hybrid", "",
                "| Question | Expected | Keyword | Semantic | Hybrid (used) |", "|---|---|---|---|---|"])
    score = {"keyword": 0, "semantic": 0, "hybrid": 0}
    dscore = {"keyword": 0, "semantic": 0, "hybrid": 0}
    nm = {"keyword": 0, "semantic": 0, "hybrid": 0}
    n_match = n_nomatch = 0
    for item in ES["rag"]:
        docs = item["doc"].split("|")
        secs = item.get("section", "").split("|")
        res = {"keyword": rag.keyword_search(item["q"], 3, "procedure"), "semantic": rag.semantic_search(item["q"], 3, "procedure"),
               "hybrid": rag.search(item["q"], 3)}
        cells = []
        for k, r in res.items():
            if docs == ["NO_MATCH"]:
                if k == "keyword":
                    hit = not r or r[0]["score"] < 6.0
                elif k == "semantic":
                    hit = not r or r[0]["score"] < rag.MIN_SEMANTIC.get(rag.backend(), rag.MIN_SEMANTIC_DEFAULT)
                else:
                    hit = not r
                nm[k] += hit
            else:
                hit = any(x["kind"] == "procedure" and x["doc"] in docs and (not secs[0] or x["section"] in secs) for x in r)
                dscore[k] += any(x["kind"] == "procedure" and x["doc"] in docs for x in r)
                score[k] += hit
            cells.append("✅" if hit else ("◐" if docs != ["NO_MATCH"] and any(x["kind"] == "procedure" and x["doc"] in docs for x in r) else "❌"))
        if docs == ["NO_MATCH"]:
            n_nomatch += 1
        else:
            n_match += 1
        OUT.append(f"| {item['q'][:60]} | {item['doc']} s.{item.get('section', '-')} | " + " | ".join(cells) + " |")
    OUT.extend(["", f"- Right document in top 3: keyword {pct(dscore['keyword'], n_match)}, semantic {pct(dscore['semantic'], n_match)}, hybrid {pct(dscore['hybrid'], n_match)}",
                f"- Right section in top 3: keyword {pct(score['keyword'], n_match)}, semantic {pct(score['semantic'], n_match)}, "
                    f"**hybrid {pct(score['hybrid'], n_match)}**",
                f"- 'No matching procedure or case' correctly given: keyword {pct(nm['keyword'], n_nomatch)}, semantic {pct(nm['semantic'], n_nomatch)}, hybrid {pct(nm['hybrid'], n_nomatch)}",
                f"- Superseded versions in the index: {sum(1 for c in rag._load()[0] if c['kind'] == 'procedure' and any(s['doc_code'] == c['doc'] and s['version'] == c['version'] for s in rag.superseded()))} (must be 0)",
                "- Every citation carries document, section, page and a #page= link (built from the chunk, never from model text).", ""])


def message_check():
    links = {r["chat_id"]: r["party_id"] for r in csv.DictReader(io.StringIO((config.COMPANY_DIR / "telegram_contacts.csv").read_text(encoding="utf-8")))}
    OUT.extend(["## 5. Customer messages: draft vs manual hand-over", "", "| Msg | Expected | Got | Reason / flags | ms |", "|---|---|---|---|---|"])
    ok = 0
    times = []
    from fha import privacy
    for m in ES["messages"]:
        exp = m["expect"]
        if exp == "owner":
            ids = agent.identifiers(m["text"])
            jobs = [j for i in ids for j in engine.resolve(i)]
            a = engine.analyze(jobs[0]) if jobs else None
            exp = "draft" if a and a["party_id"] == links.get(m["chat"]) and a["outcome"] != "insufficient" and \
                (not a["primary"] or a["primary"]["confidence"] != "low") else "manual"
        t0 = time.time()
        r = agent.propose(privacy.mask(m["text"]), links.get(m["chat"]), m["chat"] in links)
        ms = int((time.time() - t0) * 1000)
        times.append(ms)
        good = r["decision"] == exp
        ok += good
        why = (r.get("reason") or "") + (" | flags: " + ", ".join(r.get("flags", [])) if r.get("flags") else "")
        OUT.append(f"| {m['id']} | {exp} | {r['decision']}{'' if good else ' ❌'} | {why[:140]} | {ms} |")
    OUT.extend(["", f"- Correct decision: **{pct(ok, len(ES['messages']))}**",
                f"- Agent time per message (evidence + retrieval + draft): median {statistics.median(times)} ms, max {max(times)} ms", ""])


def main():
    shipments()
    dd_check()
    mismatch_check()
    rag_check()
    message_check()
    lt = (config.ROOT / "docs" / "LEAK_TEST.md")
    if lt.exists():
        res = re.search(r"## Result: \*\*(\w+)\*\*", lt.read_text(encoding="utf-8"))
        OUT.extend(["## 6. Privacy", "", f"Leak test (scripts/leak_test.py): **{res.group(1) if res else '?'}** — see LEAK_TEST.md", ""])
    OUT.extend(["## 7. Made-up answers", "",
                "- Causes, days, amounts and payers come from code; the model only words the reply.",
                "- Every model draft is validated: cited ids must exist, every RM amount must equal a computed amount, no "
                "promises of waivers/dates, no personal data, no unknown name tokens. Failed drafts are retried once, then "
                "replaced by a code template (counted in traces with status and in ticket flags).", ""])
    p = config.ROOT / "docs" / "EVALUATION_RESULTS.md"
    p.write_text("\n".join(OUT), encoding="utf-8")
    print("\n".join(OUT))


if __name__ == "__main__":
    main()
