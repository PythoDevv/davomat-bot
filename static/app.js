const TG = window.Telegram.WebApp; TG.expand();
const H = { "Content-Type": "application/json", "X-Init-Data": TG.initData };
let T = {}, me = null;
const $ = (h) => { const d = document.createElement("div"); d.innerHTML = h; return d; };
const app = document.getElementById("app");
const api = (p, opt = {}) => fetch("/api" + p, { headers: H, ...opt }).then(r => r.json());

async function boot() {
  me = await api("/auth", { method: "POST" });
  T = await fetch("/api/i18n/" + me.language).then(r => r.json());
  render();
}

async function render() {
  const data = await api("/my/classrooms");
  app.innerHTML = `<h2>${T["menu.my_classrooms"] || "Classrooms"}</h2>`;
  const mk = (c, owner) => {
    const el = $(`<div class="card"><b>${owner ? "👑" : "🎓"} ${c.title}</b>
      <span class="muted">${c.member_count} 👥</span></div>`).firstChild;
    el.onclick = () => openClass(c.id, owner);
    app.appendChild(el);
  };
  data.owned.forEach(c => mk(c, true));
  data.joined.forEach(c => mk(c, false));
  const add = $(`<button class="primary">${T["menu.create_classroom"] || "➕"}</button>`).firstChild;
  add.onclick = async () => {
    const title = prompt(T["menu.create_classroom"] || "Title");
    if (title) { await api("/classrooms", { method: "POST", body: JSON.stringify({ title }) }); render(); }
  };
  app.appendChild(add);
  if (me.is_admin) {
    const d = $(`<button>📊 Dashboard</button>`).firstChild;
    d.onclick = dashboard; app.appendChild(d);
  }
}

async function openClass(cid, owner) {
  const d = await api("/classrooms/" + cid);
  app.innerHTML = `<h2>📘 ${d.classroom.title}</h2>`;
  if (owner) {
    const start = $(`<button class="primary">${T["attendance.start"]}</button>`).firstChild;
    start.onclick = async () => { await api(`/classrooms/${cid}/session/start`, { method: "POST" }); openClass(cid, owner); };
    app.appendChild(start);
    if (d.open_session) {
      const st = await api(`/sessions/${d.open_session.id}/stats`);
      app.appendChild(bar(st.present, st.total));
      const end = $(`<button>⏹</button>`).firstChild;
      end.onclick = async () => { await api(`/classrooms/${cid}/session/end`, { method: "POST" }); openClass(cid, owner); };
      app.appendChild(end);
    }
  } else if (d.open_session) {
    const c = $(`<button class="primary big">${T["attendance.confirm"]}</button>`).firstChild;
    c.onclick = async () => {
      await api(`/sessions/${d.open_session.id}/confirm`, { method: "POST" });
      c.textContent = T["attendance.confirmed"]; c.disabled = true;
    };
    app.appendChild(c);
  } else {
    app.appendChild($(`<p class="muted">—</p>`).firstChild);
  }
  const back = $(`<button>←</button>`).firstChild; back.onclick = render; app.appendChild(back);
}

function bar(present, total) {
  const pct = total ? Math.round(present / total * 100) : 0;
  return $(`<div class="stat"><div>📊 ${present}/${total}</div>
    <div class="track"><div class="fill" style="width:${pct}%"></div></div></div>`).firstChild;
}

async function dashboard() {
  const o = await api("/admin/overview");
  app.innerHTML = `<h2>📊 Dashboard</h2>
    <div class="card">👤 ${o.users}</div><div class="card">📘 ${o.classrooms}</div><div class="card">▶️ ${o.sessions}</div>`;
  const back = $(`<button>←</button>`).firstChild; back.onclick = render; app.appendChild(back);
}

boot();
