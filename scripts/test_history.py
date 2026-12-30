"""Integration tests for event attribution and signed, append-only history revisions."""
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import history as h
from matrix_240 import gate, stage, cli, ROOT, PCP

sys.path.insert(0,str(ROOT/"ci"))
import exchange


class EventTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"event.json"
        self.env = dict(GITHUB_EVENT_PATH=str(self.path), GITHUB_EVENT_NAME="merge_group",
            GITHUB_SHA="e"*40,PCP_BASE="b"*40,GITHUB_RUN_ID="12",GITHUB_RUN_ATTEMPT="2",
            GITHUB_REPOSITORY="example/project",PCP_EVENT_BOUND="1")
        self.group = dict(action="checks_requested",repository={"full_name":"example/project"},
                          merge_group=dict(head_sha="e"*40,base_sha="b"*40))

    def context(self, payload):
        self.path.write_bytes(h.canonical(payload))
        with patch.dict(os.environ,self.env):
            return exchange.context()

    def test_queue_commit_and_base_match(self):
        self.assertEqual(self.context(self.group)["trigger"]["head"],self.env["GITHUB_SHA"])
        for field in ("head_sha","base_sha"):
            payload = copy.deepcopy(self.group)
            payload["merge_group"][field] = "d"*40
            with self.assertRaises(ValueError):
                self.context(payload)

    def test_wrong_repository_or_event(self):
        for update in (dict(repository={"full_name":"other/project"}),dict(action="destroyed")):
            with self.assertRaises(ValueError):
                self.context(dict(self.group,**update))

    def test_pull_request_preserves_two_commits(self):
        self.env["GITHUB_EVENT_NAME"] = "pull_request"
        payload = dict(repository=self.group["repository"],action="synchronize",number=24,
                       pull_request=dict(number=24,base=dict(sha="b"*40),head=dict(sha="a"*40)))
        data = self.context(payload)
        self.assertNotEqual(data["trigger"]["head"],data["commit"])
        payload["number"] = 25
        with self.assertRaises(ValueError):
            self.context(payload)


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            cls.template = cli(0,*gate(stage(Path(td)/"plan","accepted"),"accepted"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name)
        self.a = argparse.Namespace(verifier=PCP,key=self.t/"history.key",pubkey=self.t/"history.pub",
            decision=self.t/"decision.json",out=self.t/"first",previous=None,previous_sha256=None)
        h.call(PCP,"keygen","--secret",self.a.key,"--public",self.a.pubkey)
        self.prepare("alpha","1")

    def prepare(self,project,run,attempt="1"):
        self.a.repository = "example/"+project
        self.a.project = project
        context = dict(run=run,attempt=attempt,base="b"*40,commit="c"*40,repository=self.a.repository,
            trigger=dict(event="merge_group",head="c"*40,change=None),
            controls=["--require-current-engine","--require-pg18"])
        self.doc = copy.deepcopy(self.template)
        self.doc.update(context,receipts=[dict(context,pg=pg,policy_sha256=self.doc["policy_sha256"],
            schema="pgchangeproof.delivery/2",manifest_sha256=row["manifest_sha256"],
            archive_sha256=row["archive_sha256"]) for pg,row in zip(h.MAJORS,self.doc["versions"])])
        self.write()

    def write(self):
        data = h.canonical(self.doc)
        self.a.decision.write_bytes(data)
        self.a.sha256 = h.digest(data)

    def advance(self,name):
        doc = h.append(self.a)
        self.a.previous,self.a.previous_sha256 = self.a.out,h.digest(h.canonical(doc))
        self.a.out = self.t/name
        return doc

    def test_portfolio_and_retry(self):
        self.advance("next")
        self.prepare("beta","1")
        self.advance("last")
        self.prepare("alpha","1","2")
        snapshot = self.advance("unused")
        self.assertEqual([r["project"] for r in snapshot["records"]],["alpha","beta","alpha"])
        self.assertNotIn(b"example/",h.canonical(snapshot))
        self.assertNotIn(b"commit",h.canonical(snapshot))
        self.assertEqual(h.verified(self.a.previous,self.a.previous_sha256,PCP,self.a.pubkey),snapshot)

    def test_replay_and_rollback(self):
        self.prepare("alpha","20")
        self.advance("retry")
        for run in ("20","19"):
            self.prepare("alpha",run)
            with self.assertRaises(ValueError):
                h.append(self.a)
        self.assertFalse(self.a.out.exists())

    def test_cross_project_alias(self):
        self.advance("retry")
        self.prepare("beta","2")
        self.a.project = "alpha"
        with self.assertRaises(ValueError):
            h.append(self.a)

    def test_untrusted_decision_pin(self):
        self.a.sha256 = "0"*64
        with self.assertRaises(ValueError):
            h.append(self.a)

    def test_inconsistent_receipt(self):
        for field in ("attempt","commit","manifest_sha256","trigger"):
            self.prepare("alpha","1")
            self.doc["receipts"][1][field] = "unrelated"
            self.write()
            with self.assertRaises(ValueError):
                h.append(self.a)

    def test_missing_major_and_invalid_risk(self):
        self.doc["versions"].pop()
        self.write()
        with self.assertRaises(ValueError):
            h.append(self.a)
        self.prepare("alpha","1")
        self.doc["versions"][0]["analysis"]["risk"]["score"] = 101
        self.write()
        with self.assertRaises(ValueError):
            h.append(self.a)

    def test_changed_snapshot_and_wrong_key(self):
        self.advance("unused")
        other = self.t/"other.pub"
        h.call(PCP,"keygen","--secret",self.t/"other.key","--public",other)
        with self.assertRaises(subprocess.CalledProcessError):
            h.verified(self.a.previous,self.a.previous_sha256,PCP,other)
        data = self.a.previous/"history.json"
        data.write_bytes(data.read_bytes()+b" ")
        with self.assertRaises(subprocess.CalledProcessError):
            h.verified(self.a.previous,h.digest(data.read_bytes()),PCP,self.a.pubkey)

    def test_refuse_existing_output(self):
        self.a.out.mkdir()
        with self.assertRaises(ValueError):
            h.append(self.a)


if __name__ == "__main__":
    unittest.main(verbosity=2)
