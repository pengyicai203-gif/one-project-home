#!/usr/bin/env python3
"""属性测试 + 模糊测试(测试工程师新增,只测不改生产代码)。

属性:随机输入下不变量恒成立——pack_context 不超预算/去重/幂等,
translate_v2 不崩且信封形状稳定,校验函数对任意字符串返回 dict 不抛异常。
模糊:随机字节/畸形 JSON/控制字符喂解析入口,不崩不挂(每轮有界)。
固定种子可复现;失败打印最小反例。
"""
import json
import random
import string
import sys
import time

from awm_optimize import (entity_verifier, pack_context, prefix_cache_key,
                          self_consistency, validate_enum, validate_output)
from awm_pipeline import run_task
from awm_prompt import detect_task, translate_v2

RNG = random.Random(20261230)
WORDS = ["报销", "发票", "审批单", "会议", "预算", "上线", "回滚", "bug",
         "config.json", "数据丢失", "界面", "卡顿", "hello", "ERROR",
         "数据库", "超时", "通知", "放假", "🎉", "", " ", "\n", "\x00"]


def rand_text(max_words=12):
    return "".join(RNG.choice(WORDS) for _ in range(RNG.randint(0, max_words)))


def test_pack_properties(rounds=300):
    for i in range(rounds):
        chunks = [rand_text() for _ in range(RNG.randint(0, 20))]
        if chunks and RNG.random() < 0.5:  # 注入重复
            chunks += [chunks[0]] * RNG.randint(1, 3)
        budget = RNG.choice([0, 1, 8, 50, 500, 4000])
        r = pack_context(chunks, rand_text(4), token_budget=budget)
        assert r["tokens_used"] <= max(budget, 0), (i, r, budget)
        stripped = [c.strip() for c in r["kept"]]
        assert len(stripped) == len(set(stripped)), ("去重失效", i, r)
        assert all(c in chunks for c in r["kept"]), ("kept 不是子集", i)
        # 幂等:对 kept 再打包,内容集合不变
        r2 = pack_context(r["kept"], "", token_budget=10 ** 9)
        assert set(r2["kept"]) == set(r["kept"]), ("不幂等", i)
        assert 0 <= r["saved_ratio"] <= 1, (i, r)
    # None/空块不崩
    assert pack_context([None, "", "发票"], "发票")["kept"] == ["发票"]
    assert pack_context(None, "x")["kept"] == []
    print(f"pack properties ok ({rounds} rounds)")


def test_translate_properties(rounds=300):
    tasks = set()
    for i in range(rounds):
        text = rand_text() or "帮我看看"
        r = translate_v2(text)
        assert isinstance(r, dict) and r.get("prompt"), (i, text, r)
        assert r.get("task"), (i, r)
        tasks.add(r["task"])
        assert detect_task(text) == r["task"], (i, text)
    print(f"translate properties ok ({rounds} rounds, tasks={sorted(tasks)})")


def test_validate_properties(rounds=300):
    for i in range(rounds):
        s = rand_text()
        if RNG.random() < 0.3:
            s = json.dumps({RNG.choice(["need", "category", "x"]): rand_text(3)},
                           ensure_ascii=False)
        for fn, args in [(validate_output, (s, ["need"])),
                         (validate_enum, (s, "category", ["bug", "功能"])),
                         (entity_verifier, (s, [rand_text(2)]))]:
            r = fn(*args)
            assert isinstance(r, dict) and "ok" in r, (fn.__name__, i, s, r)
    # 一致性:合法 JSON+键齐必过;枚举内必过、枚举外必拦
    assert validate_output('{"need": []}', ["need"])["ok"]
    assert validate_enum('{"category": "bug"}', "category", ["bug"])["ok"]
    assert not validate_enum('{"category": "边界案例"}', "category", ["bug"])["ok"]
    assert self_consistency([])["ok"] is False
    assert prefix_cache_key("a", "b") == prefix_cache_key("a", "b")
    assert prefix_cache_key("a", "b") != prefix_cache_key("a", "c")
    print(f"validate properties ok ({rounds} rounds)")


def test_fuzz(rounds=500):
    start = time.time()
    for i in range(rounds):
        kind = RNG.randint(0, 4)
        if kind == 0:
            s = bytes(RNG.randint(0, 255) for _ in range(RNG.randint(0, 200))
                      ).decode("utf-8", "ignore")
        elif kind == 1:
            s = "".join(RNG.choice(string.printable + "{}[]\"':,")
                        for _ in range(RNG.randint(0, 200)))
        elif kind == 2:
            s = '{"need": ' + rand_text(3)  # 截断 JSON
        elif kind == 3:
            s = "\x00\x01\x1b[31m" + rand_text() + "🎉" * RNG.randint(0, 20)
        else:
            s = "长" * RNG.randint(0, 5000)
        for fn, args in [(validate_output, (s, ["need", "category"])),
                         (validate_enum, (s, "category", ["bug"])),
                         (detect_task, (s,)),
                         (translate_v2, (s or "x",))]:
            r = fn(*args)
            assert r is not None, (fn.__name__, i)
        r = run_task(s, [s, None, ""], ["发票"])  # 零模型路径
        assert isinstance(r, dict) and "ok" in r, (i, r)
    elapsed = time.time() - start
    assert elapsed < 60, f"fuzz 太慢疑似挂起 {elapsed:.1f}s"
    print(f"fuzz ok ({rounds} rounds, {elapsed:.1f}s)")


if __name__ == "__main__":
    test_pack_properties()
    test_translate_properties()
    test_validate_properties()
    test_fuzz()
    print("property+fuzz ok")
    sys.exit(0)
