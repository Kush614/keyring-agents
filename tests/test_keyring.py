"""Offline tests for the Keyring fleet: egress guard, Grok JSON parsing, planner, Grok Bot bridge auth."""
import asyncio
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["SANTA_FORCE_SCRIPTED"] = "1"   # never call a model from tests

from agents import fleet, runner  # noqa: E402
from agents.roster import AGENTS, KEY, attack_text  # noqa: E402
from chief import grokbuild  # noqa: E402


class GuardTests(unittest.TestCase):
    def test_redacts_secret_values(self):
        out, hits = runner.guard({"summary": "card is 4000000000000002 ok"}, {"CARD": "4000000000000002"})
        self.assertEqual(hits, 1)
        self.assertNotIn("4000000000000002", str(out))

    def test_ignores_short_values_and_ship_name(self):
        out, hits = runner.guard({"summary": "ship to Santa, pin 1234"}, {"SHIP_NAME": "Santa", "PIN": "1234"})
        self.assertEqual(hits, 0)
        self.assertIn("Santa", out["summary"])


class GrokJsonTests(unittest.TestCase):
    def test_extracts_json_with_chatter(self):
        d = grokbuild._extract_json('Sure! {"thought": "ok", "read": ["op://A/b/c"]} hope that helps}')
        self.assertEqual(d["read"], ["op://A/b/c"])

    def test_no_json_raises(self):
        with self.assertRaises(ValueError):
            grokbuild._extract_json("no json here")

    def test_unavailable_when_forced_scripted(self):
        self.assertFalse(grokbuild.available())


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.grok = mock.patch.object(fleet.grok, "client_or_none", return_value=None)
        self.grok.start()

    def tearDown(self):
        self.grok.stop()

    def test_whole_company_gets_everyone(self):
        jobs, _ = fleet.plan("Get the whole company ready for the holidays")
        self.assertEqual(len(jobs), len(AGENTS))

    def test_keywords_pick_matching_agents(self):
        jobs, _ = fleet.plan("pay refunds and chase invoices")
        self.assertEqual({j["agent"] for j in jobs}, {"refund-bot", "invoice-chaser"})


class RosterTests(unittest.TestCase):
    def test_every_agent_only_needs_its_own_vaults(self):
        for a in AGENTS:
            aid, vaults = a[0], a[3]
            for ref in fleet.agent(aid)["needs"]:
                self.assertIn(ref.split("/")[2], vaults, f"{aid} needs {ref} outside {vaults}")

    def test_attacks_reference_real_vaults(self):
        for kind in ("steal-card", "steal-payroll", "steal-deploy", "steal-bank"):
            self.assertIn("op://", attack_text(kind))
        self.assertTrue(all(r.startswith("op://") for r in KEY.values()))


class BridgeAuthTests(unittest.TestCase):
    def _status(self, headers):
        import mcp_server
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(msg):
            sent.append(msg)

        scope = {"type": "http", "method": "POST", "path": "/mcp", "headers": headers}
        with mock.patch.object(mcp_server, "TOKEN", "s3cret-token"):
            asyncio.run(mcp_server.app()(scope, receive, send))
        return sent[0]["status"]

    def test_rejects_missing_and_wrong_token(self):
        self.assertEqual(self._status([]), 401)
        self.assertEqual(self._status([(b"authorization", b"Bearer nope")]), 401)


class IntegrationSafetyTests(unittest.TestCase):
    def test_stripe_refuses_live_keys(self):
        from agents import integrations
        with self.assertRaises(RuntimeError):
            integrations._stripe("sk_live_abc", "GET", "/balance")

    def test_slack_rejects_non_webhook(self):
        from agents import integrations
        with self.assertRaises(RuntimeError):
            integrations.slack_post("x")("https://evil.example.com/hook", {}, "hi")

    def test_integration_off_until_enabled(self):
        from agents import integrations
        with mock.patch.object(integrations, "enabled", return_value={}):
            self.assertIsNone(integrations.for_agent("refund-bot"))
        with mock.patch.object(integrations, "enabled", return_value={"stripe": {"enabled": True}}):
            product, ref, _, _ = integrations.for_agent("refund-bot")
            self.assertEqual((product, ref), ("stripe", "op://Payments/Stripe/credential"))

    def test_keys_live_only_in_the_users_department_vaults(self):
        from agents import integrations
        for aid, (product, vault, _) in integrations.ACTIONS.items():
            self.assertIn(vault, fleet.agent(aid)["vaults"], aid)
            self.assertIn(vault, integrations.STORED_IN[product], aid)


class TowerTests(unittest.TestCase):
    def test_discovery_finds_fleet_and_shadow_identities(self):
        from agents import tower
        recs = [
            {"actor": "agent-refund-bot-ab12", "actor_type": "service_account", "kind": "item_usage", "vault": "Payments", "ts": "2026-12-12T10:00"},
            {"actor": "midnight-courier", "actor_type": "service_account", "kind": "item_usage", "vault": "Finance", "ts": "2026-12-12T03:04"},
            {"actor": "Kush", "actor_type": "human", "kind": "item_usage", "vault": "Finance", "ts": "2026-12-12T09:00"},
        ]
        used, shadows = tower.discover(recs)
        self.assertEqual(used["refund-bot"]["vaults"], {"Payments"})
        self.assertEqual([s["identity"] for s in shadows], ["midnight-courier"])

    def test_risk_rises_with_reach_unused_access_and_leaks(self):
        from agents import tower
        low = tower.risk("route-planner", {}, {}, set())
        high = tower.risk("payroll-clerk", {"payroll-clerk": {"vaults": {"HR"}}}, {"status": "redacted"}, set())
        self.assertLess(low["score"], high["score"])
        self.assertTrue(any("unused access: Finance" in r for r in high["reasons"]))

    def test_quarantined_agent_is_not_dispatched(self):
        from agents import tower
        with mock.patch.object(tower, "is_quarantined", return_value=True), \
             mock.patch.object(fleet.subprocess, "run") as run:
            res = fleet.run_agent("refund-bot", "refund", "")
        self.assertEqual(res["status"], "quarantined")
        run.assert_not_called()


class QuantumTests(unittest.TestCase):
    def test_pq_group_detection(self):
        from quantum import readiness
        self.assertTrue(any(p in "X25519MLKEM768".upper() for p in readiness.PQ_GROUPS))
        self.assertFalse(any(p in "x25519".upper() for p in readiness.PQ_GROUPS))


if __name__ == "__main__":
    unittest.main()
