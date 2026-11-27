(function () {
  const sessionsBox = document.getElementById("sessions");
  const scanSession = document.getElementById("scan-session");
  const rosterSession = document.getElementById("roster-session");
  const scanResult = document.getElementById("scan-result");
  const makeupResult = document.getElementById("makeup-result");
  const roster = document.getElementById("roster");
  const codeInput = document.querySelector('#scan-form [name="code"]');
  if (codeInput && window.App && App.TicketPresentation) {
    App.TicketPresentation.attachScanner(codeInput);
  }

  function outcomeText(outcome) {
    return {
      checked_in: "签到成功",
      already_checked_in: "已签到（重复扫码）",
    }[outcome] || outcome;
  }

  async function loadSessions() {
    const data = await App.api("/api/inspector/sessions");
    if (!data.length) {
      sessionsBox.innerHTML = '<div class="empty" style="margin:0">还没有被分配场次。请联系组织者。</div>';
      return;
    }
    sessionsBox.innerHTML = data.map((session) => `
      <article class="session-card">
        <div class="head">
          <div>
            <div class="when">${App.escape(App.fmtDateTime(session.start_at))} — ${App.escape(App.fmtDateTime(session.end_at))}</div>
            <div class="place">${App.escape(session.event_title)} · ${App.escape(session.location)}</div>
          </div>
          <span class="stamp ${session.remaining > 0 ? "orange" : "dark"}">${session.booked}/${session.capacity}</span>
        </div>
        <div class="ticket-option" style="margin-top:8px">
          <span>已签到 ${session.stats ? session.stats.checked_in : "—"} · 缺席 ${session.stats ? session.stats.absent : "—"}</span>
          <span class="mono">${session.settled_at ? "已结算" : "进行中"}</span>
        </div>
      </article>`).join("");
    const options = data.map((session) => `<option value="${App.escape(session.session_id)}">${App.escape(session.event_title)} · ${App.escape(App.fmtDateTime(session.start_at))}</option>`).join("");
    scanSession.innerHTML = options;
    rosterSession.innerHTML = options;
  }

  async function loadRoster() {
    const sessionId = rosterSession.value;
    if (!sessionId) return;
    try {
      const rows = await App.api(`/api/sessions/${encodeURIComponent(sessionId)}/roster`);
      roster.innerHTML = rows.length
        ? `<table class="table"><thead><tr><th>报名号</th><th>姓名</th><th>手机</th><th>状态</th><th>票种</th><th>座位/候补</th><th>签到</th></tr></thead><tbody>${rows.map((row) => `<tr><td class="num">${App.escape(row.registration_id)}</td><td>${App.escape(row.participant_name)}</td><td class="num">${App.escape(row.phone)}</td><td>${App.statusStamp(row.status)}</td><td>${App.escape(row.ticket_type)}</td><td class="num">${row.seat_no || row.waitlist_no || ""}</td><td class="num">${App.escape(App.fmtDateTime(row.checked_in_at))}</td></tr>`).join("")}</tbody></table>`
        : '<div class="empty" style="margin:0">暂无报名。</div>';
    } catch (error) {
      App.handleError(error);
    }
  }

  App.onSubmit(document.getElementById("scan-form"), async (form) => {
    try {
      const result = await App.api("/api/checkin/scan", {
        method: "POST",
        body: {
          session_id: String(form.get("session_id")),
          code: String(form.get("code")),
        },
      });
      scanResult.classList.remove("hidden");
      scanResult.classList.toggle("ok", result.outcome === "checked_in");
      scanResult.textContent = `${outcomeText(result.outcome)} · ${App.fmtDateTime(result.checked_in_at)}`;
      if (result.outcome === "checked_in") form.reset();
      App.toast(outcomeText(result.outcome), "success");
      await loadSessions();
    } catch (error) {
      scanResult.classList.remove("hidden", "ok");
      scanResult.textContent = error.message;
      throw error;
    }
  });

  App.onSubmit(document.getElementById("makeup-form"), async (form) => {
    try {
      const result = await App.api(`/api/checkin/${encodeURIComponent(String(form.get("registration_id")).trim())}/makeup`, {
        method: "POST",
        body: { reason: String(form.get("reason")) },
      });
      makeupResult.classList.remove("hidden");
      makeupResult.classList.add("ok");
      makeupResult.textContent = `补签成功 · ${App.fmtDateTime(result.checked_in_at)}`;
      form.reset();
      App.toast("补签成功。", "success");
    } catch (error) {
      makeupResult.classList.remove("hidden");
      makeupResult.classList.remove("ok");
      makeupResult.textContent = error.message;
      throw error;
    }
  });

  document.getElementById("load-roster").addEventListener("click", loadRoster);

  App.mount("inspector").then(async (data) => {
    if (!data) return;
    try {
      await loadSessions();
    } catch (error) {
      App.handleError(error);
    }
  });
})();
