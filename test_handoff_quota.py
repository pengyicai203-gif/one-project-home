from __future__ import annotations
import tempfile, unittest
from pathlib import Path
import awm, awm_ext
class T(unittest.TestCase):
    def test_handoff_and_quota(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"ws"; awm.main(["init",str(root)])
            awm.main(["add-project",str(root),"--name","示例","--alias","demo","--keywords","demo"])
            dl=Path(d)/"dl"; dl.mkdir(); (dl/"demo-a.md").write_text("x"); (dl/"backup-codes.txt").write_text("s")
            awm.main(["ingest",str(root),str(dl)])
            h=awm_ext.handoff_data(root,"demo",from_tool="a",to_tool="b",note="状态",next_steps="下一步")
            self.assertTrue(h["ok"]); text=Path(h["path"]).read_text()
            self.assertIn("demo-a.md",text); self.assertNotIn("backup-codes",text)
            awm_ext.quota_record_data(root,"search",items=10,chars=2000)
            q=awm_ext.quota_data(root); self.assertGreaterEqual(q["tokens_saved_est"],1000)
            self.assertFalse(awm_ext.handoff_data(root,"不存在")["ok"])
if __name__=="__main__": unittest.main()
