"""Real product integrations: GitHub, Stripe (test mode only), Slack, Linear.

Each product key lives in 1Password, in the vault of the department that may use it. An agent can only
call a product if its own service account can open that vault. `integrations.toml` (local, gitignored,
written by scripts/add_key.sh) only says which products are switched on; it holds no secrets.
"""
import os
import tomllib

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = os.path.join(ROOT, "integrations.toml")
TIMEOUT = 20

# product -> vaults its key is stored in (item title = product name, field = credential)
STORED_IN = {
    "github": ["Engineering"],
    "stripe": ["Payments", "Finance"],
    "slack": ["Mail", "Marketing"],
    "linear": ["Support", "HR"],
}


def ref(vault, product):
    return f"op://{vault}/{product.capitalize()}/credential"


def enabled():
    try:
        with open(CONF, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        return {}


# ---------- GitHub ----------
def _gh(token, method, path, **kw):
    r = requests.request(method, "https://api.github.com" + path, timeout=TIMEOUT,
                         headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, **kw)
    r.raise_for_status()
    return r.json() if r.content else {}


def _log_issue(token, repo, title):
    for i in _gh(token, "GET", f"/repos/{repo}/issues", params={"state": "open", "per_page": 50}):
        if i.get("title") == title:
            return i["number"]
    return _gh(token, "POST", f"/repos/{repo}/issues", json={"title": title, "body": "Written by Keyring agents."})["number"]


def github_deploy(token, conf, task):
    repo = conf["repo"]
    head = _gh(token, "GET", f"/repos/{repo}/commits/main")
    n = _log_issue(token, repo, "🚀 Deploy log")
    c = _gh(token, "POST", f"/repos/{repo}/issues/{n}/comments",
            json={"body": f"Deploy Bot: shipped `{head['sha'][:7]}` ({head['commit']['message'].splitlines()[0][:80]}).\n\nTask: {task}"})
    return f"Logged deploy of {head['sha'][:7]} on GitHub issue #{n}", c.get("html_url")


def github_review(token, conf, task):
    repo = conf["repo"]
    head = _gh(token, "GET", f"/repos/{repo}/commits/main")
    files = head.get("files") or []
    n = _log_issue(token, repo, "🧐 Code review log")
    body = (f"Code Reviewer looked at `{head['sha'][:7]}`: {len(files)} files, "
            f"+{head['stats']['additions']} / -{head['stats']['deletions']}.\n\nTask: {task}")
    c = _gh(token, "POST", f"/repos/{repo}/issues/{n}/comments", json={"body": body})
    return f"Reviewed {head['sha'][:7]} ({len(files)} files), note on GitHub issue #{n}", c.get("html_url")


# ---------- Stripe (test mode only) ----------
def _stripe(key, method, path, data=None):
    if not key.startswith(("sk_test_", "rk_test_")):
        raise RuntimeError("refusing to use a non-test Stripe key")
    r = requests.request(method, "https://api.stripe.com/v1" + path, auth=(key, ""), data=data, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise RuntimeError(r.json().get("error", {}).get("message", r.text)[:160])
    return r.json()


def _charge(key, cents, what):
    return _stripe(key, "POST", "/payment_intents", {
        "amount": cents, "currency": "usd", "payment_method": "pm_card_visa", "confirm": "true",
        "description": f"Keyring · {what}", "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never"})


def stripe_pay(cents, what):
    def run(key, conf, task):
        pi = _charge(key, cents, what)
        return f"Paid ${cents / 100:.2f} for {what} on Stripe test mode ({pi['id']}, {pi['status']})", None
    return run


def stripe_refund(key, conf, task):
    pi = _charge(key, 2500, "customer order (to refund)")
    rf = _stripe(key, "POST", "/refunds", {"payment_intent": pi["id"]})
    return f"Refunded $25.00 on Stripe test mode ({rf['id']}, {rf['status']})", None


def stripe_books(key, conf, task):
    bal = _stripe(key, "GET", "/balance")
    pend = sum(b["amount"] for b in bal.get("pending", []) if b["currency"] == "usd") / 100
    charges = _stripe(key, "GET", "/charges?limit=20")
    n = len(charges.get("data", []))
    return f"Reconciled Stripe test books: {n} recent charges, ${pend:,.2f} pending", None


def stripe_invoices(key, conf, task):
    inv = _stripe(key, "GET", "/invoices?status=open&limit=20")
    return f"Found {len(inv.get('data', []))} open invoices on Stripe test mode", None


# ---------- Slack ----------
def slack_post(prefix):
    def run(url, conf, task):
        if not url.startswith("https://hooks.slack.com/"):
            raise RuntimeError("not a Slack webhook URL")
        r = requests.post(url, json={"text": f"{prefix} {task}"}, timeout=TIMEOUT)
        if r.status_code >= 400:
            raise RuntimeError(f"Slack said {r.status_code}")
        return f"Posted to Slack: {prefix} {task[:60]}", None
    return run


# ---------- Linear ----------
def linear_issue(prefix):
    def run(key, conf, task):
        def gql(q, v=None):
            r = requests.post("https://api.linear.app/graphql", json={"query": q, "variables": v or {}},
                              headers={"Authorization": key}, timeout=TIMEOUT)
            j = r.json()
            if r.status_code >= 400 or j.get("errors"):
                raise RuntimeError(str(j.get("errors") or r.text)[:160])
            return j["data"]
        team = conf.get("team") or gql("{ teams(first: 1) { nodes { id } } }")["teams"]["nodes"][0]["id"]
        made = gql("mutation($t:String!,$title:String!,$d:String){issueCreate(input:{teamId:$t,title:$title,description:$d})"
                   "{issue{identifier url}}}", {"t": team, "title": f"{prefix} {task[:80]}", "d": "Created by a Keyring agent."})
        issue = made["issueCreate"]["issue"]
        return f"Opened Linear issue {issue['identifier']}", issue["url"]
    return run


# agent id -> (product, vault the agent reads the key from, action)
ACTIONS = {
    "deploy-bot": ("github", "Engineering", github_deploy),
    "code-reviewer": ("github", "Engineering", github_review),
    "grocery-runner": ("stripe", "Payments", stripe_pay(8640, "holiday groceries")),
    "ad-buyer": ("stripe", "Payments", stripe_pay(20000, "holiday ad campaign")),
    "refund-bot": ("stripe", "Payments", stripe_refund),
    "bookkeeper": ("stripe", "Finance", stripe_books),
    "invoice-chaser": ("stripe", "Finance", stripe_invoices),
    "card-writer": ("slack", "Mail", slack_post("💌 Holiday card:")),
    "inbox-triager": ("slack", "Mail", slack_post("📥 Inbox triage:")),
    "social-poster": ("slack", "Marketing", slack_post("📸 Holiday update:")),
    "helpdesk-bot": ("linear", "Support", linear_issue("🎧 Ticket:")),
    "recruiter": ("linear", "HR", linear_issue("🤝 Hiring:")),
    "payroll-clerk": ("linear", "HR", linear_issue("💵 Payroll:")),
}


def for_agent(aid):
    """(product, op ref, action, conf) if this agent has a switched-on real integration, else None."""
    if aid not in ACTIONS:
        return None
    product, vault, fn = ACTIONS[aid]
    conf = enabled().get(product)
    if not conf:
        return None
    return product, ref(vault, product), fn, conf
