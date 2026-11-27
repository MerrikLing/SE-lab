(function () {
  const list = document.getElementById("registrations");
  const regEmpty = document.getElementById("reg-empty");
  const regCount = document.getElementById("reg-count");
  const messages = document.getElementById("messages-list");
  const msgCount = document.getElementById("msg-count");
  const reports = document.getElementById("reports-list");
  const reportCount = document.getElementById("report-count");
  let me = null;

  const CANCELLABLE = new Set(["registered", "waitlisted"]);
  const TICKETABLE = new Set(["registered", "checked_in"]);

  function record(item) {
    const seat = item.waitlist_no ? `候补号 ${item.waitlist_no}` : item.seat_no ? `座位 ${item.seat_no}` : "";
    const actions = [];
    if (TICKETABLE.has(item.status)) {
      actions.push(`<button class="btn btn-sm" data-ticket="${App.escape(item.registration_id)}" type="button">查看票证</button>`);
    }
    if (CANCELLABLE.has(item.status)) {
      actions.push(`<button class="btn btn-sm btn-ghost" data-cancel="${App.escape(item.registration_id)}" type="button">取消报名</button>`);
    }
    return `
      <article class="record" data-id="${App.escape(item.registration_id)}">
        <div>
          <div class="between" style="align-items:flex-start">
            <div>
              <h3>${App.escape(item.event_title || "活动")}</h3>
              <div class="meta">${App.escape(App.fmtDateTime(item.session_start_at))} · ${App.escape(item.session_location)} · ${App.escape(item.ticket_type)}</div>
              <div class="meta">${App.escape(seat)} ${item.checked_in_at ? `· 签到 ${App.escape(App.fmtDateTime(item.checked_in_at))}` : ""}</div>
            </div>
            <div class="row gap6">${App.statusStamp(item.status)} ${App.statusStamp(item.payment_status)}</div>
          </div>
          <div class="ticket-code-slot hidden" data-code></div>
        </div>
        <div class="actions">
          <a class="btn btn-sm btn-ghost" href="/event.html?id=${encodeURIComponent(item.event_id)}">活动详情</a>
          ${actions.join("")}
        </div>
      </article>`;
  }

  async function loadRegistrations() {
    const data = await App.api("/api/registrations/mine");
    regCount.textContent = `${data.length} 条`;
    regEmpty.classList.toggle("hidden", data.length !== 0);
    list.innerHTML = data.map(record).join("");

    list.querySelectorAll("[data-ticket]").forEach((button) => {
      button.addEventListener("click", async () => {
        const card = button.closest(".record");
        const box = card.querySelector("[data-code]");
        try {
          const ticket = await App.api(`/api/registrations/${encodeURIComponent(button.dataset.ticket)}/ticket`);
          App.TicketPresentation.render(box, ticket.code);
          box.classList.remove("hidden");
          App.toast("票证已生成，出示给检票员扫码。", "success");
        } catch (error) {
          App.handleError(error);
        }
      });
    });

    list.querySelectorAll("[data-cancel]").forEach((button) => {
      button.addEventListener("click", async () => {
        if (!window.confirm("取消这条报名？若场次有候补，名额会自动递补。")) return;
        try {
          await App.api(`/api/registrations/${encodeURIComponent(button.dataset.cancel)}/cancel`, { method: "POST" });
          App.toast("已取消报名。", "success");
          await loadRegistrations();
        } catch (error) {
          App.handleError(error);
        }
      });
    });
  }

  async function loadMessages() {
    const data = await App.api("/api/messages");
    msgCount.textContent = `${data.filter((item) => !item.read_at).length} 条未读 / ${data.length} 条`;
    if (!data.length) {
      messages.innerHTML = '<div class="empty" style="margin:0">暂时没有消息。报名、候补与审核结果会出现在这里。</div>';
      return;
    }
    messages.innerHTML = data.map((item) => `
      <div class="message-item ${item.read_at ? "" : "unread"}">
        <div>
          <div class="title"><strong>${App.escape(item.payload.title || item.type)}</strong></div>
          <div class="body">${App.escape(item.payload.body || "")}</div>
          <div class="mono muted" style="font-size:8px;margin-top:6px">${App.escape(App.fmtDateTime(item.created_at))}</div>
        </div>
        ${item.read_at ? "" : `<button class="btn btn-sm btn-ghost" data-read="${App.escape(item.id)}" type="button">标记已读</button>`}
      </div>`).join("");
    messages.querySelectorAll("[data-read]").forEach((button) => {
      button.addEventListener("click", async () => {
        try {
          await App.api(`/api/messages/${encodeURIComponent(button.dataset.read)}/read`, { method: "POST" });
          await loadMessages();
        } catch (error) {
          App.handleError(error);
        }
      });
    });
  }

  async function loadReports() {
    const data = await App.api("/api/reports/mine");
    reportCount.textContent = `${data.length} 条`;
    if (!data.length) {
      reports.innerHTML = '<div class="empty" style="margin:0">还没有举报记录。</div>';
      return;
    }
    reports.innerHTML = data.map((item) => `
      <div class="message-item">
        <div>
          <div class="title">${App.escape(item.reason)}</div>
          <div class="body">${item.result_note ? `处理结论：${App.escape(item.result_note)}` : "等待管理员处理。"}</div>
          <div class="mono muted" style="font-size:8px;margin-top:6px">${App.escape(App.fmtDateTime(item.created_at))}</div>
        </div>
        ${App.statusStamp(item.status)}
      </div>`).join("");
  }

  App.mount("my").then(async (data) => {
    if (!data) return;
    me = data;
    const applyPanel = document.getElementById("apply-panel");
    const showApply = me.user.roles.includes("participant") && !me.user.roles.includes("organizer");
    applyPanel.classList.toggle("hidden", !showApply);
    const applyForm = document.getElementById("apply-form");
    if (showApply) {
      App.onSubmit(applyForm, async (form) => {
        await App.api("/api/organizer-applications", {
          method: "POST",
          body: { reason: String(form.get("reason")) },
        });
        applyForm.reset();
        App.toast("申请已提交，等待管理员审批。", "success");
      });
    }

    try {
      await Promise.all([loadRegistrations(), loadMessages(), loadReports()]);
      if (location.hash === "#messages") document.getElementById("messages").scrollIntoView({ behavior: "smooth" });
    } catch (error) {
      App.handleError(error);
    }
  });
})();
