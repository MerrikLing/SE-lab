(function () {
  const eventsBox = document.getElementById("events");
  const eventsEmpty = document.getElementById("events-empty");
  const eventCount = document.getElementById("event-count");
  const editor = document.getElementById("editor");
  const editorTitle = document.getElementById("editor-title");
  const editorStatus = document.getElementById("editor-status");
  const sessionsBox = document.getElementById("sessions");
  const statsBox = document.getElementById("stats");
  const rosterBox = document.getElementById("roster");
  const createPanel = document.getElementById("create-panel");

  let me = null;
  let events = [];
  let selected = null;
  let inspectors = [];
  let latestDetail = null;

  function toIso(value) {
    if (!value) return null;
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return null;
    return date.toISOString();
  }

  function toLocalInput(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function sessionOptions(sessions) {
    return sessions.map((session) => `<option value="${App.escape(session.session_id)}">${App.escape(App.fmtDateTime(session.start_at))} · ${App.escape(session.location)}</option>`).join("");
  }

  function loadInspectors() {
    return App.api("/api/organizer/inspectors").then((data) => {
      inspectors = data;
      const select = document.getElementById("assign-inspector");
      select.innerHTML = data.length
        ? data.map((user) => `<option value="${App.escape(user.account)}">${App.escape(user.display_name)}（${App.escape(user.account)}）</option>`).join("")
        : '<option value="">暂无检票员</option>';
    });
  }

  async function loadEvents() {
    events = await App.api("/api/organizer/events");
    eventCount.textContent = `${events.length} 个`;
    eventsEmpty.classList.toggle("hidden", events.length !== 0);
    eventsBox.innerHTML = events.map((event) => {
      const submit = ["draft", "review_rejected"].includes(event.status)
        ? `<button class="btn btn-sm btn-ghost" data-submit="${App.escape(event.event_id)}" type="button">提交审核</button>`
        : "";
      return `
        <article class="record">
          <div>
            <div class="between" style="align-items:flex-start">
              <div>
                <h3>${App.escape(event.title)}</h3>
                <div class="meta">${App.escape(event.location)} · ${App.escape(App.fmtDateTime(event.start_at))} · ${event.session_count} 个场次</div>
                <div class="meta">最低票价 ${App.money(event.min_price)} · 报名截止 ${App.escape(App.fmtDateTime(event.registration_deadline))}</div>
              </div>
              <div class="row gap6">${App.statusStamp(event.status)} ${event.visibility === "delisted" ? App.statusStamp("unlisted") : ""}</div>
            </div>
          </div>
          <div class="actions">
            <button class="btn btn-sm" data-open="${App.escape(event.event_id)}" type="button">编辑</button>
            ${submit}
          </div>
        </article>`;
    }).join("");

    eventsBox.querySelectorAll("[data-open]").forEach((button) => {
      button.addEventListener("click", () => selectEvent(button.dataset.open));
    });
    eventsBox.querySelectorAll("[data-submit]").forEach((button) => {
      button.addEventListener("click", async () => {
        try {
          await App.api(`/api/events/${encodeURIComponent(button.dataset.submit)}/submit`, { method: "POST" });
          App.toast("已提交审核。", "success");
          await refreshAll();
        } catch (error) {
          App.handleError(error);
        }
      });
    });
  }

  function renderSessions(detail) {
    const sessions = detail.sessions || [];
    sessionsBox.innerHTML = sessions.map((session) => `
      <article class="session-card">
        <div class="head">
          <div>
            <div class="when">${App.escape(App.fmtDateTime(session.start_at))} — ${App.escape(App.fmtDateTime(session.end_at))}</div>
            <div class="place">${App.escape(session.location)} · ${session.booked}/${session.capacity}</div>
          </div>
          <span class="stamp ${session.remaining > 0 ? "orange" : "dark"}">余 ${session.remaining}</span>
        </div>
        <div class="ticket-options">
          ${session.ticket_types.map((ticket) => `<div class="ticket-option"><span>${App.escape(ticket.name)} · 售 ${ticket.sold}/${ticket.quota}</span><span class="price">${App.money(ticket.price)}</span></div>`).join("") || '<div class="muted" style="font-size:10px">暂无票种</div>'}
        </div>
        <div class="form-actions" style="margin-top:8px">
          <button class="btn btn-sm btn-ghost" data-remove-session="${App.escape(session.session_id)}" type="button">删除场次</button>
        </div>
      </article>`).join("") || '<div class="empty" style="margin:0">还没有场次。用下方表单追加。</div>';

    sessionsBox.querySelectorAll("[data-remove-session]").forEach((button) => {
      button.addEventListener("click", async () => {
        if (!window.confirm("删除这个场次？已有报名或候补时会被拒绝。")) return;
        try {
          await App.api(`/api/sessions/${encodeURIComponent(button.dataset.removeSession)}`, { method: "DELETE" });
          App.toast("场次已删除。", "success");
          await refreshAll();
        } catch (error) {
          App.handleError(error);
        }
      });
    });
  }

  function renderEditor(detail) {
    latestDetail = detail;
    selected = detail.event_id;
    editor.classList.remove("hidden");
    editorTitle.textContent = detail.title;
    editorStatus.innerHTML = `${App.statusStamp(detail.status)} <span class="mono muted" style="font-size:9px">修订 ${detail.revision}</span>`;
    const form = document.getElementById("event-form");
    form.elements.namedItem("title").value = detail.title;
    form.elements.namedItem("location").value = detail.location;
    form.elements.namedItem("description").value = detail.description;
    form.elements.namedItem("sale_start_at").value = toLocalInput(detail.sale_start_at);
    form.elements.namedItem("registration_deadline").value = toLocalInput(detail.registration_deadline);
    renderSessions(detail);
    const options = sessionOptions(detail.sessions || []);
    document.getElementById("assign-session").innerHTML = options;
    document.getElementById("roster-session").innerHTML = options;
    document.getElementById("ticket-session").innerHTML = options;
    bindUpdateForms(detail);
    statsBox.innerHTML = "";
    rosterBox.innerHTML = "";
    editor.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function bindUpdateForms(detail) {
    const sessions = detail.sessions || [];
    const options = sessionOptions(sessions);
    const sessionSelect = document.getElementById("update-session");
    const ticketSession = document.getElementById("update-ticket-session");
    const ticketSelect = document.getElementById("update-ticket");
    const sessionForm = document.getElementById("update-session-form");
    const ticketForm = document.getElementById("update-ticket-form");
    sessionSelect.innerHTML = options;
    ticketSession.innerHTML = options;

    const fillSession = () => {
      const session = sessions.find((item) => item.session_id === sessionSelect.value);
      if (!session) return;
      sessionForm.elements.namedItem("start_at").value = toLocalInput(session.start_at);
      sessionForm.elements.namedItem("end_at").value = toLocalInput(session.end_at);
      sessionForm.elements.namedItem("location").value = session.location;
      sessionForm.elements.namedItem("capacity").value = session.capacity;
    };
    const fillTicket = () => {
      const session = sessions.find((item) => item.session_id === ticketSession.value);
      const ticket = session
        ? (session.ticket_types || []).find((item) => item.ticket_type_id === ticketSelect.value)
        : null;
      ticketForm.elements.namedItem("name").value = ticket ? ticket.name : "";
      ticketForm.elements.namedItem("price").value = ticket ? ticket.price : "";
      ticketForm.elements.namedItem("quota").value = ticket ? ticket.quota : "";
    };
    const fillTickets = () => {
      const session = sessions.find((item) => item.session_id === ticketSession.value);
      ticketSelect.innerHTML = session
        ? session.ticket_types.map((ticket) => `<option value="${App.escape(ticket.ticket_type_id)}">${App.escape(ticket.name)}</option>`).join("")
        : "";
      fillTicket();
    };

    sessionSelect.onchange = fillSession;
    ticketSession.onchange = fillTickets;
    ticketSelect.onchange = fillTicket;
    fillSession();
    fillTickets();
  }

  async function selectEvent(eventId) {
    try {
      renderEditor(await App.api(`/api/events/${encodeURIComponent(eventId)}`));
    } catch (error) {
      App.handleError(error);
    }
  }

  async function refreshAll() {
    await loadEvents();
    if (selected) {
      try {
        renderEditor(await App.api(`/api/events/${encodeURIComponent(selected)}`));
      } catch (_) { /* 活动可能已不可见 */ }
    }
  }

  async function loadStats() {
    if (!selected) return;
    try {
      const data = await App.api(`/api/events/${encodeURIComponent(selected)}/stats`);
      const tiles = [
        ["容量", data.total_capacity],
        ["已报名", data.total_booked],
        ["剩余", data.total_remaining],
        ["候补", data.total_waitlisted],
        ["签到", data.total_checked_in],
        ["缺席", data.total_absent],
        ["参与率", `${(Number(data.participation_rate) * 100).toFixed(1)}%`],
      ];
      statsBox.innerHTML = tiles.map(([label, value]) => `<div class="stat-tile"><strong>${App.escape(value)}</strong><span>${App.escape(label)}</span></div>`).join("");
    } catch (error) {
      App.handleError(error);
    }
  }

  async function loadRoster() {
    if (!selected) return;
    const sessionId = document.getElementById("roster-session").value;
    try {
      const rows = await App.api(`/api/events/${encodeURIComponent(selected)}/roster${sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ""}`);
      rosterBox.innerHTML = rows.length
        ? `<table class="table"><thead><tr><th>报名号</th><th>姓名</th><th>手机</th><th>状态</th><th>票种</th><th>候补</th><th>签到</th></tr></thead><tbody>${rows.map((row) => `<tr><td class="num">${App.escape(row.registration_id)}</td><td>${App.escape(row.participant_name)}</td><td class="num">${App.escape(row.phone)}</td><td>${App.statusStamp(row.status)}</td><td>${App.escape(row.ticket_type)}</td><td class="num">${row.waitlist_no || ""}</td><td class="num">${App.escape(App.fmtDateTime(row.checked_in_at))}</td></tr>`).join("")}</tbody></table>`
        : '<div class="empty" style="margin:0">暂无报名。</div>';
    } catch (error) {
      App.handleError(error);
    }
  }

  App.onSubmit(document.getElementById("create-form"), async (form) => {
    const location = String(form.get("location")).trim();
    const body = {
      title: String(form.get("title")),
      category: String(form.get("category")),
      location,
      description: String(form.get("description") || ""),
      sale_start_at: toIso(form.get("sale_start_at")),
      registration_deadline: toIso(form.get("registration_deadline")),
      sessions: [{
        start_at: toIso(form.get("session_start_at")),
        end_at: toIso(form.get("session_end_at")),
        location: String(form.get("session_location") || "").trim() || location,
        capacity: Number(form.get("capacity")),
        ticket_types: [{
          name: String(form.get("ticket_name")),
          price: String(form.get("price")),
          quota: Number(form.get("quota")),
        }],
      }],
    };
    const created = await App.api("/api/events", { method: "POST", body });
    createPanel.classList.add("hidden");
    form.reset();
    App.toast("草稿已保存。", "success");
    await loadEvents();
    await selectEvent(created.event_id);
  });

  App.onSubmit(document.getElementById("event-form"), async (form) => {
    if (!selected) return;
    await App.api(`/api/events/${encodeURIComponent(selected)}`, {
      method: "PUT",
      body: {
        title: String(form.get("title")),
        location: String(form.get("location")),
        description: String(form.get("description") || ""),
        sale_start_at: toIso(form.get("sale_start_at")),
        registration_deadline: toIso(form.get("registration_deadline")),
      },
    });
    App.toast("活动已保存。", "success");
    await refreshAll();
  });

  document.getElementById("submit-event").addEventListener("click", async () => {
    if (!selected) return;
    try {
      await App.api(`/api/events/${encodeURIComponent(selected)}/submit`, { method: "POST" });
      App.toast("已提交审核。", "success");
      await refreshAll();
    } catch (error) {
      App.handleError(error);
    }
  });

  App.onSubmit(document.getElementById("add-session-form"), async (form) => {
    if (!selected) return;
    const body = {
      start_at: toIso(form.get("start_at")),
      end_at: toIso(form.get("end_at")),
      location: String(form.get("location") || ""),
      capacity: Number(form.get("capacity")),
      ticket_types: [{
        name: String(form.get("ticket_name")),
        price: String(form.get("price")),
        quota: Number(form.get("quota")),
      }],
    };
    await App.api(`/api/events/${encodeURIComponent(selected)}/sessions`, { method: "POST", body });
    form.reset();
    App.toast("场次已添加。", "success");
    await refreshAll();
  });

  App.onSubmit(document.getElementById("add-ticket-form"), async (form) => {
    const sessionId = String(form.get("session_id"));
    await App.api(`/api/sessions/${encodeURIComponent(sessionId)}/ticket-types`, {
      method: "POST",
      body: {
        name: String(form.get("name")),
        price: String(form.get("price")),
        quota: Number(form.get("quota")),
      },
    });
    App.toast("票种已添加。", "success");
    await refreshAll();
  });

  App.onSubmit(document.getElementById("update-session-form"), async (form) => {
    if (!selected) return;
    const sessionId = String(form.get("session_id"));
    const body = {
      start_at: toIso(form.get("start_at")),
      end_at: toIso(form.get("end_at")),
      location: String(form.get("location") || ""),
      capacity: Number(form.get("capacity")),
    };
    if (!body.start_at || !body.end_at) {
      throw new Error("场次开始与结束时间不能为空");
    }
    await App.api(`/api/sessions/${encodeURIComponent(sessionId)}`, {
      method: "PUT",
      body,
    });
    App.toast("场次已保存。", "success");
    await refreshAll();
  });

  App.onSubmit(document.getElementById("update-ticket-form"), async (form) => {
    const sessionId = String(form.get("session_id"));
    const ticketId = String(form.get("ticket_type_id"));
    if (!ticketId) return;
    await App.api(`/api/ticket-types/${encodeURIComponent(ticketId)}`, {
      method: "PUT",
      body: {
        session_id: sessionId,
        name: String(form.get("name")),
        price: String(form.get("price")),
        quota: Number(form.get("quota")),
      },
    });
    App.toast("票种已保存。", "success");
    await refreshAll();
  });

  document.getElementById("delete-ticket").addEventListener("click", async () => {
    const sessionId = document.getElementById("update-ticket-session").value;
    const ticketId = document.getElementById("update-ticket").value;
    if (!ticketId) return;
    if (!window.confirm("删除这个票种？已售出的票种会被拒绝。")) return;
    try {
      await App.api(`/api/ticket-types/${encodeURIComponent(ticketId)}`, {
        method: "DELETE",
        body: { session_id: sessionId },
      });
      App.toast("票种已删除。", "success");
      await refreshAll();
    } catch (error) {
      App.handleError(error);
    }
  });

  App.onSubmit(document.getElementById("assign-form"), async (form) => {
    const sessionId = String(form.get("session_id"));
    await App.api(`/api/sessions/${encodeURIComponent(sessionId)}/inspectors`, {
      method: "POST",
      body: { inspector: String(form.get("inspector")) },
    });
    App.toast("检票员已分配。", "success");
  });

  document.getElementById("revoke").addEventListener("click", async () => {
    const sessionId = document.getElementById("assign-session").value;
    const inspector = document.getElementById("assign-inspector").value;
    try {
      await App.api(`/api/sessions/${encodeURIComponent(sessionId)}/inspectors`, {
        method: "DELETE",
        body: { inspector },
      });
      App.toast("已撤销分配。", "success");
    } catch (error) {
      App.handleError(error);
    }
  });

  document.getElementById("load-stats").addEventListener("click", loadStats);
  document.getElementById("load-roster").addEventListener("click", loadRoster);
  document.getElementById("export-masked").addEventListener("click", async () => {
    if (!selected) return;
    try { await App.download(`/api/events/${encodeURIComponent(selected)}/export?scope=masked`); } catch (error) { App.handleError(error); }
  });
  document.getElementById("export-full").addEventListener("click", async () => {
    if (!selected) return;
    try { await App.download(`/api/events/${encodeURIComponent(selected)}/export?scope=full`); } catch (error) { App.handleError(error); }
  });

  App.onSubmit(document.getElementById("full-export-form"), async (form) => {
    if (!selected) return;
    await App.api(`/api/events/${encodeURIComponent(selected)}/export-requests`, {
      method: "POST",
      body: { purpose: String(form.get("purpose")) },
    });
    form.reset();
    App.toast("完整导出申请已提交，等待管理员审批。", "success");
  });

  App.onSubmit(document.getElementById("cancel-form"), async (form) => {
    if (!selected) return;
    if (!window.confirm("取消活动会失效全部有效报名并模拟退款，确认继续？")) return;
    const result = await App.api(`/api/events/${encodeURIComponent(selected)}/cancel`, {
      method: "POST",
      body: { reason: String(form.get("reason")) },
    });
    App.toast(`活动已取消：失效 ${result.invalidated} 条，退款 ${result.refunded} 条。`, "success");
    form.reset();
    await refreshAll();
  });

  App.onSubmit(document.getElementById("blacklist-form"), async (form) => {
    await App.api(`/api/blacklist/${encodeURIComponent(String(form.get("account")).trim())}`, {
      method: "POST",
      body: { reason: String(form.get("reason")) },
    });
    App.toast("已拉黑该参与者。", "success");
    form.reset();
  });

  document.getElementById("unblacklist").addEventListener("click", async () => {
    const account = document.querySelector('#blacklist-form [name="account"]').value.trim();
    if (!account) return;
    try {
      await App.api(`/api/blacklist/${encodeURIComponent(account)}`, { method: "DELETE" });
      App.toast("已解除拉黑。", "success");
    } catch (error) {
      App.handleError(error);
    }
  });

  document.getElementById("toggle-create").addEventListener("click", () => {
    createPanel.classList.toggle("hidden");
  });

  App.mount("organizer").then(async (data) => {
    if (!data) return;
    me = data;
    try {
      await loadInspectors();
      await loadEvents();
    } catch (error) {
      App.handleError(error);
    }
  });
})();
