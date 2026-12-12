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


if __name__ == "__main__":
    unittest.main()
