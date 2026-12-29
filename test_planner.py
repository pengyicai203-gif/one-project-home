"""All fixtures are anonymous and synthetic. Run with python3 -I -B -S test_planner.py."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE))
from awm_planner import Invalid, LIMIT, parse, plan, size
from planner_scenarios import embedding_mock, matrix


def sample(name="cpu"):
    return parse((HERE / "examples" / (name + ".json")).read_bytes())


def primary(data):
    return plan(data)["candidates"][0]


class BudgetTests(unittest.TestCase):
    def test_cpu_pass_pure_repeatable(self):
        data = sample()
        before = copy.deepcopy(data)
        r = plan(data)
        self.assertEqual((r["status"], r["first_pass_index"], r["action"]), ("pass", 0, "none"))
        self.assertIsNone(r["evidence"]["ttft_ms"])
        self.assertIsNone(r["evidence"]["tokens_per_s"])
        self.assertEqual(r, plan(data))
        self.assertEqual(data, before)

    def test_unified_one_pool_gqa(self):
        r = plan(sample("m2-8b"))
        self.assertEqual(r["status"], "review")
        pools = r["candidates"][0]["pools_B"]
        self.assertEqual(list(pools), ["unified"])
        self.assertEqual(pools["unified"]["budget"], 10 * 2**30)
        self.assertEqual(pools["unified"]["required"], 5281500000 + 1152 * 2**20 + 2 * 2**30)
        self.assertEqual(pools["unified"]["capacity_context_per_slot"], 22436)
        self.assertIsNone(r["evidence"]["storage"]["one_sequential_read_ms"])

    def test_discrete_shortfall_cpu_is_alternative_only(self):
        r = plan(sample("discrete"))
        gpu, cpu = r["candidates"]
        self.assertEqual((r["status"], gpu["status"], cpu["status"]), ("reject", "reject", "pass"))
        self.assertEqual(gpu["pools_B"]["vram"]["margin"], -2**30)
        self.assertEqual(gpu["pools_B"]["ram"]["margin"], 15 * 2**30)
        self.assertEqual(r["first_pass_index"], 1)
        self.assertEqual(r["action"], "none")

    def test_full_gpu_still_needs_host(self):
        d = sample("discrete")
        d["device"]["vram"]["total"] = "24GiB"
        self.assertEqual(primary(d)["status"], "pass")
        d["device"]["ram"]["total"] = "14GiB"
        self.assertEqual(primary(d)["status"], "reject")

    def test_kv_blocks_and_slots(self):
        d = sample("m2-8b")
        for dtype, expected in (("f16", 1152), ("bf16", 1152), ("q8_0", 612), ("q4_0", 324)):
            for n in (1, 2, 3):
                d["task"].update(kv_dtype=dtype, parallel=n)
                self.assertEqual(plan(d)["evidence"]["kv_B"], expected * n * 2**20)
        d["model"]["head_dim"] = 95
        with self.assertRaises(Invalid):
            plan(d)

    def test_missing_values_never_promoted(self):
        for group, key in (("ram", "total"), ("ram", "reserve"), ("ram", "runtime"),
                           ("ram", "committed"), ("model", "weights"), ("model", "context_limit"),
                           ("model", "layers"), ("model", "kv_heads"), ("model", "head_dim")):
            d = sample()
            (d["device"]["ram"] if group == "ram" else d[group])[key] = None
            with self.subTest(key=key):
                self.assertEqual(primary(d)["status"], "review")
                self.assertIsNone(plan(d)["first_pass_index"])
        d = sample()
        d["model"]["attention"] = "other"
        self.assertIsNone(plan(d)["evidence"]["kv_B"])
        self.assertEqual(primary(d)["status"], "review")

    def test_weight_upper_bound_and_round_up(self):
        d = sample()
        d["model"]["weights"] = {"source": "estimate", "size": "101B"}
        self.assertIsNone(plan(d)["evidence"]["weight_upper_B"])
        self.assertEqual(primary(d)["status"], "review")
        d["model"]["weights"]["error_pct"] = 5
        self.assertEqual(plan(d)["evidence"]["weight_upper_B"], 107)
        d["model"]["weights"].update(size="3.5GiB", error_pct=10)
        self.assertEqual(primary(d)["status"], "reject")

    def test_threshold_and_pressure(self):
        d = sample()
        d["device"]["ram"]["committed"] = "1.8125GiB"
        self.assertEqual(primary(d)["status"], "review")  # exactly zero left
        d["device"]["ram"]["committed"] = "2GiB"
        self.assertEqual(primary(d)["status"], "reject")
        d = sample()
        for state in ("hot", "busy", "pressure", "unknown"):
            d["device"]["state"] = state
            self.assertEqual(primary(d)["status"], "review" if state == "unknown" else "reject")

    def test_context_or_model_not_available(self):
        d = sample()
        d["task"]["context"] = 8193
        self.assertEqual(primary(d)["status"], "reject")
        d = sample()
        d["engines"] = []
        self.assertEqual(plan(d)["status"], "reject")
        self.assertIsNone(plan(d)["first_pass_index"])

    def test_permission_and_compatibility(self):
        for field, val in (("local", "unknown"), ("local", "no"), ("support", "no"),
                           ("name", "mlx-lm"), ("backend", "cuda")):
            d = sample()
            d["engines"][0][field] = val
            self.assertEqual(primary(d)["status"], "reject")
        d = sample()
        d["engines"][0]["support"] = "unknown"
        self.assertEqual(primary(d)["status"], "review")
        d["model"]["license"] = "unknown"
        self.assertEqual(primary(d)["status"], "reject")

    def test_storage_nas_offline_bandwidth(self):
        d = sample()
        self.assertEqual(plan(d)["evidence"]["storage"]["one_sequential_read_ms"], 1074)
        d["storage"]["kind"] = "nas"
        self.assertEqual(primary(d)["status"], "reject")
        self.assertIsNone(plan(d)["evidence"]["storage"]["one_sequential_read_ms"])
        d["storage"].update(kind="external_ssd", online="no")
        self.assertEqual(primary(d)["status"], "reject")
        self.assertFalse(plan(d)["evidence"]["storage"]["hot_stream"])

    def test_unit_validation(self):
        self.assertEqual(size("1GB"), 1000000000)
        self.assertEqual(size("1GiB"), 1073741824)
        self.assertEqual(size("1.5GiB/s", rate=True), 1610612736)
        for v in ("2G", "-1MB", "0B", "1GiB/s", "1GBps", "1.1B", "0.1GiB", True, 2, {}, "1e9B"):
            with self.assertRaises(Invalid):
                size(v)
        for v in ("0B/s", "1Gb/s", "2GB"):
            with self.assertRaises(Invalid):
                size(v, rate=True)

    def test_malformed_private_and_numeric_inputs(self):
        for blob in (b'{"x": 1, "x": 2}', b'{"n": 1.1}', b'NaN', b'Infinity', b'1e9',
                     b'9' * 50, b' ' * 32769, b'\xff', b'[' * 2000, b'{'):
            with self.assertRaises(Invalid):
                parse(blob)
        d = sample()
        for bad in (True, 0, -1, 2**60, "12", None, []):
            d["task"]["context"] = bad
            with self.assertRaises(Invalid):
                plan(d)
        d = sample()
        d["model"]["path"] = "private-marker"
        with self.assertRaises(Invalid) as ctx:
            plan(d)
        self.assertNotIn("private-marker", str(ctx.exception))

    def test_conflicting_pools_and_overflow(self):
        for name in ("cpu", "m2-8b"):
            d = sample(name)
            d["device"]["vram"] = d["device"]["ram"]
            with self.assertRaises(Invalid):
                plan(d)
        d = sample("discrete")
        del d["device"]["vram"]
        with self.assertRaises(Invalid):
            plan(d)
        d = sample()
        d["model"].update(layers=1024, kv_heads=1024, head_dim=4096)
        d["task"].update(context=2**22, parallel=256)
        with self.assertRaises(Invalid):
            plan(d)
        d = sample()
        d["model"]["weights"]["size"] = str(LIMIT) + "B"
        with self.assertRaises(Invalid):
            plan(d)

    def test_matrix_matches_independent_examples(self):
        rows = list(matrix())
        self.assertEqual(len(rows), 18)
        self.assertEqual(sum(x[-1] == "reject" for x in rows), 7)
        self.assertEqual(rows[7][5], 8636943200)
        self.assertEqual(rows[13][5], 9450000000 + 13 * 2**28)

    def test_mock_embedding_invalidation_and_batch_coverage(self):
        mock = embedding_mock()
        self.assertEqual((mock["text_only_calls"], mock["stale_hits"]), (14, 7))
        self.assertEqual((mock["versioned_single_calls"], mock["versioned_batch_calls"]), (21, 4))
        self.assertEqual(sum(mock["batches"], []), list(range(80, 100)))
        self.assertEqual(embedding_mock(1)["versioned_batch_calls"], 21)

    def test_cli_exits_and_redaction(self):
        for fixture, code in (("cpu", 0), ("m2-8b", 1), ("nas", 2), (None, 3)):
            blob = (json.dumps(sample(fixture)).encode() if fixture else b'{"private-marker": 1}')
            p = subprocess.run([sys.executable, "-I", "-B", "-S", str(HERE / "awm_planner.py"), "--json"],
                               input=blob, capture_output=True, timeout=5)
            self.assertEqual(p.returncode, code)
            self.assertEqual(p.stderr, b"")
            self.assertNotIn(b"private-marker", p.stdout)
            self.assertEqual(json.loads(p.stdout)["status"], ("pass", "review", "reject", "invalid")[code])


if __name__ == "__main__":
    unittest.main(verbosity=2)
