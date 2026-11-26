// Customer branding: customer name, logo and accent colour in the header and the browser title (see ext/brand.py).
// Admin page: Admin > Branding (#/branding).
(function () {
  "use strict";
  const MAX = 200 * 1024, TYPES = ["image/png", "image/jpeg", "image/svg+xml"];
  const BASE_TITLE = "Migration Console";
  let brand = {customer: "", logo_data_url: "", accent: ""};

  const css = document.createElement("style");
  css.textContent = `.mmx-blogo{height:26px;max-width:120px;object-fit:contain;background:#fff;border-radius:5px;padding:2px 4px}
    .mmx-bfor{font-weight:400;color:var(--nav-muted);font-size:13px}
    .mmx-bprev{display:flex;align-items:center;gap:10px;padding:10px 14px;border-radius:8px;background:var(--nav);color:var(--nav-fg);font-weight:700}
    .mmx-bprev img{height:26px;max-width:120px;object-fit:contain;background:#fff;border-radius:5px;padding:2px 4px}
    .mmx-bcolor{display:flex;gap:8px;align-items:center}.mmx-bcolor input[type=color]{width:46px;height:36px;padding:2px;cursor:pointer}`;
  document.head.appendChild(css);
  const accentStyle = document.createElement("style"); accentStyle.id = "mmx-brand-accent"; document.head.appendChild(accentStyle);

  function inkFor(hex) {   // white or dark text on the accent, whichever reads better
    const n = parseInt(hex.slice(1), 16), c = [n >> 16, (n >> 8) & 255, n & 255].map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2] > 0.4 ? "#16191f" : "#fff";
  }
  function applyAccent(hex) {
    if (!/^#[0-9a-f]{6}$/i.test(hex || "")) { accentStyle.textContent = ""; return; }
    // dark mode: lift the colour towards white so it stays readable on dark panels
    accentStyle.textContent = `:root{--accent:${hex};--accent-ink:${inkFor(hex)};--accent-soft:color-mix(in srgb,${hex} 13%,#fff)}
      @media (prefers-color-scheme:dark){:root:not([data-theme=light]){--accent:color-mix(in srgb,${hex} 70%,#fff);--accent-ink:#120e22;--accent-soft:color-mix(in srgb,${hex} 25%,#181b23)}}
      :root[data-theme=dark]{--accent:color-mix(in srgb,${hex} 70%,#fff);--accent-ink:#120e22;--accent-soft:color-mix(in srgb,${hex} 25%,#181b23)}`;
  }
  function applyHeader(b) {
    const el = document.querySelector("#app .top .brand"); if (!el) return;
    if (!el.dataset.mmxOrig) el.dataset.mmxOrig = el.innerHTML;
    el.innerHTML = el.dataset.mmxOrig;
    if (!b.customer && !b.logo_data_url) return;
    const sub = el.querySelector("span:not(.logo)");
    const s = document.createElement("span"); s.className = "mmx-bfor"; s.textContent = b.customer ? "for " + b.customer : "";
    if (sub) sub.replaceWith(s); else el.appendChild(s);
    if (b.logo_data_url) { const img = document.createElement("img"); img.className = "mmx-blogo"; img.alt = b.customer ? b.customer + " logo" : "customer logo"; img.src = b.logo_data_url; el.appendChild(img); }
  }
  function apply(b) {
    brand = Object.assign({customer: "", logo_data_url: "", accent: "", sso: brand.sso}, b || {});   // save/reset replies omit sso
    applyAccent(brand.accent); applyHeader(brand);
    document.title = brand.customer ? `${BASE_TITLE} · ${brand.customer}` : BASE_TITLE;
    const out = document.getElementById("logout"); if (out) out.classList.toggle("hidden", !!brand.sso);   // SSO: sign out at the proxy
  }
  window.MMXBrand = {get: () => brand, apply};

  api("/api/x/brand").then(apply).catch(() => {});

  if (!(me && me.admin)) return;
  MMX.nav.push({sec: "Admin", href: "#/branding", key: "branding", label: "Branding"});
  MMX.pages.branding = () => {
    let logo = brand.logo_data_url || "";
    view.innerHTML = `<div class="crumb">Admin</div><div class="head"><div><h1>Branding</h1><p>Show the customer's name and logo in the console and in reports.</p></div></div>
      <div class="panel"><div class="ph"><h2>Customer look</h2></div><div class="pb">
        <div class="row2"><div><label for="bCust">Customer name <small>(header shows "for &lt;name&gt;")</small></label><input id="bCust" maxlength="60" placeholder="Acme Corp"></div>
          <div><label for="bAccHex">Accent colour <small>(buttons, highlights)</small></label><div class="mmx-bcolor"><input type="color" id="bAcc" value="#6933ff"><input id="bAccHex" placeholder="default" maxlength="7" style="max-width:130px"><button class="btn link" id="bAccClr">Use default</button></div></div></div>
        <label for="bLogo">Logo <small>(PNG, JPEG or SVG, 200 KB at most; SVGs with scripts or external links are refused)</small></label>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><input type="file" id="bLogo" accept="image/png,image/jpeg,image/svg+xml" style="max-width:360px"><button class="btn link" id="bLogoClr">Remove logo</button></div>
        <label>Preview</label><div class="mmx-bprev" id="bPrev"></div>
        <div style="display:flex;gap:8px;margin-top:16px;flex-wrap:wrap"><button class="btn primary" id="bSave">Save</button><button class="btn danger" id="bReset">Reset to default</button></div>
        <p class="hint">Reports read this from <span class="mono">GET /api/x/brand</span>.</p></div></div>`;
    const $ = s => view.querySelector(s);
    $("#bCust").value = brand.customer || "";
    $("#bAccHex").value = brand.accent || ""; if (brand.accent) $("#bAcc").value = brand.accent;
    const preview = () => {
      const p = $("#bPrev"); p.innerHTML = `<span class="logo" style="background:${/^#[0-9a-f]{6}$/i.test($("#bAccHex").value) ? $("#bAccHex").value : "var(--accent)"}">MC</span>Migration Console`;
      const s = document.createElement("span"); s.className = "mmx-bfor"; s.textContent = $("#bCust").value.trim() ? "for " + $("#bCust").value.trim() : "· Oracle → CockroachDB"; p.appendChild(s);
      if (logo) { const i = document.createElement("img"); i.src = logo; i.alt = ""; p.appendChild(i); }
    };
    $("#bCust").oninput = preview;
    $("#bAcc").oninput = () => { $("#bAccHex").value = $("#bAcc").value; preview(); };
    $("#bAccHex").oninput = () => { if (/^#[0-9a-f]{6}$/i.test($("#bAccHex").value)) $("#bAcc").value = $("#bAccHex").value; preview(); };
    $("#bAccClr").onclick = () => { $("#bAccHex").value = ""; preview(); };
    $("#bLogoClr").onclick = () => { logo = ""; $("#bLogo").value = ""; preview(); };
    $("#bLogo").onchange = () => {
      const f = $("#bLogo").files[0]; if (!f) return;
      if (!TYPES.includes(f.type)) { $("#bLogo").value = ""; return toast("Logo must be a PNG, JPEG or SVG file"); }
      if (f.size > MAX) { $("#bLogo").value = ""; return toast(`That file is ${Math.round(f.size / 1024)} KB; the limit is 200 KB`); }
      const r = new FileReader(); r.onload = () => { logo = r.result; preview(); }; r.readAsDataURL(f);
    };
    $("#bSave").onclick = async () => {
      const acc = $("#bAccHex").value.trim();
      if (acc && !/^#[0-9a-f]{6}$/i.test(acc)) return toast("Accent colour must look like #6933ff");
      try { apply(await api("/api/x/brand", {method: "POST", body: {customer: $("#bCust").value.trim(), accent: acc, logo_data_url: logo}})); toast("Branding saved"); }
      catch (x) { toast(x.message); }
    };
    $("#bReset").onclick = async () => {
      if (!await confirmModal("Reset branding?", "The customer name, logo and accent colour are removed for everyone.", "Reset")) return;
      try { apply(await api("/api/x/brand", {method: "DELETE"})); toast("Back to the default look"); MMX.pages.branding(); } catch (x) { toast(x.message); }
    };
    preview();
  };
})();
