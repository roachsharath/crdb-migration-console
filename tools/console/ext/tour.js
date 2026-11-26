// Guided tour: a skippable first-visit overlay that walks the menu, replayable from How it works (#/help).
// Completion is remembered per user in localStorage ("mmx-tour-v1:<user>").
(function () {
  "use strict";
  const KEY = "mmx-tour-v1:" + ((typeof me !== "undefined" && me && me.user) || "");
  const STEPS = [
    {sel: null, title: "Welcome to the Migration Console", text: "A one-minute tour of where things are. Use Next and Back, or Skip to close it. You can replay it any time from How it works."},
    {sel: 'nav a[data-nav="help"]', title: "How it works", text: "Start here. The four stages (discover, explore, migrate, prove the application) and what each migration step does and changes."},
    {sel: 'nav a[data-nav="kit"]', title: "Diagnostic kits", text: "Two read-only kits: one reads the Oracle data dictionary, the other finds the SQL in the application code. Open each result as a report; no task needed."},
    {sel: 'nav a[data-nav="app"]', title: "Explore: Application", text: "Look through the application's code and the SQL it runs, before anything is migrated."},
    {sel: 'nav a[data-nav="explore"]', title: "Explore: Databases", text: "Browse the source and target databases: schemas, objects, sizes and sample rows. Read-only."},
    {sel: 'nav a[data-nav="tasks"]', title: "Migration tasks", text: "One task per schema. Each task runs the migration step by step (or one click to the cut-over gate), offline or online."},
    {sel: ".tabs", task: true, title: "Inside a task", text: "Each task has tabs: Overview, Diagnostic, Migration plan, Replication, Validation, Application (proves each statement gives the same results on both databases) and Logs.",
     none: "When you open a task it has tabs: Overview, Diagnostic, Migration plan, Replication, Validation, Application (proves each statement gives the same results on both databases) and Logs. Create your first task under Migration tasks."},
  ];
  const store = {
    get() { try { return localStorage.getItem(KEY); } catch { return undefined; } },
    set() { try { localStorage.setItem(KEY, String(Date.now())); } catch { /* private window: forget */ } },
  };

  const css = document.createElement("style");
  css.textContent = `.mmx-tour{position:fixed;inset:0;z-index:40;pointer-events:auto}
    .mmx-tour .shade{position:fixed;inset:0;background:rgba(10,8,20,.55)}
    .mmx-tour .spot{position:fixed;border-radius:8px;box-shadow:0 0 0 9999px rgba(10,8,20,.55);outline:2px solid var(--accent);outline-offset:2px;transition:all .2s ease;pointer-events:none}
    .mmx-tour .card{position:fixed;width:min(340px,calc(100vw - 32px));background:var(--panel);color:var(--fg);border:1px solid var(--line);border-radius:12px;box-shadow:0 20px 50px rgba(0,0,0,.35);padding:16px 18px;transition:top .2s ease,left .2s ease}
    .mmx-tour h3{margin:0 0 6px;font-size:16px}.mmx-tour p{margin:0;color:var(--muted)}
    .mmx-tour .ft{display:flex;align-items:center;gap:8px;margin-top:14px}.mmx-tour .ft .n{color:var(--muted);font-size:12px;margin-right:auto}
    @media (prefers-reduced-motion:reduce){.mmx-tour .spot,.mmx-tour .card{transition:none}}`;
  document.head.appendChild(css);

  let root = null, idx = 0, taskName = undefined;

  let ownNav = false;   // true while the tour itself changes the page (the task-tabs step)
  function close(done) {
    if (done) store.set();
    if (!root) return;
    root.remove(); root = null;
    window.removeEventListener("resize", place); window.removeEventListener("keydown", onKey, true);
    window.removeEventListener("hashchange", onHash);
  }
  function onHash() { if (root && !ownNav) close(true); }   // the user went elsewhere (Back button, link): stop the tour
  function onKey(e) {
    if (!root) return;
    if (e.key === "Escape") { e.preventDefault(); close(true); }
    else if (e.key === "ArrowRight") { e.preventDefault(); go(idx + 1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); go(idx - 1); }
  }
  function visible(el) { if (!el) return null; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 ? r : null; }
  function place() {
    if (!root) return;
    const st = STEPS[idx], el = st.sel && document.querySelector(st.sel), r = visible(el);
    const spot = root.querySelector(".spot"), shade = root.querySelector(".shade"), card = root.querySelector(".card");
    const vw = window.innerWidth, vh = window.innerHeight, cw = card.offsetWidth || 340, ch = card.offsetHeight || 160;
    if (!r) {   // nothing to point at (welcome, narrow screen, no task): centred card on a plain shade
      spot.style.display = "none"; shade.style.display = "";
      card.style.left = Math.max(16, (vw - cw) / 2) + "px"; card.style.top = Math.max(16, (vh - ch) / 3) + "px"; return;
    }
    shade.style.display = "none"; spot.style.display = "";
    Object.assign(spot.style, {left: r.left - 4 + "px", top: r.top - 4 + "px", width: r.width + 8 + "px", height: r.height + 8 + "px"});
    let left = r.right + 16, top = r.top - 8;                          // menu items: card to the right
    if (left + cw > vw - 16) { left = Math.min(Math.max(16, r.left), vw - cw - 16); top = r.bottom + 14; }   // wide targets: below
    if (top + ch > vh - 16) top = Math.max(16, r.top - ch - 14);
    card.style.left = left + "px"; card.style.top = Math.max(16, top) + "px";
  }
  async function go(i) {
    if (!root) return;
    if (i < 0) i = 0;
    if (i >= STEPS.length) return close(true);
    idx = i;
    const st = STEPS[i];
    let text = st.text;
    if (st.task) {
      if (taskName === undefined) { try { const ts = await api("/api/tasks"); taskName = ts.length ? ts[0].name : null; } catch { taskName = null; } }
      if (!root || idx !== i) return;
      if (taskName) {
        const want = "#/task/" + encodeURIComponent(taskName) + "/overview";
        if (!location.hash.startsWith("#/task/" + encodeURIComponent(taskName))) { ownNav = true; location.hash = want; await new Promise(r => setTimeout(r, 50)); }
        for (let k = 0; k < 40 && !visible(document.querySelector(st.sel)); k++) await new Promise(r => setTimeout(r, 100));
        ownNav = false;
        if (!root || idx !== i) return;
      } else text = st.none;
    }
    const card = root.querySelector(".card");
    card.querySelector("h3").textContent = st.title;
    card.querySelector("p").textContent = text;
    card.querySelector(".n").textContent = `${i + 1} of ${STEPS.length}`;
    card.querySelector('[data-t="back"]').disabled = i === 0;
    card.querySelector('[data-t="next"]').textContent = i === STEPS.length - 1 ? "Finish" : "Next";
    const el = st.sel && document.querySelector(st.sel);
    if (el && el.scrollIntoView) el.scrollIntoView({block: "nearest"});
    place();
    card.querySelector('[data-t="next"]').focus();
  }
  function startTour() {
    close(false);
    idx = 0; taskName = undefined;
    root = document.createElement("div"); root.className = "mmx-tour";
    root.innerHTML = `<div class="shade"></div><div class="spot"></div><div class="card" role="dialog" aria-modal="true" aria-labelledby="mmxTourT">
      <h3 id="mmxTourT"></h3><p></p><div class="ft"><span class="n"></span><button class="btn link" data-t="skip">Skip</button><button class="btn" data-t="back">Back</button><button class="btn primary" data-t="next">Next</button></div></div>`;
    root.querySelector('[data-t="skip"]').onclick = () => close(true);
    root.querySelector('[data-t="back"]').onclick = () => go(idx - 1);
    root.querySelector('[data-t="next"]').onclick = () => go(idx + 1);
    root.addEventListener("click", e => { if (!e.target.closest(".card")) close(true); });   // click outside the card closes it
    document.body.appendChild(root);
    window.addEventListener("resize", place); window.addEventListener("keydown", onKey, true); window.addEventListener("hashchange", onHash);
    go(0);
  }
  window.MMXTour = {start: startTour, close, steps: STEPS, _state: () => ({open: !!root, idx})};

  // "Take the tour" on How it works: help() re-renders #view, so watch it
  function addButton() {
    const page = (location.hash.replace(/^#\/?/, "") || "help").split("/")[0];
    if (page !== "help" || document.getElementById("mmxTourBtn")) return;
    const head = view.querySelector(".head"); if (!head) return;
    const b = document.createElement("button"); b.className = "btn"; b.id = "mmxTourBtn"; b.textContent = "Take the tour"; b.onclick = startTour;
    head.appendChild(b);
  }
  new MutationObserver(addButton).observe(view, {childList: true});
  addButton();

  // First visit: start once, only on the How it works page, only on a local (single-team) console, never under browser
  // automation. On the shared sandbox console it starts only from the "Take the tour" button.
  const onHelp = () => ((location.hash.replace(/^#\/?/, "") || "help").split("/")[0]) === "help";
  if (store.get() === null && !(me && me.mode === "sandbox") && !navigator.webdriver) {
    let tries = 0;
    const t = setInterval(() => {
      const app = document.getElementById("app");
      if (app && !app.classList.contains("hidden")) {
        clearInterval(t);
        if (!root && onHelp() && !document.querySelector("#modalRoot .modal")) startTour();
      } else if (++tries > 50) clearInterval(t);
    }, 200);
  }
})();
