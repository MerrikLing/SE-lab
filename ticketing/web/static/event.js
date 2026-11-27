(function () {
  const root = document.getElementById("detail");
  const eventId = App.query("id");
  let me = null;
  let detail = null;

  function outcomeLabel(status) {
    return {
      registered: "已报名",
      waitlisted: "已进入候补",
      already_registered: "已有有效报名",
      session_closed: "场次已结束",
    }[status] || status;
  }

  function ticketOptions(session) {
    return (session.ticket_types || []).map((ticket) => `
      <label class="ticket-option">
        <span>${App.escape(ticket.name)} · 余 ${ticket.remaining}</span>
        <span class="price">${App.money(ticket.price)}</span>
      </label>`).join("");
  }

  function render(data) {
    const sessions = data.sessions || [];
    const sessionOptions = sessions.map((session) => `
      <option value="${App.escape(session.session_id)}">
        ${App.escape(App.fmtDateTime(session.start_at))} · ${App.escape(session.location)} · 余 ${session.remaining}
      </option>`).join("");
    const sessionCards = sessions.map((session) => `
      <article class="session-card">
        <div class="head">
          <div>
            <div class="when">${App.escape(App.fmtDateTime(session.start_at))} — ${App.escape(App.fmtDateTime(session.end_at))}</div>
            <div class="place">${App.escape(session.location)}</div>
          </div>
          <span class="stamp ${session.remaining > 0 ? "orange" : "dark"}">${session.remaining > 0 ? `余票 ${session.remaining}` : "满员候补"}</span>
        </div>
        <div class="meter-row">
          <div class="meter"><i style="width:${session.capacity ? Math.min(100, session.booked / session.capacity * 100) : 0}%"></i></div>
          <span class="mono muted" style="font-size:8px">${session.booked}/${session.capacity}</span>
        </div>
        <div class="ticket-options">${ticketOptions(session)}</div>
      </article>`).join("");

    root.innerHTML = `
      <section class="detail-head">
        <div>
          <div class="eyebrow">${App.escape(data.category)} / ${App.escape(data.organizer_name)}</div>
          <h1 class="display">${App.escape(data.title)}</h1>
          <div class="meta">${App.escape(data.location)} · ${App.escape(App.fmtDateTime(data.start_at))}<br>
            开售 ${App.escape(App.fmtDateTime(data.sale_start_at))} · 报名截止 ${App.escape(App.fmtDateTime(data.registration_deadline))}</div>
        </div>
        <div class="rating">
          <strong>${Number(data.average_rating || 0).toFixed(1)}</strong>
          <div class="eyebrow">平均评分</div>
        </div>
      </section>

      <div class="detail-grid">
        <div>
          <section class="panel" style="margin-bottom:16px">
            <h2>场次与票种</h2>
            ${sessionCards || '<div class="empty">暂无可报名场次。</div>'}
          </section>
          <section class="panel">
            <h2>观演评价</h2>
            <p class="muted" style="font-size:11px;line-height:1.6">仅已签到的参与者可评价，每场次限 1 条且发布后不可修改。</p>
            <form id="evaluate-form" class="stack" style="margin-top:10px">
              <div class="field">
                <label for="eval-session">场次</label>
                <select class="input" id="eval-session" name="session_id">${sessions.map((s) => `<option value="${App.escape(s.session_id)}">${App.escape(App.fmtDateTime(s.start_at))}</option>`).join("")}</select>
              </div>
              <div class="form-row">
                <div class="field">
                  <label for="eval-rating">评分</label>
                  <select class="input" id="eval-rating" name="rating"><option>5</option><option>4</option><option>3</option><option>2</option><option>1</option></select>
                </div>
                <div class="field">
                  <label for="eval-content">短评</label>
                  <input class="input" id="eval-content" name="content" placeholder="一句话">
                </div>
              </div>
              <button class="btn btn-sm" type="submit">提交评价</button>
            </form>
          </section>
        </div>

        <aside>
          <section class="panel" style="margin-bottom:16px">
            <div class="between">
              <h2 style="margin:0">报名</h2>
              <button class="btn btn-sm btn-ghost" id="favorite" type="button">${data.is_favorite ? "已收藏" : "收藏"}</button>
            </div>
            <p class="muted" style="font-size:10px;line-height:1.55;margin:8px 0 12px">同一场次每位参与者限 1 张；一次最多代 3 人报名；重复提交返回原结果。</p>
            <form id="register-form" class="stack">
              <div class="field">
                <label for="reg-session">场次</label>
                <select class="input" id="reg-session" name="session_id">${sessionOptions}</select>
              </div>
              <div class="field">
                <label for="reg-ticket">票种</label>
                <select class="input" id="reg-ticket" name="ticket_type_id"></select>
              </div>
              <div class="field">
                <label for="reg-beneficiaries">报名人账号</label>
                <input class="input" id="reg-beneficiaries" name="beneficiaries" value="${App.escape(me.user.account)}">
                <div class="hint">本人报名保持默认；代他人报名用英文逗号分隔，最多 3 个账号。</div>
              </div>
              <button class="btn btn-primary btn-block" type="submit">确认报名</button>
            </form>
            <div id="register-result" class="notice hidden" style="margin-top:10px"></div>
          </section>

          <section class="panel">
            <h2>举报活动</h2>
            <button class="btn btn-sm btn-ghost" id="report-toggle" type="button">填写举报</button>
            <form id="report-form" class="stack hidden" style="margin-top:10px">
              <div class="field">
                <label for="report-reason">原因</label>
                <textarea class="input" id="report-reason" name="reason" rows="3" placeholder="说明问题"></textarea>
              </div>
              <button class="btn btn-sm btn-accent" type="submit">提交举报</button>
            </form>
          </section>
        </aside>
      </div>`;

    wire(data, sessions);
  }

  function refreshTickets(sessions) {
    const sessionSelect = document.getElementById("reg-session");
    const ticketSelect = document.getElementById("reg-ticket");
    function update() {
      const session = sessions.find((item) => item.session_id === sessionSelect.value);
      ticketSelect.innerHTML = session
        ? session.ticket_types.map((ticket) => `<option value="${App.escape(ticket.ticket_type_id)}">${App.escape(ticket.name)} · ${App.money(ticket.price)} · 余 ${ticket.remaining}</option>`).join("")
        : "";
    }
    sessionSelect.addEventListener("change", update);
    update();
  }

  function wire(data, sessions) {
    refreshTickets(sessions);

    const favorite = document.getElementById("favorite");
    favorite.addEventListener("click", async () => {
      try {
        const result = await App.api(`/api/favorites/${encodeURIComponent(eventId)}`, {
          method: data.is_favorite ? "DELETE" : "POST",
        });
        data.is_favorite = result.is_favorite;
        favorite.textContent = data.is_favorite ? "已收藏" : "收藏";
        App.toast(data.is_favorite ? "已加入收藏，开售前会提醒。" : "已取消收藏。", "success");
      } catch (error) {
        App.handleError(error);
      }
    });

    const reportToggle = document.getElementById("report-toggle");
    const reportForm = document.getElementById("report-form");
    reportToggle.addEventListener("click", () => reportForm.classList.toggle("hidden"));
    App.onSubmit(reportForm, async (form) => {
      await App.api("/api/reports", {
        method: "POST",
        body: { event_id: eventId, reason: String(form.get("reason")) },
      });
      reportForm.reset();
      App.toast("举报已提交，可在我的举报中查看结果。", "success");
    });

    App.onSubmit(document.getElementById("register-form"), async (form) => {
      const beneficiaries = String(form.get("beneficiaries") || "")
        .split(",").map((item) => item.trim()).filter(Boolean);
      const outcome = await App.api("/api/registrations", {
        method: "POST",
        headers: { "Idempotency-Key": App.newKey() },
        body: {
          event_id: eventId,
          session_id: String(form.get("session_id")),
          ticket_type_id: String(form.get("ticket_type_id")),
          beneficiaries: beneficiaries.length ? beneficiaries : [me.user.account],
        },
      });
      const result = document.getElementById("register-result");
      result.classList.remove("hidden");
      result.innerHTML = (outcome.outcomes || []).map((item) => {
        const detail = item.waitlist_no ? `候补号 ${item.waitlist_no}` : item.seat_no ? `座位号 ${item.seat_no}` : "";
        return `<div>${App.escape(item.participant_id.slice(0, 8))} · ${App.escape(outcomeLabel(item.status))} ${App.escape(detail)}</div>`;
      }).join("") + '<div style="margin-top:8px"><a class="link" href="/my.html">去我的票夹查看票证</a></div>';
      App.toast("报名请求已处理。", "success");
    });

    App.onSubmit(document.getElementById("evaluate-form"), async (form) => {
      await App.api("/api/evaluations", {
        method: "POST",
        body: {
          event_id: eventId,
          session_id: String(form.get("session_id")),
          rating: Number(form.get("rating")),
          content: String(form.get("content") || ""),
        },
      });
      App.toast("评价已发布。", "success");
      form.reset();
      await load();
    });
  }

  async function load() {
    detail = await App.api(`/api/events/${encodeURIComponent(eventId)}`);
    render(detail);
  }

  if (!eventId) {
    root.innerHTML = '<div class="empty">缺少活动编号。<a class="link" href="/discover.html">返回发现</a></div>';
  } else {
    App.mount("discover").then(async (data) => {
      if (!data) return;
      me = data;
      try {
        await load();
      } catch (error) {
        root.innerHTML = `<div class="empty">${App.escape(error.message)}</div>`;
      }
    });
  }
})();
