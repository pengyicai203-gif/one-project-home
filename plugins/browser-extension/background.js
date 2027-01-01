// AWM 填充助手 background:只做转发,不保存任何字段值。
// peek:向本地程序校验授权码,只拿字段名给 popup 显示(无值,不消耗授权)。
// fill:用户在 popup 点确认后,向本地程序取被授权字段值(授权一次性失效),
//       立即注入当前页面 content script 填充,只把「填了哪些字段名」回给 popup。
// 密码值只在本文件内存里短暂停留,不写 storage、不打日志、不回传 popup/AI。
// AI 发起的代填请求:popup 列待确认请求(无值),用户点确认后本文件先
// approve_request 再 fill_request 取值注入页面;AI 不能批准自己的请求,
// 也只经 MCP 查状态,只见字段名不见值。
"use strict";

const HOST_NAME = "com.awm.workspace_manager";
const api = typeof browser !== "undefined" ? browser : chrome;

function nativeCall(message) {
  return new Promise((resolve) => {
    try {
      api.runtime.sendNativeMessage(HOST_NAME, message, (resp) => {
        const err = api.runtime.lastError;
        if (err) {
          resolve({
            ok: false,
            error: "连不上本地程序:" + err.message +
              "。请先运行 install_native_host.py 注册,并重启浏览器。",
          });
        } else {
          resolve(resp || { ok: false, error: "本地程序无响应" });
        }
      });
    } catch (e) {
      resolve({ ok: false, error: "连不上本地程序:" + String(e && e.message || e) });
    }
  });
}

async function activeTab() {
  const tabs = await api.tabs.query({ active: true, currentWindow: true });
  return tabs && tabs[0];
}

function pageOf(tab) {
  // 代填只允许 https:明文 http 页面上填密码会被同网窃听/篡改。
  // pageUrl 只含 origin+pathname(不带 query/fragment,避免把令牌带进日志)。
  try {
    const u = new URL(tab.url);
    if (u.protocol !== "https:") return { site: "", pageUrl: "" };
    return { site: u.hostname, pageUrl: u.origin + u.pathname };
  } catch (_) {
    return { site: "", pageUrl: "" };
  }
}

function siteOf(tab) {
  return pageOf(tab).site;
}

async function handlePeek(msg) {
  const tab = await activeTab();
  const { site, pageUrl } = tab ? pageOf(tab) : { site: "", pageUrl: "" };
  if (!site) return { ok: false, error: "当前页面不是 https 网页,拒绝填充(明文 http 不代填密码)" };
  const resp = await nativeCall({
    action: "peek", code: msg.code, site, page_url: pageUrl,
  });
  return Object.assign({ site, page_url: pageUrl }, resp);
}

async function handleFill(msg) {
  const tab = await activeTab();
  const { site, pageUrl } = tab ? pageOf(tab) : { site: "", pageUrl: "" };
  if (!site) return { ok: false, error: "当前页面不是 https 网页,拒绝填充(明文 http 不代填密码)" };
  // 填充前再次以当前标签页域名为准:换了页面/站点,本地程序会拒绝
  const resp = await nativeCall({
    action: "fill", code: msg.code, site, page_url: pageUrl,
    purpose: msg.purpose || "",
  });
  if (!resp.ok) return Object.assign({ site }, resp);
  let values = resp.values || [];
  try {
    await api.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["content.js"],
    });
    const result = await api.tabs.sendMessage(tab.id, {
      type: "awm-fill", site, values,
    });
    values = null; // 值用完即弃,不留在 background 内存引用里
    return {
      ok: true, site, purpose: resp.purpose || "",
      filled: (result && result.filled) || [],
      notFound: (result && result.notFound) || [],
      note: "一次性授权已失效;只回字段名,不回值",
    };
  } catch (e) {
    values = null;
    return {
      ok: false, site,
      error: "授权已使用,但注入页面失败:" + String(e && e.message || e) +
        "。请刷新页面后重新生成授权码再试。",
    };
  }
}

async function injectFill(tab, site, values) {
  await api.scripting.executeScript({
    target: { tabId: tab.id },
    files: ["content.js"],
  });
  return api.tabs.sendMessage(tab.id, { type: "awm-fill", site, values });
}

async function handleListRequests() {
  const tab = await activeTab();
  const { site, pageUrl } = tab ? pageOf(tab) : { site: "", pageUrl: "" };
  const resp = await nativeCall({ action: "list_requests" });
  return Object.assign({ site: site || "", page_url: pageUrl || "" }, resp);
}

async function handleApproveFill(msg) {
  // 用户在 popup 点「确认填充」才走到这里:先批准,再凭请求取字段填当前页。
  // 站点以当前标签页域名为准,与请求绑定不一致时本地程序拒绝且不消耗。
  const tab = await activeTab();
  const { site, pageUrl } = tab ? pageOf(tab) : { site: "", pageUrl: "" };
  if (!site) return { ok: false, error: "当前页面不是 https 网页,拒绝填充(明文 http 不代填密码)" };
  const approved = await nativeCall({
    action: "approve_request", request_id: msg.requestId, site,
    page_url: pageUrl,
  });
  if (!approved.ok) return Object.assign({ site }, approved);
  const resp = await nativeCall({
    action: "fill_request", request_id: msg.requestId, site,
    page_url: pageUrl,
  });
  if (!resp.ok) return Object.assign({ site }, resp);
  let values = resp.values || [];
  try {
    const result = await injectFill(tab, site, values);
    values = null;
    return {
      ok: true, site, request_id: msg.requestId,
      filled: (result && result.filled) || [],
      notFound: (result && result.notFound) || [],
      note: "请求已使用,一次性失效;只回字段名,不回值",
    };
  } catch (e) {
    values = null;
    return {
      ok: false, site,
      error: "请求已批准并使用,但注入页面失败:" + String(e && e.message || e) +
        "。请让 AI 重新发起请求后再试。",
    };
  }
}

async function handleRejectRequest(msg) {
  return nativeCall({ action: "reject_request", request_id: msg.requestId });
}

async function handleSourceStatus() {
  // 最近一次下载来源登记结果(popup 显示;失败不再静默)
  try {
    const data = await api.storage.local.get("awmLastSource");
    return { ok: true, lastSource: (data && data.awmLastSource) || null };
  } catch (_) {
    return { ok: true, lastSource: null };
  }
}

const HANDLERS = {
  "awm-peek": handlePeek,
  "awm-fill-request": handleFill,
  "awm-list-requests": handleListRequests,
  "awm-approve-fill-request": handleApproveFill,
  "awm-reject-request": handleRejectRequest,
  "awm-source-status": handleSourceStatus,
};

api.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || !HANDLERS[msg.type]) return false;
  const work = HANDLERS[msg.type](msg);
  work.then(sendResponse, (e) =>
    sendResponse({ ok: false, error: String(e && e.message || e) }));
  return true; // 异步回响应
});

// 下载来源登记:浏览器下载完成时把文件名+来源URL/平台+所在页面
// 标题/URL 登记到本地程序,ingest 归档时自动带上来源;随机名文件靠页面
// 标题/URL 关键词唯一命中项目归对(本地程序推断,并列不硬归)。
// 只登记元信息,不读文件内容,不上传。失败不影响下载本身,但不再静默:
// 结果记 storage,popup 显示最近一次登记成功/失败与原因。
async function recordSourceStatus(status) {
  try {
    await api.storage.local.set({
      awmLastSource: Object.assign({ ts: Date.now() }, status),
    });
  } catch (_) { /* storage 不可用时 popup 无记录,不掩盖下载 */ }
  if (!status.ok) console.error("[AWM] 来源登记失败:", status.filename, status.error);
}

async function downloadPage(item, url) {
  // 找下载所在页面:优先 referrer/下载URL 同域名的标签页,其次当前活动页
  const want = [];
  for (const u of [item.referrer, url]) {
    try { if (u) want.push(new URL(u).hostname); } catch (_) {}
  }
  try {
    const tabs = await api.tabs.query({});
    const match = (tabs || []).find((t) => {
      try { return want.includes(new URL(t.url).hostname); } catch (_) { return false; }
    });
    const tab = match || await activeTab();
    if (tab) return { page_title: tab.title || "", page_url: tab.url || "" };
  } catch (_) {}
  return { page_title: "", page_url: item.referrer || "" };
}

if (api.downloads && api.downloads.onChanged) {
  api.downloads.onChanged.addListener(async (delta) => {
    if (!delta.state || delta.state.current !== "complete") return;
    let filename = "";
    try {
      const items = await api.downloads.search({ id: delta.id });
      const item = items && items[0];
      if (!item || !item.filename) return;
      filename = item.filename.split(/[\\/]/).pop();
      const url = item.finalUrl || item.url || "";
      let platform = "";
      try { platform = new URL(url).hostname.replace(/^www\./, ""); } catch (_) {}
      const page = await downloadPage(item, url);
      const resp = await nativeCall({
        action: "register_source", filename, url, platform,
        task: "", project_hint: "",
        page_title: page.page_title, page_url: page.page_url,
      });
      await recordSourceStatus(resp && resp.ok
        ? { ok: true, filename, project_hint: resp.project_hint || "",
            inferred_project: resp.inferred_project || "" }
        : { ok: false, filename,
            error: (resp && resp.error) || "本地程序无响应" });
    } catch (e) {
      await recordSourceStatus({
        ok: false, filename, error: String(e && e.message || e),
      });
    }
  });
}
