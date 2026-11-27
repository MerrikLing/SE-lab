(function () {
  const pendingBox = document.getElementById("pending-events");
  const applicationsBox = document.getElementById("applications");
  const reportsBox = document.getElementById("reports");
  const exportsBox = document.getElementById("export-requests");
  const auditBox = document.getElementById("audit");
  const platformBox = document.getElementById("platform-stats");

  function empty(text) {
    return `<div class="empty" style="margin:0">${App.escape(text)}</div>`;
  }

  async function loadPending() {
    try {
      const page = await App.api("/api/admin/events/pending");
      pendingBox.innerHTML = page.items.length
        ? page.items.map((event) => `
          <article class="record">
            <div>
              <h3>${App.escape(event.title)}</h3>
              <div class="meta">${App.escape(event.organizer_name)} · ${App.escape(event.location)} · 修订 ${event.revision}</div>
              <div class="meta">${App.escape(App.fmtDateTime(event.start_at))} · 最低价 ${App.money(event.min_price)}</div>
            </div>
            <div class="actions">
              ${App.statusStamp(event.status)}
              <button class="btn btn-sm btn-primary" data-approve="${App.escape(event.event_id)}" type="button">通过</button>
              <button class="btn btn-sm btn-accent" data-reject="${App.escape(event.event_id)}" type="button">退回</button>
              <button class="btn btn-sm btn-ghost" data-open="${App.escape(event.event_id)}" type="button">查看</button>
            </div>
          </article>`).join("")
        : empty("没有待审活动。");
      pendingBox.querySelectorAll("[data-approve]").forEach((button) => {
        button.addEventListener("click", () => review(button.dataset.approve, true));
      });
      pendingBox.querySelectorAll("[data-reject]").forEach((button) => {
        button.addEventListener("click", () => review(button.dataset.reject, false));
      });
      pendingBox.querySelectorAll("[data-open]").forEach((button) => {
        button.addEventListener("click", () => window.open(`/event.html?id=${encodeURIComponent(button.dataset.open)}`, "_blank"));
      });
    } catch (error) {
      App.handleError(error);
    }
  }

  async function review(eventId, approve) {
    const comment = window.prompt(approve ? "审核意见（可留空）" : "退回理由（必填）", approve ? "" : "");
    if (comment === null) return;
    if (!approve && !comment.trim()) {
      App.toast("退回必须填写理由。", "error");
      return;
    }
    try {
      await App.api(`/api/admin/events/${encodeURIComponent(eventId)}/review`, {
        method: "POST",
        body: { approve, comment },
      });
      App.toast(approve ? "已通过并发布。" : "已退回修改。", "success");
      await loadPending();
    } catch (error) {
      App.handleError(error);
    }
  }

  async function loadApplications() {
    try {
      const page = await App.api("/api/admin/applications");
      applicationsBox.innerHTML = page.items.length
        ? page.items.map((app) => `
          <article class="record">
            <div>
              <h3>${App.escape(app.display_name)}（${App.escape(app.applicant)}）</h3>
              <div class="meta">${App.escape(app.reason)}</div>
              <div class="meta">${App.escape(App.fmtDateTime(app.submitted_at))}</div>
            </div>
            <div class="actions">
              ${App.statusStamp(app.status)}
              <button class="btn btn-sm btn-primary" data-app-approve="${App.escape(app.application_id)}" type="button">通过</button>
              <button class="btn btn-sm btn-accent" data-app-reject="${App.escape(app.application_id)}" type="button">退回</button>
            </div>
          </article>`).join("")
        : empty("没有待处理申请。");
      applicationsBox.querySelectorAll("[data-app-approve]").forEach((button) => {
        button.addEventListener("click", () => decideApplication(button.dataset.appApprove, true));
      });
      applicationsBox.querySelectorAll("[data-app-reject]").forEach((button) => {
        button.addEventListener("click", () => decideApplication(button.dataset.appReject, false));
      });
    } catch (error) {
      App.handleError(error);
    }
  }

  async function decideApplication(id, approve) {
    const note = window.prompt(approve ? "审批意见（可留空）" : "退回理由（必填）", approve ? "" : "");
    if (note === null) return;
    if (!approve && !note.trim()) return App.toast("退回必须填写理由。", "error");
    try {
      await App.api(`/api/admin/applications/${encodeURIComponent(id)}/decide`, {
        method: "POST",
        body: { approve, note },
      });
      App.toast(approve ? "已通过组织者申请。" : "已退回申请。", "success");
      await loadApplications();
    } catch (error) {
      App.handleError(error);
    }
  }

  async function loadReports() {
    try {
      const page = await App.api("/api/admin/reports");
      reportsBox.innerHTML = page.items.length
        ? page.items.map((item) => `
          <article class="record">
            <div>
              <h3>${App.escape(item.event_title || item.event_id)}</h3>
              <div class="meta">举报人 ${App.escape(item.reporter)} · ${App.escape(item.reason)}</div>
              <div class="meta">${App.escape(App.fmtDateTime(item.created_at))}</div>
            </div>
            <div class="actions">
              ${App.statusStamp(item.status)}
              <button class="btn btn-sm btn-ghost" data-report="${App.escape(item.report_id)}" data-decision="dismiss" type="button">驳回</button>
              <button class="btn btn-sm" data-report="${App.escape(item.report_id)}" data-decision="warn" type="button">警告</button>
              <button class="btn btn-sm btn-accent" data-report="${App.escape(item.report_id)}" data-decision="unlist" type="button">下架</button>
            </div>
          </article>`).join("")
        : empty("没有待处理举报。");
      reportsBox.querySelectorAll("[data-report]").forEach((button) => {
        button.addEventListener("click", () => handleReport(button.dataset.report, button.dataset.decision));
      });
    } catch (error) {
      App.handleError(error);
    }
  }

  async function handleReport(id, decision) {
    const note = window.prompt("处理结论说明（必填）", "");
    if (note === null) return;
    if (!note.trim()) return App.toast("必须填写处理结论。", "error");
    try {
      await App.api(`/api/admin/reports/${encodeURIComponent(id)}/handle`, {
        method: "POST",
        body: { decision, note },
      });
      App.toast("举报已处理。", "success");
      await loadReports();
    } catch (error) {
      App.handleError(error);
    }
  }

  async function loadExports() {
    try {
      const page = await App.api("/api/admin/export-requests");
      exportsBox.innerHTML = page.items.length
        ? page.items.map((item) => `
          <article class="record">
            <div>
              <h3>${App.escape(item.event_title || item.event_id)}</h3>
              <div class="meta">用途：${App.escape(item.purpose)}</div>
              <div class="meta">${App.escape(App.fmtDateTime(item.created_at))}</div>
            </div>
            <div class="actions">
              ${App.statusStamp(item.status)}
              <button class="btn btn-sm btn-primary" data-export-approve="${App.escape(item.request_id)}" type="button">批准</button>
              <button class="btn btn-sm btn-accent" data-export-reject="${App.escape(item.request_id)}" type="button">驳回</button>
            </div>
          </article>`).join("")
        : empty("没有待处理导出申请。");
      exportsBox.querySelectorAll("[data-export-approve]").forEach((button) => {
        button.addEventListener("click", () => decideExport(button.dataset.exportApprove, true));
      });
      exportsBox.querySelectorAll("[data-export-reject]").forEach((button) => {
        button.addEventListener("click", () => decideExport(button.dataset.exportReject, false));
      });
    } catch (error) {
      App.handleError(error);
    }
  }

  async function decideExport(id, approve) {
    const note = window.prompt(approve ? "审批意见（可留空）" : "驳回理由", approve ? "" : "");
    if (note === null) return;
    try {
      await App.api(`/api/admin/export-requests/${encodeURIComponent(id)}/decide`, {
        method: "POST",
        body: { approve, note },
      });
      App.toast(approve ? "已批准完整导出。" : "已驳回导出申请。", "success");
      await loadExports();
    } catch (error) {
      App.handleError(error);
    }
  }

  App.onSubmit(document.getElementById("unlist-form"), async (form) => {
    const eventId = String(form.get("event_id")).trim();
    await App.api(`/api/admin/events/${encodeURIComponent(eventId)}/unlist`, {
      method: "POST",
      body: { reason: String(form.get("reason") || "平台下架") },
    });
    App.toast("活动已下架，状态不变。", "success");
    form.reset();
  });

  document.getElementById("relist").addEventListener("click", async () => {
    const eventId = document.querySelector('#unlist-form [name="event_id"]').value.trim();
    if (!eventId) return;
    try {
      await App.api(`/api/admin/events/${encodeURIComponent(eventId)}/relist`, { method: "POST" });
      App.toast("活动已恢复上架。", "success");
    } catch (error) {
      App.handleError(error);
    }
  });

  App.onSubmit(document.getElementById("role-form"), async (form) => {
    await App.api(`/api/admin/users/${encodeURIComponent(String(form.get("account")).trim())}/roles`, {
      method: "POST",
      body: { role: String(form.get("role")), grant: true },
    });
    App.toast("角色已授予。", "success");
    form.reset();
  });

  document.getElementById("revoke-role").addEventListener("click", async () => {
    const form = document.getElementById("role-form");
    const account = form.elements.namedItem("account").value.trim();
    const role = form.elements.namedItem("role").value;
    if (!account) return;
    try {
      await App.api(`/api/admin/users/${encodeURIComponent(account)}/roles`, {
        method: "POST",
        body: { role, grant: false },
      });
      App.toast("角色已撤销。", "success");
    } catch (error) {
      App.handleError(error);
    }
  });

  document.getElementById("load-platform-stats").addEventListener("click", async () => {
    const params = new URLSearchParams();
    const from = document.getElementById("stats-from").value;
    const to = document.getElementById("stats-to").value;
    if (from) params.set("from_at", new Date(`${from}T00:00:00`).toISOString());
    if (to) params.set("to_at", new Date(`${to}T23:59:59`).toISOString());
    try {
      const stats = await App.api(`/api/admin/platform-stats?${params}`);
      const tiles = [
        ["活动", stats.activities],
        ["报名", stats.registrations],
        ["签到", stats.checked_in],
        ["参与率", `${(Number(stats.participation_rate) * 100).toFixed(1)}%`],
      ];
      platformBox.innerHTML = tiles.map(([label, value]) => `<div class="stat-tile"><strong>${App.escape(value)}</strong><span>${App.escape(label)}</span></div>`).join("");
    } catch (error) {
      App.handleError(error);
    }
  });

  App.onSubmit(document.getElementById("audit-form"), async (form) => {
    const params = new URLSearchParams();
    const from = String(form.get("from_at") || "");
    const to = String(form.get("to_at") || "");
    if (from) params.set("from_at", new Date(`${from}T00:00:00`).toISOString());
    if (to) params.set("to_at", new Date(`${to}T23:59:59`).toISOString());
    ["actor", "target_type", "target_id"].forEach((name) => {
      const value = String(form.get(name) || "").trim();
      if (value) params.set(name, value);
    });
    params.set("size", "50");
    try {
      const page = await App.api(`/api/admin/audit?${params}`);
      auditBox.innerHTML = page.items.length
        ? `<table class="table"><thead><tr><th>时间</th><th>操作人</th><th>动作</th><th>对象</th><th>结果</th></tr></thead><tbody>${page.items.map((item) => `<tr><td class="num">${App.escape(App.fmtDateTime(item.at))}</td><td>${App.escape(item.actor_account || item.actor_id || "—")}</td><td>${App.escape(item.action)}</td><td>${App.escape(item.target_type)} / ${App.escape(item.target_id)}</td><td>${App.escape(item.result)}</td></tr>`).join("")}</tbody></table>`
        : empty("没有匹配日志。");
    } catch (error) {
      App.handleError(error);
    }
  });

  ["refresh-pending", "refresh-applications", "refresh-reports", "refresh-exports"].forEach((id) => {
    document.getElementById(id).addEventListener("click", () => {
      if (id === "refresh-pending") loadPending();
      if (id === "refresh-applications") loadApplications();
      if (id === "refresh-reports") loadReports();
      if (id === "refresh-exports") loadExports();
    });
  });

  App.mount("admin").then(async (data) => {
    if (!data) return;
    try {
      await Promise.all([loadPending(), loadApplications(), loadReports(), loadExports()]);
    } catch (error) {
      App.handleError(error);
    }
  });
})();
