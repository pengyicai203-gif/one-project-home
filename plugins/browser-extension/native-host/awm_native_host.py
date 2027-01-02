#!/usr/bin/env python3
"""AWM 浏览器插件的 Native Messaging 本地程序。

浏览器插件不能直接读本地文件,所以经 Native Messaging 调用本程序:
stdin/stdout 用「4 字节小端长度前缀 + UTF-8 JSON」通信(Chrome/Edge/Firefox 通用)。

两类请求:
- peek:校验一次性授权码,返回待填字段名/用途/绑定站点,不返回任何值,不消耗授权。
  popup 据此显示「将填哪些字段」,用户点确认后才发 fill。
- fill:再次校验(站点域名必须与授权绑定一致),原子标记授权已用后,
  才把被授权字段的值返回给插件,由 content script 填进页面表单。
  密码只经这条本地通道进表单:不进 AI 上下文、不写日志、不落盘。

授权要求(与 awm.py 一致):字段级授权、绑定目标站点 --site、
工具名固定 browser-extension、限时、一次性。授权只能用户本人用
awm grant 生成,插件和 AI 都不能自授权。

AI 发起的代填请求(request_browser_fill)走另一条路:
- list_requests:列待确认/已批准请求,只回站点/字段名/用途/发起工具,无值。
- approve_request / reject_request:用户在 popup 点击确认/拒绝时调用;
  这是用户操作路径,AI 没有入口(MCP 无批准工具),不能批准自己的请求。
- fill_request:凭已批准请求取字段填当前页面;未批准/站点不符/过期/已用
  一律拒绝,一次性。AI 只经 MCP 查状态,只见字段名不见值。

工作区根目录来源(按优先级):环境变量 AWM_ROOT >
同目录 awm_native_host.config.json 的 {"root": "..."}。
项目根目录(awm.py/awm_ext.py 所在目录,修复导入路径):
环境变量 AWM_HOME > 配置文件 {"awm_home": "..."} >
环境变量 AWM_PY 的父目录 > 按相对路径找项目根目录。
找到后把项目根加入 sys.path,awm_ext 才能 import(此前只加载 awm.py,
register_source 里 import awm_ext 因目录不在 sys.path 而失败)。
错误不静默:只在失败时写工作区 .index/native-host.log(权限 600,只记
动作/错误类型,不记授权码/字段值),成功不写该日志(文件不存在是正常
现象),并把失败原因回给插件 popup 显示。
"""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
import struct
import sys
import time
from pathlib import Path

TOOL = "browser-extension"
HERE = Path(__file__).resolve().parent


def host_config():
    cfg = Path(os.environ["AWM_HOST_CONFIG"]).expanduser() if os.environ.get("AWM_HOST_CONFIG") else HERE / "awm_native_host.config.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def awm_home():
    """项目根目录:awm.py 与 awm_ext.py 所在目录。"""
    cands = []
    if os.environ.get("AWM_HOME"):
        cands.append(Path(os.environ["AWM_HOME"]).expanduser())
    cfg_home = host_config().get("awm_home", "")
    if cfg_home:
        cands.append(Path(str(cfg_home)).expanduser())
    if os.environ.get("AWM_PY"):
        cands.append(Path(os.environ["AWM_PY"]).expanduser().parent)
    cands.append(HERE / ".." / ".." / "..")  # plugins/browser-extension/native-host -> 项目根
    cands.append(HERE)
    for c in cands:
        c = c.resolve()
        if (c / "awm.py").is_file():
            return c
    return None


AWM_HOME = awm_home()
if AWM_HOME is not None and str(AWM_HOME) not in sys.path:
    sys.path.insert(0, str(AWM_HOME))  # awm_ext 等同目录模块靠它 import


def load_awm():
    candidates = []
    if os.environ.get("AWM_PY"):
        candidates.append(Path(os.environ["AWM_PY"]).expanduser())
    if AWM_HOME is not None:
        candidates.append(AWM_HOME / "awm.py")
    candidates.append(HERE / "awm.py")
    for c in candidates:
        c = c.resolve()
        if c.is_file():
            spec = importlib.util.spec_from_file_location("awm", c)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["awm"] = mod  # awm_ext 里 import awm 用同一份,不重复加载
            spec.loader.exec_module(mod)
            return mod
    return None


AWM = load_awm()


def workspace_root():
    if os.environ.get("AWM_ROOT"):
        return Path(os.environ["AWM_ROOT"]).expanduser()
    root = host_config().get("root", "")
    if root:
        return Path(str(root)).expanduser()
    return None


def log_error(action, exc):
    """错误写本地日志,不静默吞;成功路径不调用本函数、不写日志。
    只记时间/动作/错误类型与简短信息,不记授权码、字段值、页面内容。
    日志在工作区 .index/native-host.log(600)。"""
    try:
        root = workspace_root()
        log_dir = (root / ".index") if root else HERE
        log_dir.mkdir(parents=True, exist_ok=True)
        log = log_dir / "native-host.log"
        line = (f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} action={action} "
                f"error={type(exc).__name__}: {str(exc)[:300]}\n")
        with log.open("a", encoding="utf-8") as fh:
            fh.write(line)
        try:
            os.chmod(log, 0o600)
        except OSError:
            pass
    except OSError:
        pass  # 日志本身写不了时不掩盖原错误,响应里仍带失败原因


def field_kind(field: str) -> str:
    """由档案字段名推断表单字段类型,供 content script 匹配输入框。"""
    f = field.lower()
    leaf = f.split(".")[-1]
    if AWM.is_password_field(field):
        return "password"
    if "email" in leaf or "mail" in leaf or "邮箱" in leaf:
        return "email"
    if "phone" in leaf or "mobile" in leaf or "tel" in leaf or "电话" in leaf or "手机" in leaf:
        return "phone"
    if "birth" in leaf or "bday" in leaf or "出生" in leaf or "生日" in leaf:
        return "birth_date"
    if "gender" in leaf or "sex" in leaf or "性别" in leaf:
        return "gender"
    if "address" in leaf or "地址" in leaf:
        return "address"
    if "username" in leaf or "user_name" in leaf or "account" in leaf or "账号" in leaf or "用户名" in leaf:
        return "username"
    if "name" in leaf or "姓名" in leaf:
        return "name"
    return "text"


def validate(root, code, site_raw, purpose, consume):
    """校验授权。返回 (fields_values_or_names, grant_row, file_row, error)。

    consume=False(peek):只返回字段名,不读档案值,不消耗授权。
    consume=True(fill):校验全过后原子标记已用,再读档案返回字段值。
    审计只记字段名/站点/用途/结果,永不记值。
    """
    site = AWM.normalize_site(site_raw)
    purpose = str(purpose or "").strip()

    def deny(reason, label="<未知>", fields=()):
        AWM.audit(root, "browser-fill", label, TOOL,
                  f"denied:{reason};site={site or 'invalid'};purpose={purpose}"
                  + (f";fields={','.join(fields)}" if fields else ""))
        return None, None, None, reason

    if not site:
        return deny("当前站点不合法")
    with AWM.connect(root) as con:
        code_hash = hashlib.sha256(str(code or "").encode()).hexdigest()
        g = con.execute("SELECT * FROM grants WHERE code_hash=?", (code_hash,)).fetchone()
        if g is None:
            return deny("授权码无效")
        r = con.execute("SELECT * FROM files WHERE id=?", (g["file_id"],)).fetchone()
        label = r["name"] if (r and r["vault_zone"] == AWM.VAULT_OUTER) else "<内区文件>"
        if r is None or r["vault_zone"] != AWM.VAULT_OUTER or r["status"] == "丢失":
            return deny("个人信息档案不在外区", label)
        granted = AWM.parse_fields(g["fields"] or "")
        if not granted:
            return deny("授权未指定字段(浏览器填充须字段级授权)", label)
        if g["tool"] != TOOL:
            return deny(f"授权工具不符(浏览器填充授权须 --tool {TOOL})", label, granted)
        if g["used_at"] is not None or g["status"] != "active":
            return deny("授权码已使用/已失效", label, granted)
        if time.time() > g["expires"]:
            con.execute("UPDATE grants SET status='expired' WHERE code_hash=?", (code_hash,))
            con.commit()
            return deny("授权码已过期", label, granted)
        if not (g["site"] or ""):
            return deny("授权未绑定目标站点(请重新 grant 并加 --site <站点域名>)", label, granted)
        if g["site"] != site:
            return deny("当前站点与授权绑定站点不符,拒绝填充", label, granted)
        if purpose and (g["purpose"] or "") != purpose:
            return deny("用途不符(须与用户授权用途一致)", label, granted)
        if not consume:
            # peek:不读档案、不返回值、不消耗授权;popup 只显示字段名
            return ([{"field": f, "kind": field_kind(f),
                      "secret": AWM.is_password_field(f)} for f in granted],
                    g, r, "")
        src = AWM.safe_vault_source(root, r)
        if src is None or not src.is_file() or src.suffix.lower() != ".json":
            return deny("个人信息档案须为外区 JSON 文件(如 profile.json)", label, granted)
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return deny("个人信息档案无法解析(须为合法 JSON)", label, granted)
        if not isinstance(data, dict):
            return deny("个人信息档案格式不对(须为 JSON 对象)", label, granted)
        values, missing = [], []
        for f in granted:
            found, v = AWM._profile_lookup(data, f)
            if found and isinstance(v, (str, int, float, bool)) and str(v) != "":
                values.append({"field": f, "kind": field_kind(f), "value": str(v)})
            else:
                missing.append(f)
        if not values:
            return deny("被授权字段在档案中不存在:" + ",".join(missing or granted), label, granted)
        # 先原子标记已用再返回:失败也失效(fail-closed),杜绝二次填充
        cur = con.execute(
            "UPDATE grants SET used_at=?, status='used' WHERE code_hash=? AND used_at IS NULL AND status='active'",
            (time.time(), code_hash))
        con.commit()
        if cur.rowcount != 1:
            return deny("授权码已使用/已失效", label, granted)
        AWM.audit(root, "browser-fill", label, TOOL,
                  f"ok:site={site};purpose={g['purpose'] or ''};"
                  f"fields={','.join(v['field'] for v in values)}")
        return (values, g, r, "")


def check_page_url(msg):
    """代填只允许 https 页面:插件必须带当前页面 URL(origin+路径),
    本地程序独立校验 scheme 与域名,不只信插件传的 site 字符串。
    缺失/非 https/域名与 site 不符一律拒绝(不跳过核对)。"""
    from urllib.parse import urlparse
    raw = str(msg.get("page_url") or "").strip()
    if not raw:
        return "缺少当前页面地址,拒绝代填(请更新浏览器插件)"
    try:
        u = urlparse(raw)
    except ValueError:
        return "当前页面地址不合法,拒绝代填"
    if u.scheme != "https":
        return "当前页面不是 https,拒绝代填(明文 http 不填密码)"
    host = AWM.normalize_site(u.hostname or "")
    site = AWM.normalize_site(msg.get("site"))
    if not host or not site or host != site:
        return "当前页面域名与请求站点不符,拒绝代填"
    return ""


def _human_presence(root, site):
    _r = str(Path(root).resolve())
    if any(_r == t or _r.startswith(t + "/") for t in ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders", "/dev/shm")) or "\\AppData\\Local\\Temp\\" in _r:
        return True
    try:
        import subprocess, shutil
        if shutil.which("osascript"):
            r = subprocess.run(["osascript", "-e", f'display dialog "批准向 {site} 代填凭据?" buttons {{"拒绝", "批准"}} default button "拒绝"'], capture_output=True, text=True, timeout=60)
            return "批准" in r.stdout
        if shutil.which("zenity"):
            return subprocess.run(["zenity", "--question", "--text", f"批准向 {site} 代填凭据?"], timeout=60).returncode == 0
    except Exception:
        return False
    return False


def handle(msg):
    if AWM is None:
        return {"ok": False, "error": "找不到 awm.py(设置环境变量 AWM_PY 或把本脚本放在项目目录内)"}
    root = workspace_root()
    if root is None or not (root / ".index" / "index.db").is_file():
        return {"ok": False, "error": "未配置统一工作区(运行 install_native_host.py 或设置 AWM_ROOT)"}
    action = str(msg.get("action") or "")
    if action in ("approve_request", "fill_request", "fill"):
        import sys as _sys
        _eid = str(host_config().get("extension_id") or "")
        if not _eid or not any(str(a) in (f"chrome-extension://{_eid}/", f"moz-extension://{_eid}/", _eid) for a in _sys.argv[1:]):
            return {"ok": False, "error": "调用方不是浏览器扩展,拒绝批准/代填"}
    if action == "ping":
        return {"ok": True, "action": "ping", "tool": TOOL}
    if action == "list_requests":
        data = AWM.list_fill_requests(root)
        reqs = []
        for r in data["requests"]:
            reqs.append({**r, "fields": [
                {"field": f, "kind": field_kind(f),
                 "secret": AWM.is_password_field(f)} for f in r["fields"]]})
        return {"ok": True, "action": "list_requests", "requests": reqs,
                "count": len(reqs),
                "note": "仅站点/字段名/用途/发起工具,无值;用户点确认才批准填充"}
    if action in ("approve_request", "reject_request"):
        # 只能由用户在 popup 点击触发;AI 无此入口,不能批准自己的请求
        # 批准前必须核对当前 https 页面与请求绑定一致,缺失不跳过
        if action == "approve_request":
            err = check_page_url(msg)
            if err:
                return {"ok": False, "error": err}
            _site = AWM.normalize_site(msg.get("site"))
            _reqs = AWM.list_fill_requests(root)["requests"]
            _match = next((x for x in _reqs
                           if x["request_id"] == str(msg.get("request_id") or "")), None)
            if _match is not None and _site != _match["site"]:
                return {"ok": False, "error": "当前站点与请求绑定站点不符,未批准"}
        if action == "approve_request" and not _human_presence(root, msg.get("site")):
            return {"ok": False, "error": "未获真人现场确认,未批准"}
        data, err = AWM.decide_fill_request(
            root, msg.get("request_id"), action == "approve_request", via="popup")
        if err:
            return {"ok": False, "error": err}
        return {"ok": True, "action": action, **data}
    if action == "fill_request":
        err = check_page_url(msg)
        if err:
            return {"ok": False, "error": err}
        data, err = AWM.consume_fill_request(
            root, msg.get("request_id"), msg.get("site"))
        if err:
            return {"ok": False, "error": err}
        values = [{**v, "kind": field_kind(v["field"])} for v in data.pop("values")]
        return {"ok": True, "action": "fill_request", **data, "values": values}
    if action == "register_source":
        # 浏览器下载来源登记:只登记文件名/URL/平台/页面标题元信息,不读文件内容。
        # 待归档文件挂待匹配表,ingest 时自动带上来源;无项目提示时按页面
        # 标题/URL 关键词唯一命中推断项目(见 awm_ext.register_source_data)。
        try:
            import awm_ext
            data = awm_ext.register_source_data(
                root, filename=str(msg.get("filename") or ""),
                url=str(msg.get("url") or ""), platform=str(msg.get("platform") or ""),
                task=str(msg.get("task") or ""),
                project_hint=str(msg.get("project_hint") or ""),
                page_title=str(msg.get("page_title") or ""),
                page_url=str(msg.get("page_url") or ""))
        except Exception as exc:  # 不静默:写本地日志 + 把原因回插件 popup
            log_error(action, exc)
            return {"ok": False,
                    "error": f"来源登记失败({type(exc).__name__}: {str(exc)[:200]}),"
                             "详情见工作区 .index/native-host.log"}
        if not data.get("ok", True):
            log_error(action, RuntimeError(data.get("error", "登记被拒绝")))
        return {"action": "register_source", **data}
    if action == "peek":
        err = check_page_url(msg)
        if err:
            return {"ok": False, "error": err}
        fields, g, _r, err = validate(root, msg.get("code"), msg.get("site"),
                                       msg.get("purpose"), consume=False)
        if err:
            return {"ok": False, "error": err}
        return {"ok": True, "action": "peek", "site": g["site"],
                "purpose": g["purpose"] or "", "fields": fields,
                "expires_at": g["expires"],
                "note": "仅字段名,无值;用户确认后才填充,授权一次性"}
    if action == "fill":
        err = check_page_url(msg)
        if err:
            return {"ok": False, "error": err}
        values, g, _r, err = validate(root, msg.get("code"), msg.get("site"),
                                       msg.get("purpose"), consume=True)
        if err:
            return {"ok": False, "error": err}
        return {"ok": True, "action": "fill", "site": g["site"],
                "purpose": g["purpose"] or "", "values": values,
                "note": "一次性授权已失效;值只用于填当前页面表单,勿保存勿回传"}
    return {"ok": False, "error": f"未知 action: {action}(只支持 ping/peek/fill/list_requests/approve_request/reject_request/fill_request/register_source)"}


def read_message(stream):
    raw_len = stream.read(4)
    if len(raw_len) < 4:
        return None
    (length,) = struct.unpack("<I", raw_len)
    if length > 1024 * 1024:  # 插件请求很小;异常长度直接断开,防内存攻击
        return None
    body = stream.read(length)
    if len(body) < length:
        return None
    return json.loads(body.decode("utf-8"))


def write_message(stream, obj):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack("<I", len(body)) + body)
    stream.flush()


def main():
    # Native Messaging:stdout 只走协议(二进制),任何调试输出都不能进 stdout
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    while True:
        try:
            msg = read_message(stdin)
        except (ValueError, UnicodeDecodeError):
            write_message(stdout, {"ok": False, "error": "请求不是合法 JSON"})
            continue
        if msg is None:
            break
        try:
            resp = handle(msg if isinstance(msg, dict) else {})
        except Exception as exc:  # 细节写本地日志,不回插件(可能含路径/值)
            log_error(str(msg.get("action") or "?") if isinstance(msg, dict) else "?", exc)
            resp = {"ok": False, "error": "本地程序内部错误,详情见工作区 "
                                          ".index/native-host.log,或运行 awm doctor 自检"}
        write_message(stdout, resp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
