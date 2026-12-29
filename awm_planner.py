"""Offline capacity advisor. Pure plan(dict), no probes or engine calls."""
import json
import re
import sys
from pathlib import Path

LIMIT = 2**53 - 1  # exact integers in downstream JSON/JavaScript
MAX_INPUT = 32768
UNITS = {"B": 1, "MB": 10**6, "GB": 10**9, "MiB": 2**20, "GiB": 2**30}
FORMATS = {"llama.cpp": "gguf", "mlx-lm": "mlx", "ollama": "ollama"}
BLOCKS = {"f16": (1, 2), "bf16": (1, 2), "q8_0": (32, 34), "q4_0": (32, 18)}
STATES = {"pass": "通过静态预算", "review": "需要核实", "reject": "拒绝当前方案"}
NOTICE = "仅作离线估算，未检测设备、运行模型或更改设置。容量通过不保证能运行、质量或速度。"


class Invalid(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise Invalid(message)


def fields(obj, required, optional=""):
    need = set(required.split())
    check(type(obj) is dict and need <= obj.keys() <= need.union(optional.split()),
          "对象类型不对、缺字段或含未允许的字段")


def choice(value, allowed):
    check(type(value) is str and value in allowed, "不支持的枚举值")
    return value


def integer(value, high=LIMIT, low=1):
    check(type(value) is int and low <= value <= high, "整数越界或类型不符")
    return value


def size(value, zero=False, rate=False):
    if value is None:
        return None
    check(type(value) is str, "容量和速率需要显式单位")
    match = re.fullmatch(r"(0|[1-9][0-9]{0,15})(?:\.([0-9]{1,9}))?(B|MB|GB|MiB|GiB)"
                         + ("/s" if rate else ""), value)
    check(match, "无效容量或带宽单位")
    whole, fraction, unit = match.groups()
    digits = fraction or ""
    n, rem = divmod(int(whole + digits) * UNITS[unit], 10**len(digits))
    check(rem == 0, "必须能精确表示为整字节")
    return integer(n, low=0 if zero else 1)


def parse_pool(raw):
    fields(raw, "total reserve committed runtime")
    pool = {k: size(raw[k], zero=(k == "committed"))
            for k in ("total", "reserve", "committed", "runtime")}
    t, r, c = pool["total"], pool["reserve"], pool["committed"]
    if t is not None and r is not None:
        check(r <= t, "保留量超过总量")
    pool["budget"] = None if None in (t, r, c) else integer(max(0, t - r - c), low=0)
    return pool


def weights(raw):
    if raw is None:
        return None, None, "unknown", None
    fields(raw, "source size", "error_pct")
    source = choice(raw["source"], ("actual", "estimate"))
    base = size(raw["size"])
    check(base is not None, "权重未知请填 null")
    if source == "actual":
        check("error_pct" not in raw, "实数文件大小不接受估算误差")
        return base, base, source, 0
    pct = raw.get("error_pct")
    if pct is None:
        return base, None, source, None
    integer(pct, 100, 1)
    return base, integer((base * (100 + pct) + 99) // 100), source, pct


def kv_cost(model, task):
    fields(task, "context parallel kv_dtype")
    ctx = integer(task["context"], 2**22)
    slots = integer(task["parallel"], 256)
    dtype = choice(task["kv_dtype"], BLOCKS)
    layout = choice(model["attention"], ("standard", "other", "unknown"))
    dims = [None if model[k] is None else integer(model[k], cap) for k, cap in
            (("layers", 1024), ("kv_heads", 1024), ("head_dim", 4096))]
    if layout != "standard" or None in dims:
        return None, None
    layers, heads, dim = dims
    group, nbytes = BLOCKS[dtype]
    check(dim % group == 0, "当前 KV 块布局要求 head_dim 对齐")
    per_token = integer(2 * layers * heads * (dim // group) * nbytes)
    return per_token, integer(per_token * ctx * slots)


def inspect_storage(raw, base):
    fields(raw, "kind online", "read_bandwidth")
    kind = choice(raw["kind"], ("internal_ssd", "external_ssd", "nas", "unknown"))
    status = choice(raw["online"], ("yes", "no", "unknown"))
    bandwidth = size(raw.get("read_bandwidth"), rate=True)
    ms = None
    if (status == "yes" and kind in ("internal_ssd", "external_ssd")
            and bandwidth is not None and base is not None):
        ms = integer((base * 1000 + bandwidth - 1) // bandwidth)
    return {"kind": kind, "online": status, "read_Bps": bandwidth,
            "one_sequential_read_ms": ms, "hot_stream": False}


def allocation(pool, weight, kv, slope):
    """All bytes in this pool. No pooling of host RAM and dedicated VRAM."""
    fixed = pool["runtime"]
    need = None if None in (weight, kv, fixed) else integer(weight + kv + fixed)
    budget = pool["budget"]
    margin = None if None in (need, budget) else budget - need
    cap = None
    if slope and None not in (budget, fixed, weight):
        cap = max(0, budget - fixed - weight) // slope
    return {**pool, "weight": weight, "kv": kv, "required": need,
            "margin": margin, "capacity_context_per_slot": cap}


def plan(data):
    fields(data, "schema device model task storage engines")
    integer(data["schema"], 1)
    dev, model, task = data["device"], data["model"], data["task"]
    fields(dev, "platform topology ram state", "vram")
    platform = choice(dev["platform"], ("apple_silicon", "windows", "linux", "other"))
    topology = choice(dev["topology"], ("unified", "cpu", "discrete"))
    check(("vram" in dev) == (topology == "discrete"), "独显须分池，统一内存或 CPU 禁填显存池")
    check(platform != "apple_silicon" or topology == "unified", "Apple Silicon 使用统一内存")
    state = choice(dev["state"], ("normal", "busy", "pressure", "hot", "unknown"))
    ram = parse_pool(dev["ram"])
    vram = parse_pool(dev["vram"]) if topology == "discrete" else None

    fields(model, "format quant weights attention layers kv_heads head_dim context_limit license")
    fmt = choice(model["format"], FORMATS.values())
    quant = choice(model["quant"], ("q4_k_m", "q5_k_m", "q8_0", "f16", "4bit", "8bit", "unknown"))
    license_ok = choice(model["license"], ("yes", "no", "unknown"))
    limit = model["context_limit"]
    if limit is not None:
        integer(limit, 2**22)
    base, upper, source, pct = weights(model["weights"])
    per_token, kv = kv_cost(model, task)
    slope = per_token * task["parallel"] if per_token is not None else None
    storage = inspect_storage(data["storage"], base)
    engines = data["engines"]
    check(type(engines) is list and len(engines) <= 8, "最多 8 个显式引擎候选")

    blocks, warnings, notes = [], [], []
    if state in ("busy", "pressure", "hot"):
        blocks.append("设备繁忙、内存压力或过热，暂停新任务")
    elif state == "unknown":
        warnings.append("运行状态未知")
    if license_ok != "yes":
        blocks.append("模型用途许可未确认，拒绝推荐")
    if limit is None:
        warnings.append("模型与引擎的有效上下文上限未知")
    elif task["context"] > limit:
        blocks.append("超出声明的上下文上限，禁止自动截断")
    if upper is None:
        warnings.append("缺少权重大小或误差上界")
    elif source == "estimate":
        warnings.append("权重来自估算，请用实际制品字节数复核")
    if quant == "unknown":
        warnings.append("权重量化格式未知")
    elif ((fmt == "mlx" and quant not in ("4bit", "8bit", "f16"))
          or (fmt == "gguf" and quant in ("4bit", "8bit"))):
        blocks.append("量化标记与本原型的制品格式不匹配")
    if kv is None:
        warnings.append("KV 布局未知或不支持，不能套用标准公式")
    if task["kv_dtype"].startswith("q"):
        warnings.append("量化 KV 需验证后端支持和长上下文质量")
    if storage["kind"] == "nas":
        blocks.append("NAS 只作冷副本，获准后另行暂存并校验本地副本再规划")
    if storage["online"] == "no":
        blocks.append("权重所在存储离线")
    if storage["online"] == "unknown" or storage["kind"] == "unknown":
        warnings.append("存储可用性待确认")
    if storage["one_sequential_read_ms"] is None:
        notes.append("无可用的本地顺读估算，不推算加载时间")
    else:
        notes.append("顺读仅按标称体积除以给定带宽，未含排队、初始化和缺页")
    if not engines:
        blocks.append("没有显式候选，不自动安装或启动")

    candidates = []
    for engine in engines:
        fields(engine, "name backend local support")
        name = choice(engine["name"], FORMATS)
        backend = choice(engine["backend"], ("cpu", "metal", "cuda", "vulkan", "rocm"))
        local = choice(engine["local"], ("yes", "no", "unknown"))
        support = choice(engine["support"], ("yes", "no", "unknown"))
        refuse, caution = list(blocks), list(warnings)
        if local != "yes":
            refuse.append("未确认本机离线执行，拒绝路由")
        if support == "no" or FORMATS[name] != fmt:
            refuse.append("制品格式或声明的运行能力不匹配")
        elif support == "unknown":
            caution.append("引擎版本、后端或任务支持未核实")
        if name == "mlx-lm" and (platform != "apple_silicon" or backend != "metal"
                                 or task["kv_dtype"].startswith("q")):
            refuse.append("本原型只建模 Apple Metal 上的 MLX 浮点 KV")
        if ((backend == "metal" and platform != "apple_silicon")
                or (backend in ("cuda", "vulkan", "rocm") and
                    (topology != "discrete" or platform not in ("linux", "windows")))):
            refuse.append("当前后端与本原型支持的拓扑不匹配")
        if topology == "discrete" and backend != "cpu":
            # A conservative loading scenario with a full host copy during upload.
            pools = {"ram": allocation(ram, upper, 0, None),
                     "vram": allocation(vram, upper, kv, slope)}
        else:
            pools = {("unified" if topology == "unified" else "ram"):
                     allocation(ram, upper, kv, slope)}
        for key, pool in pools.items():
            gap = pool["margin"]
            floor = sum(x for x in (pool["weight"], pool["kv"], pool["runtime"]) if x is not None)
            if pool["budget"] is not None and (pool["budget"] == 0 or floor > pool["budget"]):
                refuse.append(key + " 预算不足，等待释放资源或另提方案")
            elif gap is None:
                caution.append(key + " 预算不完整")
            elif gap * 10 < pool["budget"]:
                caution.append(key + " 剩余不足该池预算的 10%")
        status = "reject" if refuse else "review" if caution else "pass"
        candidates.append({"engine": name, "backend": backend, "status": status,
                           "local": local, "support": support,
                           "pools_B": pools, "blocks": refuse, "warnings": caution})
    # Order is user supplied. A later pass is an alternative, never a switch.
    first = next((i for i, row in enumerate(candidates) if row["status"] == "pass"), None)
    status = candidates[0]["status"] if candidates else "reject"
    if first is not None and first > 0:
        notes.append("存在其他通过预算的候选，切换前须另获批准")
    return {"schema": 1, "status": status, "notice": NOTICE, "estimate_only": True,
            "action": "none", "first_pass_index": first, "candidates": candidates,
            "fallback": "保留用户设置，可继续无模型索引和关键词检索",
            "common_blocks": blocks, "common_warnings": warnings, "notes": notes,
            "evidence": {"platform": platform, "topology": topology, "state": state,
                         "format": fmt, "quant": quant, "license": license_ok,
                         "kv_layout": {k: model[k] for k in ("attention", "layers", "kv_heads", "head_dim")},
                         "weight_source": source, "weight_B": base, "error_pct": pct,
                         "weight_upper_B": upper, "kv_B_per_token_per_slot": per_token,
                         "kv_B": kv, "task": dict(task), "context_limit": limit, "storage": storage,
                         "ttft_ms": None, "tokens_per_s": None}}


def human(result):
    def gib(v):
        return "未知" if v is None else f"{v / 2**30:.3f} GiB"

    e = result["evidence"]
    lines = [STATES[result["status"]] + ("（首选）" if result["candidates"] else "（无候选）"), NOTICE,
             f"权重预算 {gib(e['weight_upper_B'])}，KV {gib(e['kv_B'])}，"
             f"每路 {e['task']['context']} token，共 {e['task']['parallel']} 路，{e['task']['kv_dtype']}"]
    if not result["candidates"]:
        lines.extend(result["common_blocks"] + result["common_warnings"])
    for row in result["candidates"]:
        lines.append(f"{row['engine']} / {row['backend']}  {STATES[row['status']]}")
        for key, pool in row["pools_B"].items():
            lines.append(f"  {key}  需求 {gib(pool['required'])}，预算 {gib(pool['budget'])}，"
                         f"余量 {gib(pool['margin'])}")
            cap = pool["capacity_context_per_slot"]
            if cap is not None and cap < e["task"]["context"]:
                lines.append(f"  该池容量上界每路 {cap} token，保留任务原文，需重新规划")
        lines.extend("  · " + msg for msg in row["blocks"] + row["warnings"])
    ms = e["storage"]["one_sequential_read_ms"]
    if ms is not None:
        lines.append(f"假设完整顺读一次约 {ms} ms，首字延迟与生成速度未知")
    return "\n".join(lines + result["notes"] + [result["fallback"]])


def parse(raw):
    def unique(items):
        result = dict(items)
        check(len(result) == len(items), "JSON 字段重复")
        return result

    def reject_number(_):
        raise Invalid("只接受整数，带小数的容量请用单位字符串")

    def bounded(value):
        check(len(value) <= 16, "数字过长")
        return int(value)

    check(len(raw) <= MAX_INPUT, "输入超过 32 KiB")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                          parse_float=reject_number, parse_constant=reject_number, parse_int=bounded)
    except (RecursionError, UnicodeError, json.JSONDecodeError):
        raise Invalid("JSON 非法、嵌套过深或编码错误") from None


def main(args):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    as_json = "--json" in args
    files = [x for x in args if x != "--json"]
    if files in (["--help"], ["-h"]):
        print("python3 -I -B -S planner.py [--json] < examples/m2-8b.json")
        return 0
    try:
        check(len(files) <= 1 and len(args) == len(files) + int(as_json), "参数错误，请查看 --help")
        if not files or files == ["-"]:
            check(not sys.stdin.isatty(), "请用标准输入提供 JSON")
            raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        else:
            # Only bundled-style JSON under examples/. Other input goes through stdin.
            check(re.fullmatch(r"examples/[a-z0-9_-]+\.json", files[0]), "仅接受 examples 下的 JSON 或标准输入")
            path = Path(__file__).resolve().parent / files[0]
            check(not path.parent.is_symlink() and not path.is_symlink() and path.is_file(), "样例不可读")
            with path.open("rb") as stream:
                raw = stream.read(MAX_INPUT + 1)
        result = plan(parse(raw))
        print(json.dumps(result, ensure_ascii=False, indent=2) if as_json else human(result))
        return {"pass": 0, "review": 1, "reject": 2}[result["status"]]
    except (Invalid, OSError) as exc:
        msg = str(exc) if isinstance(exc, Invalid) else "输入或输出失败"
        print(json.dumps({"status": "invalid", "error": msg}, ensure_ascii=False) if as_json else msg)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
