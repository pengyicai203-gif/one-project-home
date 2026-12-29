"""Fixed arithmetic experiments only. No live index, tokenizer or model."""
import sys
from pathlib import Path

# -I ignores the working directory. Explicitly use only the adjacent prototype.
HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE))
from awm_planner import parse, plan


def matrix():
    data = parse((HERE / "examples/m2-8b.json").read_bytes())
    for label, layers, weight in (("4B", 36, "2.5GB"), ("8B", 36, "5.03GB"), ("14B", 40, "9GB")):
        data["model"]["layers"] = layers
        data["model"]["weights"]["size"] = weight
        for ctx, slots, dtype in [(4096, 1, "f16"), (8192, 1, "f16"), (16384, 1, "f16"),
                                  (32768, 1, "f16"), (8192, 2, "f16"), (8192, 1, "q8_0")]:
            data["task"] = {"context": ctx, "parallel": slots, "kv_dtype": dtype}
            r = plan(data)
            p = r["candidates"][0]["pools_B"]["unified"]
            yield (label, ctx, slots, dtype, p["kv"], p["required"], p["margin"], r["status"])


def embedding_mock(batch=8):
    """Synthetic IDs. Compare metadata decisions and counts, not HTTP or model output."""
    if type(batch) is not int or not 1 <= batch <= 64:
        raise ValueError("batch must be in 1..64")
    # Every row is an eligible, short, distinct synthetic snippet. One query per run.
    current = ("space-a", "model-b", 512, "recipe-1")
    old = ("space-a", "model-a", 512, "recipe-1")
    records = [(i, ("text", i), ("text", i) if i < 87 else None,
                current if i < 80 else old) for i in range(100)]
    text_only_misses = [i for i, text, cached, _ in records if text != cached]
    misses = [i for i, text, cached, revision in records if (text, current) != (cached, revision)]
    batches = [misses[i:i + batch] for i in range(0, len(misses), batch)]
    return {"text_only_calls": 1 + len(text_only_misses),
            "stale_hits": len(misses) - len(text_only_misses),
            "versioned_single_calls": 1 + len(misses),
            "versioned_batch_calls": 1 + len(batches), "batches": batches}


if __name__ == "__main__":
    print("Q4_K_M 模拟 | 每路上下文 | 路数 | KV类型 | KV GiB | 总需求 GiB | 余量 GiB | 状态")
    for label, ctx, slots, dtype, kv, need, margin, status in matrix():
        print(f"{label:>3} {ctx:>6} {slots} {dtype:>4} {kv/2**30:7.3f} "
              f"{need/2**30:7.3f} {margin/2**30:7.3f} {status}")
    print("合成索引请求计数，未调用引擎", embedding_mock())
