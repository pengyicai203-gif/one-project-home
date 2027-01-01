// AWM 填充助手 content script:用户确认后才被注入当前页面。
// 只填 background 传来的被授权字段;按 autocomplete/type/name/id/placeholder/标签文字
// 识别邮箱/用户名/密码/电话/姓名/出生日期/性别/地址;填充后触发 input/change 事件。
// 只回「填了哪些字段名」,不回任何值;不读页面已有内容,不监听键盘,不联网。
"use strict";

(function () {
  if (window.__awmFillInjected) return;
  window.__awmFillInjected = true;
  const api = typeof browser !== "undefined" ? browser : chrome;

  const MATCHERS = {
    password: {
      types: ["password"],
      autocomplete: ["current-password", "new-password"],
      words: ["password", "passwd", "pwd", "密码"],
    },
    email: {
      types: ["email"],
      autocomplete: ["email"],
      words: ["email", "e-mail", "mail", "邮箱"],
    },
    username: {
      types: ["text"],
      autocomplete: ["username"],
      words: ["username", "user_name", "account", "login", "用户名", "账号", "帐号"],
    },
    phone: {
      types: ["tel"],
      autocomplete: ["tel", "tel-national", "mobile"],
      words: ["phone", "mobile", "tel", "电话", "手机"],
    },
    name: {
      types: ["text"],
      autocomplete: ["name", "given-name", "family-name"],
      words: ["fullname", "full_name", "realname", "姓名", "名字"],
    },
    birth_date: {
      types: ["date", "text"],
      autocomplete: ["bday"],
      words: ["birth", "bday", "birthday", "出生", "生日"],
    },
    gender: {
      types: ["text"],
      autocomplete: ["sex"],
      words: ["gender", "sex", "性别"],
    },
    address: {
      types: ["text"],
      autocomplete: ["street-address", "address-line1"],
      words: ["address", "地址"],
    },
    text: { types: ["text"], autocomplete: [], words: [] },
  };

  function labelText(el) {
    let text = "";
    if (el.id) {
      const lab = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (lab) text += " " + lab.textContent;
    }
    const wrap = el.closest("label");
    if (wrap) text += " " + wrap.textContent;
    return text.toLowerCase();
  }

  function visible(el) {
    const r = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return r.width > 0 && r.height > 0 &&
      style.display !== "none" && style.visibility !== "hidden" &&
      !el.disabled && !el.readOnly;
  }

  function score(el, kind) {
    const m = MATCHERS[kind] || MATCHERS.text;
    const type = (el.getAttribute("type") || "text").toLowerCase();
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    const hay = [
      el.name || "", el.id || "", el.placeholder || "",
      el.getAttribute("aria-label") || "", labelText(el),
    ].join(" ").toLowerCase();
    let s = 0;
    if (m.autocomplete.some((a) => ac.split(/\s+/).includes(a))) s += 5;
    if (kind === "password") return type === "password" ? s + 6 : -1;
    if (type === "password") return -1; // 非密码字段绝不填进密码框
    if (m.types.includes(type)) s += 2;
    if (m.words.some((w) => hay.includes(w))) s += 4;
    // 邮箱框优先给 email,不被 username 抢走;反之亦然
    if (kind === "username" && (type === "email" || hay.includes("email") || hay.includes("邮箱"))) s -= 4;
    if (kind === "email" && (ac.includes("username"))) s -= 4;
    return s;
  }

  function setValue(el, value) {
    if (el.tagName === "SELECT") {
      const opt = Array.from(el.options).find((o) =>
        o.value === value || o.textContent.trim() === value ||
        o.textContent.trim().toLowerCase() === String(value).toLowerCase());
      if (!opt) return false;
      el.value = opt.value;
    } else {
      // 用原生 setter 赋值,兼容 React/Vue 等框架的受控组件
      const proto = el.tagName === "TEXTAREA"
        ? window.HTMLTextAreaElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
      setter.call(el, value);
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
    return true;
  }

  function fill(values) {
    const candidates = Array.from(
      document.querySelectorAll("input, select, textarea")).filter(visible);
    const used = new Set();
    const filled = [];
    const notFound = [];
    // 密码最后填:先填账号类字段,避免页面联动清空
    const ordered = [...values].sort((a, b) =>
      (a.kind === "password" ? 1 : 0) - (b.kind === "password" ? 1 : 0));
    for (const item of ordered) {
      let best = null;
      let bestScore = 0;
      for (const el of candidates) {
        if (used.has(el)) continue;
        const s = score(el, item.kind);
        if (s > bestScore) { bestScore = s; best = el; }
      }
      if (best && setValue(best, item.value)) {
        used.add(best);
        filled.push(item.field);
      } else {
        notFound.push(item.field);
      }
    }
    return { filled, notFound };
  }

  api.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || msg.type !== "awm-fill") return false;
    // 站点二次核对:只填 https 页面,且域名与授权绑定一致,否则拒绝
    if (location.protocol !== "https:" ||
        !msg.site || location.hostname.toLowerCase() !== String(msg.site).toLowerCase()) {
      sendResponse({ filled: [], notFound: (msg.values || []).map((v) => v.field),
                     error: "当前站点与授权绑定不一致,拒绝填充" });
      return false;
    }
    sendResponse(fill(msg.values || []));
    return false;
  });
})();
