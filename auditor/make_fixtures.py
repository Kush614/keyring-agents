"""Generate auditor/fixtures/mock_v2.json: a normal day plus four scripted anomalies, in the official v2 shapes.
Documentation IPs only (192.0.2.x, 198.51.100.x, 203.0.113.x). Run: python -m auditor.make_fixtures"""
import datetime as dt, json, os, random, uuid

random.seed(7)
now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
uid = lambda: uuid.uuid4().hex[:26]
SA = "@1passwordserviceaccounts.com"
people = [("Holly Berry", "holly@northpole.test", "192.0.2.10"), ("Jack Frost", "jack@northpole.test", "192.0.2.11")]
agents = [("santa-gift-elf", "giftelf" + SA, "Elf-Gift"), ("santa-dinner-elf", "dinnerelf" + SA, "Elf-Dinner"),
          ("santa-package-elf", "packageelf" + SA, "Elf-Package")]
client = lambda name, ip: {"app_name": name, "app_version": "8.12.48", "platform_name": "macOS", "ip_address": ip}
loc = lambda c="US", city="San Francisco": {"country": c, "region": "CA", "city": city}
usage, signin, audit = [], [], []

from zoneinfo import ZoneInfo
PT = ZoneInfo("America/Los_Angeles")
day = (now.astimezone(PT) - dt.timedelta(days=1)).replace(hour=0, minute=0, second=0)
for h in range(8, 19):  # yesterday's working day, 8 a.m.-6 p.m. Pacific
    t = (day + dt.timedelta(hours=h)).astimezone(dt.timezone.utc)
    for name, email, ip in people:
        usage.append({"uuid": uid(), "timestamp": iso(t + dt.timedelta(minutes=random.randint(0, 59))), "used_version": 1,
                      "vault_uuid": "Shared", "item_uuid": uid(), "action": "reveal",
                      "user": {"uuid": uid(), "name": name, "email": email}, "client": client("1Password for Mac", ip), "location": loc()})
    for name, email, vault in agents:
        usage.append({"uuid": uid(), "timestamp": iso(t + dt.timedelta(minutes=random.randint(0, 59))), "used_version": 1,
                      "vault_uuid": vault, "item_uuid": uid(), "action": "server-fetch",
                      "user": {"uuid": uid(), "name": name, "email": email}, "client": client("1Password SDK", "203.0.113.5"), "location": loc()})
for name, email, ip in people:
    signin.append({"uuid": uid(), "session_uuid": uid(), "timestamp": iso((day + dt.timedelta(hours=8, minutes=5)).astimezone(dt.timezone.utc)), "category": "success",
                   "type": "credentials_ok", "country": "US", "target_user": {"uuid": uid(), "name": name, "email": email},
                   "client": client("1Password for Mac", ip), "location": loc()})

# Anomaly 1: Jack Frost signs in at 3 a.m. PT from a new country
t3 = (now.astimezone(PT).replace(hour=3, minute=4, second=0)).astimezone(dt.timezone.utc)  # today 03:04 PT
if t3 > now:
    t3 -= dt.timedelta(days=1)
signin.append({"uuid": "mock-newip-3am", "session_uuid": uid(), "timestamp": iso(t3), "category": "success", "type": "credentials_ok",
               "country": "RO", "target_user": {"uuid": uid(), "name": "Jack Frost", "email": "jack@northpole.test"},
               "client": client("1Password for Web", "198.51.100.77"), "location": loc("RO", "Bucharest")})
# Anomaly 2: the package elf reads the payments vault (over-granted agent)
usage.append({"uuid": "mock-scope-drift", "timestamp": iso(now - dt.timedelta(hours=2)), "used_version": 1, "vault_uuid": "Santa-Payments",
              "item_uuid": uid(), "action": "server-fetch", "user": {"uuid": uid(), "name": "santa-package-elf", "email": "packageelf" + SA},
              "client": client("1Password SDK", "203.0.113.5"), "location": loc()})
# Anomaly 3: failed sign-in burst
for i in range(7):
    signin.append({"uuid": f"mock-burst-{i}", "session_uuid": uid(), "timestamp": iso(now - dt.timedelta(minutes=50 - i)),
                   "category": "credentials_failed", "type": "password_secret_bad", "country": "US",
                   "target_user": {"uuid": uid(), "name": "Holly Berry", "email": "holly@northpole.test"},
                   "client": client("1Password for Web", "198.51.100.23"), "location": loc()})
# Anomaly 4: a service account token minted
audit.append({"uuid": "mock-satoken", "timestamp": iso(now - dt.timedelta(hours=1)), "actor_uuid": uid(),
              "actor_details": {"uuid": uid(), "name": "Jack Frost", "email": "jack@northpole.test"},
              "action": "create", "object_type": "satoken", "object_uuid": uid(), "aux_info": "midnight-courier",
              "session": {"uuid": uid(), "login_time": iso(now), "device_uuid": uid(), "ip": "198.51.100.77"}, "location": loc("RO", "Bucharest")})

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "mock_v2.json")
with open(path, "w") as f:
    json.dump({"auditevents": audit, "itemusages": usage, "signinattempts": signin}, f, indent=1)
print(f"wrote {path}: {len(usage)} item usages, {len(signin)} sign-ins, {len(audit)} audit events")
