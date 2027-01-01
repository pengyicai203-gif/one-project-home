// AWM 填充助手 popup:显示当前站点、AI 发起的待确认代填请求和待填字段名
// (不显示值),用户点「确认填充」才批准并填充。popup 永不接触字段值;
// AI 不能批准自己的请求,批准只能在这里点击或用户 CLI approve。
"use strict";

const api = typeof browser !== "undefined" ? browser : chrome;
const $ = (id) => document.getElementById(id);
let peeked = null; // {site, purpose, fields:[{field,kind,secret}]}

const KIND_LABEL = {
  email: "邮箱", username: "用户名", password: "密码", phone: "电话",
  name: "姓名", birth_date: "出生日期", gender: "性别", address: "地址", text: "文本",
};

function setStatus(text, cls) {
  const el = $("status");
  el.textContent = text || "";
  el.className = cls || "";
}

function send(msg) {
  return new Promise((resolve) => {
    api.runtime.sendMessage(msg, (resp) => {
      const err = api.runtime.lastError;
      resolve(err ? { ok: false, error: err.message } : (resp || { ok: false, error: "无响应" }));
    });
  });
}

async function showSite() {
  // 显示完整 https://域名/路径(不带参数),让用户核对是不是真登录页,
  // 防同域假表单/钓鱼路径蒙混;http 明文页明确标不能代填。
  try {
    const tabs = await api.tabs.query({ active: true, currentWindow: true });
    const tab = tabs && tabs[0];
    if (!tab || !tab.url) { $("site").textContent = "(不是普通网页)"; return; }
    const u = new URL(tab.url);
    if (u.protocol === "https:") {
      $("site").textContent = u.origin + u.pathname;
    } else if (u.protocol === "http:") {
      $("site").textContent = "http://" + u.host + u.pathname +
        " (明文 http,不能代填,请打开 https 页面)";
    } else {
      $("site").textContent = "(不是普通网页)";
    }
  } catch (_) {
    $("site").textContent = "(读取失败)";
  }
}

$("peekBtn").addEventListener("click", async () => {
  const code = $("code").value.trim();
  peeked = null;
  $("fillBtn").disabled = true;
  $("fields").style.display = "none";
  if (!code) { setStatus("先粘贴授权码。授权码由你本人运行 awm grant 生成。", "error"); return; }
  setStatus("正在向本地程序校验授权…");
  const resp = await send({ type: "awm-peek", code });
  if (resp.page_url) $("site").textContent = resp.page_url;
  if (!resp.ok) { setStatus("拒绝:" + resp.error, "error"); return; }
  peeked = resp;
  const ul = $("fields");
  ul.innerHTML = "";
  for (const f of resp.fields || []) {
    const li = document.createElement("li");
    const left = document.createElement("span");
    left.textContent = f.field + "(" + (KIND_LABEL[f.kind] || f.kind) + ")";
    const right = document.createElement("span");
    right.textContent = f.secret ? "••••••" : "将填充";
    if (f.secret) right.className = "secret";
    li.append(left, right);
    ul.appendChild(li);
  }
  ul.style.display = "block";
  $("fillBtn").disabled = false;
  setStatus("用途:" + (resp.purpose || "(未注明)") +
    "\n核对站点和字段无误后,点「确认填充」。授权用一次即失效。");
});

$("fillBtn").addEventListener("click", async () => {
  if (!peeked) return;
  const code = $("code").value.trim();
  $("fillBtn").disabled = true;
  setStatus("正在填充…");
  const resp = await send({
    type: "awm-fill-request", code, purpose: peeked.purpose || "",
  });
  peeked = null;
  $("code").value = ""; // 授权码用完即清,不留在 popup 里
  if (!resp.ok) { setStatus("填充失败:" + resp.error, "error"); return; }
  let text = "已填充字段:" + ((resp.filled || []).join("、") || "(无)");
  if ((resp.notFound || []).length) {
    text += "\n页面上没找到对应输入框:" + resp.notFound.join("、") + "(请手动填写)";
  }
  text += "\n一次性授权已失效。请核对页面内容后再提交;验证码需本人完成。";
  setStatus(text, "ok");
});

showSite();

// 最近一次下载来源登记:成功显示推断项目,失败显示原因(不再静默)
async function loadSourceStatus() {
  const resp = await send({ type: "awm-source-status" });
  const last = resp && resp.lastSource;
  if (!last) return;
  const el = $("sourceStatus");
  el.style.display = "block";
  if (last.ok) {
    el.textContent = "最近下载来源登记:已登记 " + (last.filename || "") +
      (last.inferred_project
        ? ",按页面标题推断归到「" + last.inferred_project + "」"
        : last.project_hint ? ",将归到「" + last.project_hint + "」" : "");
  } else {
    el.textContent = "最近下载来源登记失败:" + (last.filename || "") + " " +
      (last.error || "") + "(文件本身不受影响,归档时可能进待归类)";
    el.style.color = "#b91c1c";
  }
}
loadSourceStatus();

// ---- AI 发起的代填请求:列表只含站点/字段名/用途/工具,无值 ----
async function loadRequests() {
  const box = $("requests");
  const resp = await send({ type: "awm-list-requests" });
  const currentSite = resp.site || "";
  if (resp.page_url) $("site").textContent = resp.page_url;
  box.innerHTML = "";
  if (!resp.ok) {
    const p = document.createElement("p");
    p.id = "reqEmpty";
    p.textContent = "读取请求失败:" + resp.error;
    box.appendChild(p);
    return;
  }
  const reqs = resp.requests || [];
  if (!reqs.length) {
    const p = document.createElement("p");
    p.id = "reqEmpty";
    p.textContent = "暂无待确认请求。AI 发起 request_browser_fill 后会出现在这里。";
    box.appendChild(p);
    return;
  }
  for (const r of reqs) {
    const div = document.createElement("div");
    div.className = "req";
    const meta = document.createElement("div");
    meta.className = "meta";
    const fieldText = (r.fields || []).map((f) =>
      f.field + "(" + (KIND_LABEL[f.kind] || f.kind) +
      (f.secret ? " ••••••" : "") + ")").join("、");
    meta.textContent = "站点:" + r.site + "\n字段:" + fieldText +
      "\n用途:" + (r.purpose || "(未注明)") + "\n发起工具:" + r.tool +
      "\n状态:" + r.status;
    meta.style.whiteSpace = "pre-wrap";
    div.appendChild(meta);
    if (r.status === "pending") {
      const row = document.createElement("div");
      row.className = "row";
      const approveBtn = document.createElement("button");
      approveBtn.type = "button";
      approveBtn.className = "approve";
      approveBtn.textContent = "确认填充到当前页面";
      const siteOk = currentSite && currentSite === r.site;
      approveBtn.disabled = !siteOk;
      if (!siteOk) {
        const warn = document.createElement("div");
        warn.className = "meta secret";
        warn.textContent = "当前站点与请求站点不一致,请先打开 " + r.site + " 再确认。";
        div.appendChild(warn);
      }
      approveBtn.addEventListener("click", async () => {
        approveBtn.disabled = true;
        setStatus("正在批准并填充…");
        const res = await send({
          type: "awm-approve-fill-request", requestId: r.request_id,
        });
        if (!res.ok) {
          setStatus("填充失败:" + res.error, "error");
        } else {
          let text = "已填充字段:" + ((res.filled || []).join("、") || "(无)");
          if ((res.notFound || []).length) {
            text += "\n页面上没找到对应输入框:" + res.notFound.join("、") + "(请手动填写)";
          }
          text += "\n请求已使用,一次性失效。AI 只会看到填了哪些字段名,看不到密码。";
          setStatus(text, "ok");
        }
        loadRequests();
      });
      const rejectBtn = document.createElement("button");
      rejectBtn.type = "button";
      rejectBtn.className = "reject";
      rejectBtn.textContent = "拒绝";
      rejectBtn.addEventListener("click", async () => {
        rejectBtn.disabled = true;
        const res = await send({
          type: "awm-reject-request", requestId: r.request_id,
        });
        setStatus(res.ok ? "已拒绝该请求,不会填充任何字段。"
                         : "拒绝失败:" + res.error, res.ok ? "ok" : "error");
        loadRequests();
      });
      row.append(approveBtn, rejectBtn);
      div.appendChild(row);
    }
    box.appendChild(div);
  }
}

$("refreshBtn").addEventListener("click", loadRequests);
loadRequests();
