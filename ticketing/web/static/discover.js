(function () {
  const form = document.getElementById("filters");
  const cards = document.getElementById("cards");
  const empty = document.getElementById("empty");
  const count = document.getElementById("result-count");
  const pagerLabel = document.getElementById("pager-label");
  const prev = document.getElementById("prev");
  const next = document.getElementById("next");
  let page = 1;
  let total = 0;
  let pages = 1;

  const fields = ["keyword", "location", "start_from", "organizer", "min_price", "max_price", "sort"];

  function hydrate() {
    const params = new URLSearchParams(location.search);
    fields.forEach((name) => {
      const input = form.elements.namedItem(name);
      if (input && params.get(name)) input.value = params.get(name);
    });
    if (params.get("page")) page = Math.max(1, Number(params.get("page")) || 1);
  }

  function params() {
    const query = new URLSearchParams();
    fields.forEach((name) => {
      const input = form.elements.namedItem(name);
      const value = input ? String(input.value).trim() : "";
      if (value) query.set(name, value);
    });
    query.set("page", String(page));
    query.set("size", "20");
    return query.toString();
  }

  function card(item) {
    const start = item.start_at ? new Date(item.start_at) : null;
    const date = start && !Number.isNaN(start.getTime())
      ? start.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" })
      : "—";
    const day = start && !Number.isNaN(start.getTime())
      ? `${start.toLocaleDateString("zh-CN", { weekday: "short" })} · ${start.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}`
      : "待定";
    const stamp = item.remaining > 0
      ? `<span class="stamp orange">余票 ${item.remaining}</span>`
      : `<span class="stamp dark">候补</span>`;
    return `
      <article class="ticket event-card">
        <div class="ticket-stub">
          <div>
            <div class="code">EV-${App.escape(String(item.event_id).slice(0, 6).toUpperCase())}</div>
            <div class="date">${App.escape(date)}</div>
            <div class="day">${App.escape(day)}</div>
          </div>
          <div class="barcode"></div>
        </div>
        <div class="body">
          <div class="between">
            <span class="eyebrow">${App.escape(item.location)}</span>
            ${stamp}
          </div>
          <h3>${App.escape(item.title)}</h3>
          <div class="meta">${App.escape(item.organizer_name)} · ${App.escape(item.location)}</div>
          <div class="bottom">
            <div class="price">${App.money(item.min_price)}<small> 起</small></div>
            <a class="btn btn-sm" href="/event.html?id=${encodeURIComponent(item.event_id)}">查看场次</a>
          </div>
        </div>
      </article>`;
  }

  async function load() {
    try {
      const data = await App.api(`/api/events?${params()}`);
      total = data.total || 0;
      const size = data.size || 20;
      pages = Math.max(1, Math.ceil(total / size));
      page = Math.min(Math.max(1, page), pages);
      count.textContent = String(total);
      cards.innerHTML = (data.items || []).map(card).join("");
      empty.classList.toggle("hidden", total !== 0);
      pagerLabel.textContent = `第 ${page} / ${pages} 页 · 共 ${total} 场`;
      prev.disabled = page <= 1;
      next.disabled = page >= pages;
      const url = new URL(location.href);
      const query = new URLSearchParams(params());
      query.delete("page");
      query.delete("size");
      if (query.toString()) url.search = query.toString();
      else url.search = "";
      if (page > 1) url.searchParams.set("page", String(page));
      history.replaceState(null, "", url);
    } catch (error) {
      App.handleError(error);
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    page = 1;
    load();
  });
  prev.addEventListener("click", () => { page -= 1; load(); });
  next.addEventListener("click", () => { page += 1; load(); });

  App.mount("discover").then((me) => {
    if (!me) return;
    hydrate();
    load();
  });
})();
