/* Pro Apps PWA helper: automatic updates + install prompts (Android button, step-by-step iPhone guide).
   Add once, near the end of <body>:  <script src="pwa.js" data-name="App Name" data-accent="#d4af6a"></script>
   Optional: window.PWA_BUSY = () => true while the app must not reload (a sale in progress, a search running).
   window.PWA.install() opens the install prompt or the iPhone guide from any button of your own. */
(() => {
  const me = document.currentScript, NAME = (me && me.dataset.name) || document.title, ACCENT = (me && me.dataset.accent) || "#d4af6a";
  const LS = {get(k, d){ try { const v = localStorage.getItem("pwa_" + k); return v === null ? d : JSON.parse(v); } catch(e){ return d; } }, set(k, v){ try { localStorage.setItem("pwa_" + k, JSON.stringify(v)); } catch(e){} }};
  const UA = navigator.userAgent;
  const IS_IOS = /iphone|ipad|ipod/i.test(UA) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const IOS_INAPP = IS_IOS && /FBAN|FBAV|Instagram|Line\/|LinkedInApp|Snapchat|GSA\/|Twitter/i.test(UA);
  const IOS_OTHER = IS_IOS && !IOS_INAPP && /CriOS|FxiOS|EdgiOS|OPiOS/i.test(UA);
  const STANDALONE = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  const REDUCE = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let EVT = null;

  /* ---------- look ---------- */
  const css = document.createElement("style");
  css.textContent = `
.pwa-x{--pa:${ACCENT};font-family:inherit;color:#f2efe6}
.pwa-bar{position:fixed;left:12px;right:12px;bottom:calc(10px + var(--pwa-off,env(safe-area-inset-bottom)));z-index:2147483000;max-width:480px;margin:0 auto;display:flex;align-items:center;gap:12px;padding:12px 12px 12px 14px;border-radius:18px;background:rgba(22,23,27,.97);border:1px solid color-mix(in srgb,var(--pa) 40%,transparent);box-shadow:0 14px 40px rgba(0,0,0,.45);transform:translateY(140%);opacity:0;transition:transform .45s cubic-bezier(.2,.8,.2,1),opacity .3s}
.pwa-bar.on{transform:none;opacity:1}
.pwa-ic{width:40px;height:40px;border-radius:11px;flex:none;object-fit:cover;background:#222}
.pwa-tx{flex:1;min-width:0;font-size:13.5px;line-height:1.35}.pwa-tx b{display:block;font-size:14.5px}.pwa-tx span{opacity:.75}
.pwa-btn{flex:none;border:0;border-radius:12px;padding:9px 14px;font:700 14px/1 inherit;font-family:inherit;background:var(--pa);color:#15120a;cursor:pointer}
.pwa-btn.ghost{background:transparent;color:inherit;border:1px solid rgba(255,255,255,.2)}
.pwa-cl{flex:none;width:30px;height:30px;border:0;border-radius:50%;background:transparent;color:inherit;opacity:.6;font-size:20px;line-height:1;cursor:pointer}
.pwa-scrim{position:fixed;inset:0;z-index:2147483001;background:rgba(0,0,0,.55);opacity:0;transition:opacity .3s}
.pwa-scrim.on{opacity:1}
.pwa-sheet{position:fixed;left:0;right:0;bottom:0;z-index:2147483002;max-width:520px;margin:0 auto;max-height:90vh;overflow:auto;padding:12px 18px calc(18px + env(safe-area-inset-bottom));border-radius:22px 22px 0 0;background:#17181c;border:1px solid rgba(255,255,255,.08);transform:translateY(100%);transition:transform .4s cubic-bezier(.2,.8,.2,1)}
.pwa-sheet.on{transform:none}
.pwa-grab{width:44px;height:5px;border-radius:3px;background:rgba(255,255,255,.2);margin:0 auto 12px}
.pwa-sheet h2{margin:0 0 6px;font-size:21px}.pwa-sheet p{margin:0 0 14px;font-size:14px;opacity:.75;line-height:1.5}
.pwa-steps{margin:0;padding:0;list-style:none;counter-reset:s}
.pwa-steps li{counter-increment:s;position:relative;padding:12px 12px 12px 48px;margin:0 0 8px;border-radius:14px;background:rgba(255,255,255,.06);line-height:1.5;font-size:15px}
.pwa-steps li::before{content:counter(s);position:absolute;left:12px;top:11px;width:26px;height:26px;border-radius:50%;display:grid;place-items:center;font-weight:700;font-size:13px;color:#15120a;background:var(--pa)}
.pwa-share{width:18px;height:18px;vertical-align:-3px;color:#0a84ff;display:inline-block}
.pwa-arrow{display:flex;align-items:center;justify-content:center;gap:8px;margin:10px 0 4px;font-size:13px;opacity:.85;animation:pwabob 1.4s ease-in-out infinite}
.pwa-arrow .pwa-share{width:24px;height:24px}.pwa-arrow.top{animation-name:pwabobup}
@keyframes pwabob{50%{transform:translateY(6px)}}@keyframes pwabobup{50%{transform:translateY(-6px)}}
.pwa-full{display:block;width:100%;margin-top:12px;padding:13px}
.pwa-toast{position:fixed;left:50%;top:calc(12px + env(safe-area-inset-top));z-index:2147483003;transform:translate(-50%,-160%);display:flex;align-items:center;gap:10px;max-width:min(92vw,440px);padding:10px 10px 10px 14px;border-radius:14px;background:rgba(22,23,27,.97);border:1px solid rgba(255,255,255,.12);box-shadow:0 10px 30px rgba(0,0,0,.4);font-size:14px;transition:transform .4s cubic-bezier(.2,.8,.2,1)}
.pwa-toast.on{transform:translate(-50%,0)}.pwa-toast span{flex:1}.pwa-toast small{display:block;opacity:.7;font-size:12.5px}
@media (prefers-reduced-motion:reduce){.pwa-bar,.pwa-sheet,.pwa-toast{transition:none}.pwa-arrow{animation:none}}`;
  document.head.appendChild(css);

  const icon = () => { const l = document.querySelector('link[rel="apple-touch-icon"]'); return l ? l.href : "icons/icon-192.png"; };
  const SHARE = `<svg class="pwa-share" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-label="Share"><path d="M12 3v12"/><path d="m8 7 4-4 4 4"/><path d="M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1"/></svg>`;
  const MENU = `<svg class="pwa-share" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-label="Menu"><path d="M5 7h14M5 12h14M5 17h9"/></svg>`;
  const ADD = `<svg class="pwa-share" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-label="Add"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M12 8v8M8 12h8"/></svg>`;
  const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

  /* keep floating things above a fixed bottom tab bar, if the app has one */
  function bottomOffset(){
    let off = 0;
    for (const fx of [.2, .5, .8]) for (const el of document.elementsFromPoint(innerWidth * fx, innerHeight - 3)){
      for (let n = el; n && n !== document.body; n = n.parentElement){
        if (n.closest(".pwa-x")) break; const s = getComputedStyle(n);
        if (s.position === "fixed" || s.position === "sticky"){ const r = n.getBoundingClientRect(); if (r.height < innerHeight / 3 && r.bottom >= innerHeight - 4) off = Math.max(off, r.height); break; }
      }
    }
    return off;
  }

  /* ---------- toast ---------- */
  let toastEl = null, toastT = null;
  function toast(title, sub, action){
    // the app's own banner, when it has one, so only one style of message ever shows
    if (typeof window.MVP_TOAST === "function"){ try { window.MVP_TOAST({t:title, b:sub || "", k:"up"}, action ? 30000 : 3500, action); return; } catch(e){} }
    if (!toastEl){ toastEl = document.createElement("div"); toastEl.className = "pwa-x pwa-toast"; toastEl.setAttribute("role", "status"); document.body.appendChild(toastEl); }
    toastEl.innerHTML = `<span><b>${esc(title)}</b>${sub ? `<small>${esc(sub)}</small>` : ""}</span>${action ? `<button class="pwa-btn" type="button">${esc(action.label)}</button>` : ""}<button class="pwa-cl" type="button" aria-label="Dismiss">×</button>`;
    const hide = () => toastEl.classList.remove("on");
    toastEl.querySelector(".pwa-cl").onclick = hide;
    if (action) toastEl.querySelector(".pwa-btn").onclick = () => { hide(); action.fn(); };
    requestAnimationFrame(() => toastEl.classList.add("on"));
    clearTimeout(toastT); toastT = setTimeout(hide, action ? 30000 : 3500);
  }

  /* ---------- install ---------- */
  let bar = null;
  const AUTHY = () => /^#(signup|login|register|reset|forgot)/i.test(location.hash);
  function hideBar(remember){ if (bar){ bar.classList.remove("on"); const b = bar; bar = null; setTimeout(() => b.remove(), 500); } document.body && document.body.style.removeProperty("padding-bottom"); if (remember) LS.set("hideUntil", Date.now() + 14 * 864e5); }
  function showBar(){
    if (bar || STANDALONE() || (LS.get("hideUntil", 0) > Date.now())) return;
    if (!EVT && !IS_IOS) return;
    if (AUTHY()) return; // never cover a sign-up or log-in form
    if (document.querySelector(".sov.on, #adv.on")){ setTimeout(showBar, 4000); return; } // wait until the open pop-up is closed
    bar = document.createElement("div"); bar.className = "pwa-x pwa-bar"; bar.setAttribute("role", "dialog"); bar.setAttribute("aria-label", "Install " + NAME);
    { const o = bottomOffset(); bar.style.setProperty("--pwa-off", o ? o + "px" : "env(safe-area-inset-bottom)"); }
    const sub = EVT ? "Opens full screen, like an app" : IOS_INAPP ? "Open this page in Safari first" : "Safari menu → Share → Add to Home Screen";
    bar.innerHTML = `<img class="pwa-ic" src="${esc(icon())}" alt=""><div class="pwa-tx"><b>Install ${esc(NAME)}</b><span>${sub}</span></div><button class="pwa-btn" type="button">${EVT ? "Install" : "How?"}</button><button class="pwa-cl" type="button" aria-label="Not now">×</button>`;
    bar.querySelector(".pwa-btn").onclick = () => install();
    bar.querySelector(".pwa-cl").onclick = () => hideBar(true);
    document.body.appendChild(bar); requestAnimationFrame(() => requestAnimationFrame(() => { if (!bar) return; bar.classList.add("on"); document.body.style.paddingBottom = (bar.offsetHeight + 28) + "px"; }));
  }
  function iosSteps(){
    if (IOS_INAPP) return [`This page is open inside another app. Tap <b>⋯</b> or the compass icon and choose <b>Open in Safari</b>.`, `In Safari, follow these steps again.`];
    return [
      IOS_OTHER ? `Tap the Share button ${SHARE} in the address bar.` : `Tap the <b>menu button</b> ${MENU} next to the address bar at the bottom of Safari, then tap <b>Share</b> ${SHARE}. (On older iPhones the Share button ${SHARE} is right in the bottom bar.)`,
      `In the list, tap <b>Add to Home Screen</b> ${ADD}. If you don't see it, scroll down or tap <b>More</b>.`,
      `Keep <b>Open as Web App</b> on. The name shows <b>${esc(NAME)}</b>; tap <b>Add</b> at the top right.`,
      `Open <b>${esc(NAME)}</b> from your Home Screen. It opens full screen and updates by itself.`];
  }
  function guide(){
    const scrim = document.createElement("div"), sh = document.createElement("div");
    scrim.className = "pwa-x pwa-scrim"; sh.className = "pwa-x pwa-sheet"; sh.setAttribute("role", "dialog"); sh.setAttribute("aria-modal", "true"); sh.setAttribute("aria-label", "Add to Home Screen");
    sh.innerHTML = `<button class="pwa-x-top" type="button" aria-label="Close" style="position:absolute;right:14px;top:14px;width:34px;height:34px;border-radius:50%;border:1px solid rgba(255,255,255,.14);background:rgba(255,255,255,.06);color:inherit;display:grid;place-items:center;padding:0;cursor:pointer"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M6 6l12 12M18 6 6 18"/></svg></button><div class="pwa-grab"></div><h2 style="padding-right:40px">Add ${esc(NAME)} to your iPhone</h2><p>iPhones don't show an Install button. It takes four taps in ${IOS_OTHER ? "your browser" : "Safari"}, once.</p>
      <ol class="pwa-steps">${iosSteps().map(s => `<li>${s}</li>`).join("")}</ol>
      ${IOS_INAPP ? "" : `<div class="pwa-arrow ${IOS_OTHER ? "top" : ""}" aria-hidden="true">${IOS_OTHER ? SHARE : MENU}<span>${IOS_OTHER ? "Share is up here" : "The menu is next to the address bar, down here"}</span></div>`}
      <button class="pwa-btn ghost pwa-full" type="button">Got it</button>`;
    const close = () => { scrim.classList.remove("on"); sh.classList.remove("on"); setTimeout(() => { scrim.remove(); sh.remove(); }, 450); };
    scrim.onclick = close; sh.querySelector(".pwa-full").onclick = close; sh.querySelector(".pwa-x-top").onclick = close;
    document.body.append(scrim, sh); requestAnimationFrame(() => requestAnimationFrame(() => { scrim.classList.add("on"); sh.classList.add("on"); }));
  }
  async function install(){
    if (EVT){ const e = EVT; EVT = null; hideBar(false); e.prompt(); const r = await e.userChoice.catch(() => null); if (!r || r.outcome !== "accepted") LS.set("hideUntil", Date.now() + 3 * 864e5); return; }
    if (IS_IOS) return guide();
    toast("Install from the browser menu", "Tap ⋮, then Install app or Add to Home screen");
  }
  addEventListener("hashchange", () => { if (AUTHY()) hideBar(false); else if (EVT && !bar) setTimeout(showBar, 800); });
  addEventListener("beforeinstallprompt", e => { e.preventDefault(); EVT = e; hideBar(false); setTimeout(showBar, 2500); });
  addEventListener("appinstalled", () => { EVT = null; hideBar(false); LS.set("hideUntil", Date.now() + 3650 * 864e5); toast(NAME + " is installed", "Open it from your home screen"); });
  if (IS_IOS) setTimeout(showBar, 4000);

  /* ---------- automatic updates ----------
     The app checks the live page when opened, when you come back to it and every 15 minutes. If the code changed,
     the new service worker is fetched and the page reloads, unless you're busy, in which case it waits and offers Update. */
  let BASE = null, READY = false, UPDATING = false, RESUMING = false, HID = 0;
  const hashOf = async t => { const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(t)); return [...new Uint8Array(b)].slice(0, 12).map(x => x.toString(16).padStart(2, "0")).join(""); };
  async function live(){ const r = await fetch(location.pathname + "?u=" + Date.now(), {cache:"no-store", credentials:"same-origin"}); if (!r.ok) throw new Error(r.status); return hashOf(await r.text()); }
  function busy(){
    try { if (typeof window.PWA_BUSY === "function" && window.PWA_BUSY()) return true; } catch(e){}
    const el = document.activeElement;
    if (el && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && el.value) return true;
    if (el && el.isContentEditable) return true;
    const shown = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.opacity !== "0" && r.bottom > 0 && r.top < innerHeight; };
    return [...document.querySelectorAll("dialog[open], .pwa-sheet.on, [aria-modal=true]:not(.pwa-sheet)")].some(shown);   // an open pop-up
  }
  async function apply(){
    if (UPDATING) return; UPDATING = true;
    try { const reg = await navigator.serviceWorker?.getRegistration();
      if (reg){ await reg.update().catch(() => {}); const w = reg.installing || reg.waiting;
        if (w) await new Promise(res => { const t = setTimeout(res, 4000); navigator.serviceWorker.addEventListener("controllerchange", () => { clearTimeout(t); res(); }, {once:true}); try { w.postMessage("skip"); } catch(e){} }); } } catch(e){}
    try { sessionStorage.setItem("pwa_updated", "1"); } catch(e){}
    location.reload();
  }
  async function check(){
    if (!navigator.onLine || UPDATING || location.protocol !== "https:" || !window.crypto?.subtle) return;
    let h; try { h = await live(); } catch(e){ return; }
    if (BASE === null){ BASE = h; return; }
    if (h === BASE) return;
    READY = true;
    if (RESUMING && !busy()) return apply();          // just reopened: quietly load the new version
    toast(`New version of ${NAME} is ready`, "Tap Refresh to get it now", {label:"Refresh", fn:apply});
  }
  setInterval(() => { if (document.visibilityState === "visible") check(); }, 15 * 60 * 1000);
  document.addEventListener("visibilitychange", async () => {
    if (document.visibilityState === "hidden"){ HID = Date.now(); return; }
    if (READY && !busy()) return apply();
    RESUMING = Date.now() - HID > 20000; await check(); RESUMING = false; });
  addEventListener("online", check);

  try { if (sessionStorage.getItem("pwa_updated")){ sessionStorage.removeItem("pwa_updated"); setTimeout(() => toast(NAME + " updated", "You're on the newest version"), 1000); } } catch(e){}

  if ("serviceWorker" in navigator && location.protocol === "https:") navigator.serviceWorker.register("sw.js", {updateViaCache:"none"}).catch(() => {});
  check();

  window.PWA = {install, isIOS:IS_IOS, installed:STANDALONE, canInstall:() => !!EVT || IS_IOS, checkUpdate:check};
})();
