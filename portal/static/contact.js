(() => {
  const list = document.querySelector("#contact-call-list");
  if (!list) return;
  const notice = document.querySelector("#call-notice");
  let lastIncoming;
  let previous;
  async function refresh() {
    if (document.hidden) {
      window.setTimeout(refresh, 4000);
      return;
    }
    try {
      const response = await fetch(list.dataset.listUrl, { cache: "no-store" });
      if (!response.ok) throw new Error("Unable to load calls");
      const calls = await response.json();
      const incoming = calls.find(call => call.incoming);
      const content = JSON.stringify(calls);
      if (content !== previous) {
        const items = calls.map(call => {
          const row = document.createElement("li");
          const link = document.createElement("a");
          const meta = document.createElement("div");
          const url = new URL(list.dataset.pageUrl, window.location.origin);
          url.searchParams.set("call", call.id);
          link.href = url.href;
          link.className = "text-link";
          link.textContent = call.label;
          meta.className = "meta";
          meta.textContent = [call.time, call.status].filter(Boolean).join(" · ");
          row.className = "row";
          row.append(link, meta);
          return row;
        });
        if (items.length) list.replaceChildren(...items);
        else {
          const empty = document.createElement("li");
          empty.className = "hint";
          empty.textContent = "Звонков пока нет.";
          list.replaceChildren(empty);
        }
        previous = content;
      }
      if (incoming && incoming.id !== lastIncoming) {
        const url = new URL(list.dataset.pageUrl, window.location.origin);
        url.searchParams.set("call", incoming.id);
        const link = document.createElement("a");
        link.href = url.href;
        link.className = "text-link";
        link.textContent = "Новый входящий звонок";
        notice.replaceChildren(link);
      } else if (!incoming || !notice.querySelector("a")) {
        notice.textContent = "";
      }
      lastIncoming = incoming?.id;
    } catch {
      notice.textContent = "Не удалось обновить список звонков";
    } finally {
      window.setTimeout(refresh, 4000);
    }
  }
  refresh();
})();
