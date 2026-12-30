"""Negative controls for the two-VM recording contract."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import partition_review as p


class Partition(unittest.TestCase):
    def test_diagnostic_checkpoint(self):
        import checkpoint_review as checkpoint
        record = checkpoint.review()
        self.assertFalse(record["admission"] or record["daily_profile"] or record["reconciled"])
        self.assertEqual(record["common_minutes"],10)
        with self.assertRaises(ValueError):
            checkpoint.inspect(checkpoint.STORE,1440)
        with tempfile.TemporaryDirectory() as tmp:
            store = shutil.copytree(checkpoint.STORE,Path(tmp)/"prefix")
            stream=store/"progress-17.jsonl"
            stream.write_bytes(stream.read_bytes().split(b"\n",1)[1])
            with self.assertRaises(ValueError):
                checkpoint.review(store)

    def test_three_versions(self):
        report = p.review()
        self.assertIs(report["admission"], False)
        self.assertIs(report["daily_profile"], False)
        self.assertEqual([r["postgres"].split(".")[0] for r in report["results"]], ["16","17","18"])

    def test_reject_altered_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = shutil.copytree(p.STORE, Path(tmp)/"events")
            with (store/"pg18.json").open("ab") as f:
                f.write(b" ")
            with self.assertRaises(subprocess.CalledProcessError):
                p.review(store)

    def test_reject_substitution(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = shutil.copytree(p.STORE, Path(tmp)/"events")
            for suffix in ("json","json.sig"):
                shutil.copyfile(store/f"pg16.{suffix}",store/f"pg17.{suffix}")
            with self.assertRaises(subprocess.CalledProcessError):
                p.review(store)

    def test_wrong_authority(self):
        with self.assertRaises(subprocess.CalledProcessError):
            p.review(trust=p.ROOT/"keys/release-2.2.0.pub")

    def reject(self, *cases):
        original=json.loads((p.STORE/"pg16.json").read_bytes())
        for path,value in cases:
            with self.subTest(field=path):
                data=deepcopy(original)
                obj=data
                parts=path.split(".")
                for part in parts[:-1]:
                    obj=obj[int(part) if part.isdigit() else part]
                obj[parts[-1]]=value
                with self.assertRaises(ValueError):
                    p.validate(data,16)

    def test_partition_safety(self):
        self.reject(("postgres","17.12"))
        self.reject(("partition.stale_blocked",False),("partition.unfenced_blocked",False),
                    ("partition.bidirectional_loss",False),("partition.inserted",999),("partition.gap_bytes",0),
                    ("cleanup",False),("admission",True),("topology","single-host"),("engine","2.1.0"))

    def test_cutover_safety(self):
        self.reject(("cutover.vm_exit_confirmed",False),("cutover.remote_apply",False),
                    ("cutover.writer_in_transaction",False),("cutover.timelines",[1,1]),
                    ("cutover.restart_verified",False),("cutover.first_ack_us",1),("cutover.all_writers_done_us",1))

    def test_ledger(self):
        self.reject(("cutover.missing_acks",1),("cutover.duplicate_rows",False),("cutover.rows",1000),
                    ("cutover.clients.1.id",1),("cutover.clients.0.before",True),("cutover.clients.1.after",2),
                    ("cutover.clients.1.retries",-1),("cutover.enriched","extra"))


if __name__=="__main__":
    unittest.main()
