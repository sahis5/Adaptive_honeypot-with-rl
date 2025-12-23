fetch("/api/timeline")
  .then(res => res.json())
  .then(events => {
    const container = document.getElementById("timeline");
    if (!container) return;

    events.forEach(e => {
      const div = document.createElement("div");
      div.className = "timeline-item";
      div.innerHTML = `
        <b>${e.attack_type}</b>
        (${Math.round(e.confidence * 100)}%)
        from <i>${e.src_ip}</i>
        → <span>${e.route}</span>
      `;
      container.appendChild(div);
    });
  });
