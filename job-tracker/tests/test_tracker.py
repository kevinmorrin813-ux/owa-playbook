import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT))

from tracker import main as tmain  # noqa: E402
from tracker import notify, sources, summarize  # noqa: E402


def fx(name):
    return (FIX / name).read_bytes()


class ParserTests(unittest.TestCase):
    def test_remotive(self):
        jobs = sources.parse_remotive(json.loads(fx("remotive.json")))
        self.assertEqual(len(jobs), 3)
        j = jobs[0]
        self.assertEqual(j["title"], "Director of Marketing")
        self.assertEqual(j["company"], "Acme Parks")
        self.assertTrue(j["posted"].startswith("2026-12-03T10:00:00"))
        self.assertIn("$4M media budget", j["description"])
        self.assertNotIn("<p>", j["description"])

    def test_remoteok_skips_legal_row_and_formats_salary(self):
        jobs = sources.parse_remoteok(json.loads(fx("remoteok.json")))
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["salary"], "$180,000–$220,000")
        self.assertEqual(jobs[0]["url"], "https://remoteok.com/l/9001")

    def test_rss(self):
        jobs = sources.parse_rss(fx("feed.rss"), company="Example Park")
        self.assertEqual(jobs[0]["id"], "job-1")
        self.assertEqual(jobs[0]["company"], "Example Park")
        self.assertIn("brand calendar", jobs[0]["description"])
        self.assertEqual(jobs[0]["tags"], ["Marketing"])

    def test_greenhouse_double_escaped_html(self):
        jobs = sources.parse_greenhouse(json.loads(fx("greenhouse.json")))
        self.assertEqual(jobs[0]["description"], "Build the group sales team.")
        self.assertEqual(jobs[0]["location"], "Remote - US")

    def test_generic_json(self):
        data = {"results": [{"ref": 7, "name": "Marketing Lead", "org": {"n": "Zed"}, "when": 1796300000}]}
        cfg = {"list_path": "results", "url_template": "https://zed.example/jobs/{id}",
               "fields": {"id": "ref", "title": "name", "company": "org.n", "posted": "when"}}
        jobs = sources.parse_json(data, cfg)
        self.assertEqual(jobs[0]["url"], "https://zed.example/jobs/7")
        self.assertEqual(jobs[0]["company"], "Zed")
        self.assertTrue(jobs[0]["posted"].startswith("2026-"))

    def test_unknown_type(self):
        with self.assertRaises(ValueError):
            sources.fetch_source({"type": "nope"})


class SummaryTests(unittest.TestCase):
    def test_rule_based_summary(self):
        job = sources.parse_remotive(json.loads(fx("remotive.json")))[0]
        s = summarize.rule_based_summary(job)
        self.assertNotIn("$140k", s)  # shown separately on the card
        self.assertIn("8+ years", s)
        self.assertNotIn("equal opportunity", s.lower())

    def test_no_key_uses_rule_based(self):
        job = {"title": "x", "description": "Hybrid. " + "A meaningful sentence about the role and team. " * 2}
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            summarize.summarize_jobs([job])
        self.assertEqual(job["summary_source"], "auto")
        self.assertTrue(job["summary"].startswith("Hybrid"))


class NotifyTests(unittest.TestCase):
    def test_messages_individual_then_digest(self):
        jobs = [{"title": f"Job {i}", "company": "C", "location": "L", "url": f"https://x/{i}",
                 "source_name": "DB", "summary": "• Does things"} for i in range(8)]
        with mock.patch.object(notify, "MAX_INDIVIDUAL", 5):
            msgs = notify.build_messages(jobs, "topic", "https://app")
        self.assertEqual(len(msgs), 6)
        self.assertEqual(msgs[0]["click"], "https://x/0")
        self.assertIn("Does things", msgs[0]["message"])
        self.assertEqual(msgs[-1]["title"], "3 more new jobs")


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_path = Path(self.tmp.name) / "jobs.json"
        self.cfg_path = Path(self.tmp.name) / "sources.json"
        self.cfg_path.write_text(json.dumps({
            "keywords": ["marketing", "brand", "growth"],
            "exclude_keywords": ["intern"],
            "sources": [{"id": "db1", "name": "Remotive", "type": "remotive"},
                        {"id": "db2", "name": "RemoteOK", "type": "remoteok"}],
        }))
        self.feeds = {
            "remotive": sources.parse_remotive(json.loads(fx("remotive.json"))),
            "remoteok": sources.parse_remoteok(json.loads(fx("remoteok.json"))),
        }
        self.sent = []
        patches = [
            mock.patch.object(tmain, "DATA_PATH", self.data_path),
            mock.patch.object(tmain, "CONFIG_PATH", self.cfg_path),
            mock.patch.object(tmain, "fetch_source", side_effect=lambda c: [dict(j) for j in self.feeds[c["type"]]]),
            mock.patch.object(tmain, "notify", side_effect=lambda jobs: self.sent.append(jobs) or len(jobs)),
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def load(self):
        return json.loads(self.data_path.read_text())

    def test_first_run_is_baseline_then_new_jobs_alert(self):
        self.assertEqual(tmain.run(), 0)
        out = self.load()
        titles = {j["title"] for j in out["jobs"]}
        # keyword filter keeps marketing roles, drops intern + engineer
        self.assertEqual(titles, {"Director of Marketing", "VP, Growth Marketing"})
        self.assertEqual(out["new_count"], 0)  # baseline: no alert flood on first run
        self.assertEqual(self.sent, [[]])
        self.assertTrue(all(j["summary"] for j in out["jobs"]))

        # second run: one new posting on db2
        self.feeds["remoteok"].append({**self.feeds["remoteok"][0], "id": "9002", "title": "Brand Director",
                                       "url": "https://remoteok.com/l/9002"})
        tmain.run()
        out = self.load()
        self.assertEqual(out["new_count"], 1)
        self.assertEqual([j["title"] for j in self.sent[-1]], ["Brand Director"])
        new = [j for j in out["jobs"] if j["is_new"]]
        self.assertEqual(new[0]["key"], "db2:9002")

        # third run: a posting disappears -> closed; no repeat alerts
        self.feeds["remotive"] = []
        tmain.run()
        out = self.load()
        self.assertEqual(out["new_count"], 0)
        closed = {j["key"]: j["status"] for j in out["jobs"]}
        self.assertEqual(closed["db1:101"], "closed")
        self.assertEqual(closed["db2:9002"], "open")

    def test_failed_source_does_not_close_its_jobs(self):
        tmain.run()
        with mock.patch.object(tmain, "fetch_source", side_effect=RuntimeError("boom")):
            self.assertEqual(tmain.run(), 2)
        out = self.load()
        self.assertTrue(all(j["status"] == "open" for j in out["jobs"]))
        self.assertFalse(out["sources"][0]["ok"])


if __name__ == "__main__":
    unittest.main()


class NotionTests(unittest.TestCase):
    CFG = json.loads((ROOT / "sources.json").read_text())

    def src(self, sid):
        return next(s for s in self.CFG["sources"] if s["id"] == sid)

    def test_parse_exec_rows(self):
        jobs = sources.parse_notion(json.loads(fx("notion_exec.json"))["results"], self.src("exec"))
        self.assertEqual([j["title"] for j in jobs],
                         ["Vice President, Theme Park Marketing, COTALAND", "Head of Experiential"])  # Closed skipped
        j = jobs[0]
        self.assertEqual(j["id"], "42c4df5afe5d817d8fd0d0ce6e0b1a39")
        self.assertEqual(j["fit"], 72)
        self.assertEqual(j["areas"], ["Marketing"])
        self.assertEqual(j["priority"], "B — Worth Pursuing")
        self.assertEqual(j["url"], "https://to.indeed.com/aawl8zkfmykm")
        self.assertTrue(j["notion_url"].startswith("https://www.notion.so/42c4df5a"))
        self.assertIn("COTALAND", j["summary"])
        self.assertEqual(j["summary_source"], "notion")
        self.assertEqual(j["app_status"], "Not Applied")
        self.assertEqual(jobs[1]["salary"], "$140,000 - $165,000 a year")

    def test_parse_elec_rows(self):
        j = sources.parse_notion(json.loads(fx("notion_elec.json"))["results"], self.src("elec"))[0]
        self.assertEqual(j["areas"], ["Commercial"])
        self.assertEqual(j["miles"], 26.7)
        self.assertIsNone(j["fit"])
        self.assertIn("control-panel", j["concerns"])

    def test_notion_query_paginates_and_falls_back(self):
        calls = []

        def fake_post(path, body, version):
            calls.append((path, version, body.get("start_cursor")))
            if path.startswith("/data_sources"):
                raise sources.urllib.error.HTTPError(path, 400, "bad", {}, None)
            if not body.get("start_cursor"):
                return {"results": [{"id": "a"}], "has_more": True, "next_cursor": "c1"}
            return {"results": [{"id": "b"}], "has_more": False}

        with mock.patch.object(sources, "_notion_post", side_effect=fake_post), \
             mock.patch.object(sources.urllib.error.HTTPError, "read", return_value=b"{}", create=True):
            rows = sources._notion_query_all({"data_source_id": "ds", "database_id": "db"})
        self.assertEqual([r["id"] for r in rows], ["a", "b"])
        self.assertEqual(calls[0][1], "2025-09-03")
        self.assertEqual(calls[1], ("/databases/db/query", "2022-06-28", None))
        self.assertEqual(calls[2][2], "c1")

    def test_notion_without_token_fails_clearly(self):
        with mock.patch.dict(os.environ, {"NOTION_TOKEN": ""}):
            with self.assertRaisesRegex(RuntimeError, "NOTION_TOKEN"):
                sources._notion_post("/x", {}, "2025-09-03")


class NotionEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_path = Path(self.tmp.name) / "jobs.json"
        self.rows = {"exec": json.loads(fx("notion_exec.json"))["results"],
                     "elec": json.loads(fx("notion_elec.json"))["results"]}
        self.sent = []
        cfg = json.loads((ROOT / "sources.json").read_text())
        by_id = {s["id"]: s for s in cfg["sources"]}
        for p in [
            mock.patch.object(tmain, "DATA_PATH", self.data_path),
            mock.patch.object(tmain, "CONFIG_PATH", ROOT / "sources.json"),
            mock.patch.object(tmain, "fetch_source",
                              side_effect=lambda c: sources.parse_notion(self.rows[c["id"]], by_id[c["id"]])),
            mock.patch.object(tmain, "notify", side_effect=lambda jobs: self.sent.append(jobs) or len(jobs)),
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}),
        ]:
            p.start()
            self.addCleanup(p.stop)

    def test_new_notion_row_alerts_and_edits_refresh(self):
        tmain.run()
        out = json.loads(self.data_path.read_text())
        self.assertEqual(len(out["jobs"]), 3)
        self.assertEqual(self.sent, [[]])  # baseline
        self.assertEqual({s["short"] for s in out["sources"]}, {"Executive", "Electrician"})
        self.assertEqual(out["sources"][0]["labels"]["why"], "Key Resonance Factors")

        new_row = json.loads(json.dumps(self.rows["exec"][1]))
        new_row["id"] = "42c4df5a-fe5d-81fe-bb52-e3da7de07f2a"
        new_row["properties"]["Position Title"]["title"][0]["plain_text"] = "Director, Strategic Partnerships"
        new_row["properties"]["Fit Score"]["number"] = 82
        self.rows["exec"].insert(0, new_row)
        # edit the fit notes of an existing row in Notion
        self.rows["elec"][0]["properties"]["Fit Assessment"]["rich_text"][0]["plain_text"] = "Updated assessment."
        tmain.run()
        out = json.loads(self.data_path.read_text())
        self.assertEqual([j["title"] for j in self.sent[-1]], ["Director, Strategic Partnerships"])
        by_title = {j["title"]: j for j in out["jobs"]}
        self.assertTrue(by_title["Director, Strategic Partnerships"]["match"])   # keyword + fit >= 75
        self.assertFalse(by_title["Vice President, Theme Park Marketing, COTALAND"]["match"])
        self.assertEqual(by_title["Industrial Controls Electrician"]["summary"], "Updated assessment.")
        self.assertTrue(by_title["Industrial Controls Electrician"]["match"])   # "Electrician" keyword

    def test_only_matching_alerts(self):
        tmain.run()
        cfg = json.loads((ROOT / "sources.json").read_text())
        cfg["alerts"]["only_matching"] = True
        cfg_path = Path(self.tmp.name) / "cfg.json"
        cfg_path.write_text(json.dumps(cfg))
        row = json.loads(json.dumps(self.rows["exec"][0]))
        row["id"] = "42c4df5a-fe5d-8000-0000-00000000beef"  # Marketing VP, fit 72 -> not a match
        self.rows["exec"].insert(0, row)
        with mock.patch.object(tmain, "CONFIG_PATH", cfg_path):
            tmain.run()
        self.assertEqual(self.sent[-1], [])


class PayFormatTests(unittest.TestCase):
    def test_pay_short(self):
        self.assertEqual(notify.pay_short("$140,000 - $165,000 a year"), "$140k–$165k/yr")
        self.assertEqual(notify.pay_short("$27 - $30 an hour"), "$27–$30/hr")
        self.assertEqual(notify.pay_short(""), "Pay not published")

    def test_message_shape(self):
        job = {"title": "Head of Experiential", "company": "Gallery Media Group (VaynerX)", "fit": 72,
               "salary": "$140,000 - $165,000 a year", "source_name": "Career Opportunities",
               "url": "https://to.indeed.com/x", "notion_url": "https://www.notion.so/abc", "summary": "Owns the P&L."}
        m = notify.build_messages([job], "t", None)[0]
        self.assertEqual(m["title"], "New in Career Opportunities")
        self.assertIn("Gallery Media Group · Fit 72 · $140k–$165k/yr", m["message"])
        self.assertEqual([a["label"] for a in m["actions"]], ["Job posting", "Open in Notion"])
