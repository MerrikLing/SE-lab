(function () {
  const TOKEN_KEY = "ticketing.token";

  class ApiError extends Error {
    constructor(message, code, status) {
      super(message);
      this.code = code;
      this.status = status;
    }
  }

  async function api(path, options = {}) {
    const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
    const token = sessionStorage.getItem(TOKEN_KEY);
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await fetch(path, {
      method: options.method || "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
    const text = await response.text();
    let payload = null;
    if (text) {
      try { payload = JSON.parse(text); } catch (_) { payload = null; }
    }
    if (!response.ok) {
      if (response.status === 401 && !path.includes("/api/login") && !path.includes("/api/register")) {
        clearAuth();
        if (!location.pathname.endsWith("login.html") && location.pathname !== "/") {
          location.replace("/login.html");
        }
      }
      const error = (payload && payload.error) || { code: "http_error", message: "请求失败" };
      throw new ApiError(error.message || "请求失败", error.code, response.status);
    }
    return payload ? payload.data : null;
  }

  function clearAuth() {
    sessionStorage.removeItem(TOKEN_KEY);
  }

  function hasToken() {
    return Boolean(sessionStorage.getItem(TOKEN_KEY));
  }

  async function login(account, password) {
    const data = await api("/api/login", { method: "POST", body: { account, password } });
    sessionStorage.setItem(TOKEN_KEY, data.token);
    return data;
  }

  async function logout() {
    try { await api("/api/logout", { method: "POST" }); } catch (_) { /* 忽略 */ }
    clearAuth();
    location.replace("/login.html");
  }

  async function download(path) {
    const headers = {};
    const token = sessionStorage.getItem(TOKEN_KEY);
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await fetch(path, { headers });
    if (!response.ok) {
      const text = await response.text();
      let message = "下载失败";
      try { message = JSON.parse(text).error.message; } catch (_) { /* 忽略 */ }
      throw new ApiError(message, "download_failed", response.status);
    }
    const blob = await response.blob();
    const disposition = response.headers.get("Content-Disposition") || "";
    const match = /filename="?([^";]+)"?/.exec(disposition);
    const filename = match ? match[1] : "export.csv";
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  async function me() {
    if (!hasToken()) return null;
    try {
      return await api("/api/me");
    } catch (error) {
      if (error.status === 401) return null;
      throw error;
    }
  }

  async function requireAuth() {
    if (!hasToken()) {
      location.replace("/login.html");
      return null;
    }
    const data = await me();
    if (!data) {
      location.replace("/login.html");
      return null;
    }
    return data;
  }

  const ROLE_LABELS = {
    participant: "参与者",
    organizer: "组织者",
    inspector: "检票员",
    admin: "平台管理员",
  };

  function escape(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtDateTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    return date.toLocaleString("zh-CN", {
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    });
  }

  function fmtDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    return date.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" });
  }

  function money(value) {
    const number = Number(value);
    return Number.isFinite(number) ? `¥${number.toFixed(2)}` : "—";
  }

  function statusStamp(status) {
    const map = {
      draft: ["草稿", "muted"],
      pending_review: ["待审核", "warn"],
      review_rejected: ["退回", "warn"],
      published: ["已发布", "ok"],
      ended: ["已结束", "muted"],
      cancelled: ["已取消", "muted"],
      waitlisted: ["候补中", "warn"],
      registered: ["已报名", "ok"],
      checked_in: ["已签到", "blue"],
      absent: ["已缺席", "warn"],
      invalidated: ["已失效", "muted"],
      pending: ["待处理", "warn"],
      submitted: ["待审批", "warn"],
      approved: ["已通过", "ok"],
      rejected: ["已驳回", "muted"],
      dismissed: ["已驳回", "muted"],
      warned: ["已警告", "warn"],
      unlisted: ["已下架", "warn"],
      paid: ["已支付", "ok"],
      refunded: ["已退款", "muted"],
    };
    const pair = map[status] || [status || "—", "muted"];
    return `<span class="status ${pair[1]}">${escape(pair[0])}</span>`;
  }

  function toast(message, kind = "info") {
    const node = document.createElement("div");
    node.className = `toast ${kind}`;
    node.setAttribute("role", "status");
    node.textContent = message;
    document.body.appendChild(node);
    setTimeout(() => node.remove(), 4200);
  }

  function handleError(error) {
    console.error(error);
    toast(error && error.message ? error.message : "操作失败，请稍后重试", "error");
  }

  function onSubmit(form, handler) {
    if (!form) return;
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = form.querySelector("button[type=submit]");
      if (button) button.disabled = true;
      try {
        await handler(new FormData(form));
      } catch (error) {
        handleError(error);
      } finally {
        if (button) button.disabled = false;
      }
    });
  }

  function newKey() {
    if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
    return `k-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  function query(name) {
    return new URLSearchParams(location.search).get(name);
  }

  function sidebar(data, active) {
    const roles = data.user.roles || [];
    const roleText = roles.map((role) => ROLE_LABELS[role] || role).join(" / ");
    const links = [
      ["discover", "01", "发现活动", "/discover.html"],
      ["my", "02", "我的票夹", "/my.html"],
      ["messages", "03", "消息中心", "/my.html#messages"],
    ];
    if (roles.includes("organizer")) links.push(["organizer", "04", "活动管理", "/organizer.html"]);
    if (roles.includes("inspector")) links.push(["inspector", "05", "扫码验票", "/inspector.html"]);
    if (roles.includes("admin")) links.push(["admin", "06", "平台治理", "/admin.html"]);
    const nav = links.map(([key, no, label, href]) => {
      const isActive = key === active || (key === "my" && active === "messages");
      return `<a class="${isActive ? "active" : ""}" href="${href}"><span class="n">${no}</span>${label}</a>`;
    }).join("");
    const initial = (data.user.display_name || data.user.account || "?").slice(0, 1);
    return `
      <div class="brand">
        <span class="brand-mark"></span>
        <div>
          <div class="brand-name">场次</div>
          <div class="brand-sub">TICKET / 2026</div>
        </div>
      </div>
      <div class="role-switch">
        <div class="role">${escape(roleText)}<small>${escape(roles.join(" · ").toUpperCase())}</small></div>
      </div>
      <div class="nav-label">EXPLORE</div>
      <nav class="nav">${nav}</nav>
      <div class="sidebar-foot">
        <div class="user">
          <div class="avatar">${escape(initial)}</div>
          <div>
            <div class="user-name">${escape(data.user.display_name || data.user.account)}</div>
            <div class="user-meta">${escape(data.user.account)}</div>
          </div>
        </div>
        <div class="sysline"><span>2026</span><button class="btn btn-sm btn-ghost" id="logout">退出</button></div>
      </div>`;
  }

  async function mount(active) {
    const data = await requireAuth();
    if (!data) return null;
    const slot = document.getElementById("sidebar");
    if (slot) slot.innerHTML = sidebar(data, active);
    const logoutButton = document.getElementById("logout");
    if (logoutButton) logoutButton.addEventListener("click", logout);
    return data;
  }

  /*
   * 票证呈现/扫码输入 seam：
   * - 当前实现：文本票证码 + 粘贴/扫码枪键盘输入。
   * - 未来接入 QR 图形或摄像头扫码时，只替换这两个方法，页面无需修改。
   */
  const TicketPresentation = {
    render(container, code, options = {}) {
      if (!container) return;
      container.replaceChildren();
      const node = document.createElement("div");
      node.className = "ticket-code";
      node.textContent = String(code);
      container.appendChild(node);
      const hint = document.createElement("div");
      hint.className = "hint";
      hint.textContent = options.hint || "出示给检票员扫码，或直接输入票证码。";
      container.appendChild(hint);
      container.dataset.rendered = "text";
    },
    attachScanner(input) {
      // 预留：未来可在此绑定摄像头/扫码组件；当前依赖粘贴或扫码枪的键盘输入。
      if (input) input.dataset.scanner = "keyboard";
    },
  };

  window.App = {
    ApiError, api, clearAuth, hasToken, login, logout, download, me, requireAuth, mount,
    escape, fmtDateTime, fmtDate, money, statusStamp, toast, handleError,
    onSubmit, newKey, query, ROLE_LABELS, TicketPresentation,
  };
  window.TicketPresentation = TicketPresentation;
})();
