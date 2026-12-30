"""Test the fault switch, the acceptance arithmetic and rejection of altered failover records."""
import copy
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import failover_review as f


def frame(source, target, text=b"payload"):
    mac = lambda role:b"\x52\x54\0\0\0"+bytes.fromhex(f"{role:02d}")
    body = (b"\xff"*6 if target is None else mac(target))+mac(source)+b"\x08\0"+text
    return struct.pack(">I",len(body))+body


@unittest.skipUnless(sys.platform.startswith("linux"),"Guest network uses Linux sockets")
class Switch(unittest.TestCase):
    def setUp(self):
        import failover_lab
        self.net = failover_lab.Fabric(7)
        self.net.start()
        self.links = {r:self.net.attach(r) for r in (11,12,13)}
        for link in self.links.values():
            link.settimeout(5)
            self.addCleanup(link.close)
        self.addCleanup(self.net.close)

    def silent(self, role):
        self.links[role].settimeout(0.3)
        with self.assertRaises(socket.timeout):
            self.links[role].recv(1)
        self.links[role].settimeout(5)

    def test_unicast_and_broadcast(self):
        self.links[11].sendall(frame(11,12))
        self.assertEqual(self.links[12].recv(100),frame(11,12))
        self.silent(13)
        self.links[12].sendall(frame(12,None))
        for role in (11,13):
            self.assertEqual(self.links[role].recv(100),frame(12,None))

    def test_each_direction_fails_independently(self):
        self.net.block(11,12)
        self.links[11].sendall(frame(11,12))
        self.links[12].sendall(frame(12,11))
        self.assertEqual(self.links[11].recv(100),frame(12,11))
        self.silent(12)
        self.assertEqual([self.net.drops(11,12),self.net.drops(12,11)],[1,0])
        self.net.heal()
        self.links[11].sendall(frame(11,12,b"later"))
        self.assertEqual(self.links[12].recv(100),frame(11,12,b"later"))

    def test_partial_heal_keeps_other_peers_isolated(self):
        self.net.isolate(12,11,13)
        self.net.heal(12,13)
        self.links[12].sendall(frame(12,11)+frame(12,13))
        self.assertEqual(self.links[13].recv(100),frame(12,13))
        self.silent(11)

    def test_split_frames_and_delay(self):
        self.net.rule(11,12,delay=0.2)
        data = frame(11,12,b"d"*3000)
        began = time.monotonic()
        self.links[11].sendall(data[:7])
        time.sleep(0.05)
        self.links[11].sendall(data[7:])
        received = b""
        while len(received) < len(data):
            received += self.links[12].recv(65536)
        self.assertEqual(received,data)
        self.assertGreaterEqual(time.monotonic()-began,0.1)

    def test_port_returns_after_power_loss(self):
        self.net.detach(12)
        # The second frame proves that the switch has already discarded the first one.
        self.links[11].sendall(frame(11,12)+frame(11,13))
        self.assertEqual(self.links[13].recv(100),frame(11,13))
        fresh = self.net.attach(12)
        self.addCleanup(fresh.close)
        fresh.settimeout(5)
        self.links[13].sendall(frame(13,12))
        self.assertEqual(fresh.recv(100),frame(13,12))


class Records(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads((f.STORE/"pg17-1.json").read_bytes())

    def test_review(self):
        report = f.review()
        self.assertTrue(report["accepted"])
        self.assertFalse(report["admission"] or report["independent_hosts"])
        self.assertEqual([len(r["trials"]) for r in report["results"]],[f.criteria()["trials_per_major"]]*3)
        self.assertGreater(sum(t["retried"] for r in report["results"] for t in r["trials"]),0)

    def test_altered_observations(self):
        def edit(path, value):
            doc = copy.deepcopy(self.source)
            node = doc
            *parents,last = path
            for key in parents:
                node = node[key]
            self.assertNotEqual(json.dumps(node[last]),json.dumps(value))
            node[last] = value
            return doc
        first = self.source["clients"][0]["ack_ms"]
        for path,value in [(("commit",),"on"),(("admission",),True),(("cleanup",),False),(("engine",),"2.3.0"),
                           (("postgres",),"16.1"),(("seed",),True),(("events",0,"name"),"idle"),
                           (("events",1,"dropped_frames"),0),(("events",6,"promoted"),"east"),
                           (("events",6,"isolated_writer_pending"),False),(("events",6,"timeline"),1),
                           (("events",8,"divergent_rows_removed"),0),(("events",8,"fence_verified_from_client"),False),
                           (("events",9,"timeline"),2),(("events",10,"free_blocks"),500),
                           (("events",2,"from_ms"),0),(("events",11,"to_ms"),1),
                           (("clients",0,"ack_ms"),first[:-1]),(("clients",0,"ack_ms"),first[::-1]),
                           (("clients",1,"id"),1),(("ledger",0,"rows"),len(first)-1),
                           (("ledger",0,"unknown"),2),(("ledger",1,"acknowledged"),0),(("extra",),1)]:
            if path == ("extra",):
                changed = dict(self.source,extra=1)
            else:
                changed = edit(path,value)
            with self.subTest(path=path),self.assertRaises((ValueError,KeyError)):
                f.validate(changed,17)
        with self.assertRaises(ValueError):
            f.validate(self.source,18)

    def test_acknowledgement_without_quorum_is_a_failure(self):
        doc = copy.deepcopy(self.source)
        quiet = doc["events"][5]["quiet"]
        moment = (quiet["from_ms"]+quiet["to_ms"])//2
        doc["clients"][0]["ack_ms"] = sorted([*doc["clients"][0]["ack_ms"],moment])
        for key in ("rows","acknowledged"):
            doc["ledger"][0][key] += 1
        self.assertEqual(f.exceeded(f.validate(doc,17),f.criteria()),["primary_without_quorum:quorum"])

    def test_limits_are_inclusive(self):
        trial = f.validate(self.source,17)
        worst = max(x["longest_gap_ms"] for x in trial["faults"] if x["kind"] == "unplanned")
        limits = f.criteria()
        self.assertEqual(f.exceeded(trial,dict(limits,max_unplanned_outage_ms=worst)),[])
        self.assertTrue(f.exceeded(trial,dict(limits,max_unplanned_outage_ms=worst-1)))

    def test_missing_or_swapped_trials(self):
        with tempfile.TemporaryDirectory() as folder:
            store = shutil.copytree(f.STORE,Path(folder)/"trials")
            moved = store/"pg16-1.json.sig"
            shutil.copyfile(store/"pg16-2.json.sig",moved)
            with self.assertRaises(subprocess.CalledProcessError):
                f.review(store=store)
            os.unlink(moved)
            with self.assertRaises(ValueError):
                f.review(store=store)


if __name__ == "__main__":
    unittest.main()
