"""Plain-English brief of the findings: Grok (forced function call) when the API has credits,
otherwise a deterministic brief. Grok sees findings + minimal evidence ids only, never raw events or tokens."""
import json

from chief import grok

REPORT = [{"type": "function", "function": {
    "name": "report_findings",
    "description": "Write the security brief for Santa.",
    "parameters": {"type": "object", "properties": {
        "headline": {"type": "string"},
        "briefs": {"type": "array", "items": {"type": "object", "properties": {
            "severity": {"type": "string", "enum": ["low", "medium", "high"]},
            "title": {"type": "string"}, "plain_english": {"type": "string"},
            "evidence_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["severity", "title", "plain_english", "evidence_ids"]}}},
        "required": ["headline", "briefs"]}}}]


def fallback(findings):
    if not findings:
        return {"by": "rules", "headline": "No unusual activity.", "briefs": []}
    high = [f for f in findings if f["severity"] == "high"]
    head = (f"{len(high)} high-severity issue(s) need a look." if high
            else f"{len(findings)} thing(s) worth a glance, nothing urgent.")
    return {"by": "rules", "headline": head, "briefs": [
        {"severity": f["severity"], "title": f["title"],
         "plain_english": f"{f['detail']} ({f['count']} event(s), {f['actor']}).",
         "evidence_ids": f["evidence"][:3]} for f in findings]}


def summarize(findings):
    if not findings:
        return fallback(findings)
    client = grok.client_or_none()
    if not client:
        return fallback(findings)
    slim = [{k: f[k] for k in ("rule", "severity", "title", "actor", "detail", "count")} |
            {"evidence": f["evidence"][:3]} for f in findings]
    try:
        r = client.chat.completions.create(
            model=grok.model(), tools=REPORT,
            tool_choice={"type": "function", "function": {"name": "report_findings"}},
            messages=[{"role": "system", "content": "You brief Santa on 1Password access by people and AI agents. "
                       "Plain English, one or two sentences per finding. Only cite evidence ids you were given."},
                      {"role": "user", "content": json.dumps(slim)}])
        out = json.loads(r.choices[0].message.tool_calls[0].function.arguments)
    except Exception:
        return fallback(findings)
    given = {e for f in slim for e in f["evidence"]}
    for b in out.get("briefs", []):
        b["evidence_ids"] = [e for e in b.get("evidence_ids", []) if e in given]  # no invented evidence
    out["by"] = f"grok ({grok.model()})"
    return out
