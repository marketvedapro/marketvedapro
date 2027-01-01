// Festival and special-day wishes the owner sets up in the admin page.
//   GET  /greet              -> today's banner for the app, or {}
//   GET  /admin/greets       -> all wishes with their sending status
//   POST /admin/greet        -> add or change one {id?, t, b, e, th, from, to, ban, push, at}
//   POST /admin/greetdel     -> {id}
// KV "greets" holds the list. The 2-minute timer (push.js) sends the notification once, on the first day, from the chosen time.
import { broadcast } from "./push.js";

const IST = () => new Date(Date.now() + 330 * 60000);
const ymd = d => d.toISOString().slice(0, 10);
const clean = (s, n) => [...String(s == null ? "" : s).replace(/[\u0000-\u001f\u007f]/g, " ").trim()].slice(0, n).join("");
const DAY = /^20\d\d-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;
export const LOOKS = ["fireworks", "lamps", "kites", "colours", "flag", "flowers", "plain"];
// used until the owner saves something for the first time
const FIRST = [{ id: "ny2027", t: "Happy New Year 2027!", b: "Wishing you and your family a happy, healthy and prosperous year. నూతన సంవత్సర శుభాకాంక్షలు!", e: "🎉", th: "fireworks", from: "2027-01-01", to: "2027-01-01", ban: 1, push: 1, at: "00:00" }];
const all = async env => (await env.PUSH.get("greets", "json")) || FIRST;
const evId = g => `greet-${g.id}-${g.from}`;

export async function greetPublic(env) {
  if (!env.PUSH) return [{}];
  const d = ymd(IST()), g = (await all(env)).filter(x => x.ban && x.from <= d && d <= x.to).sort((a, b) => b.from.localeCompare(a.from))[0];
  return [g ? { id: evId(g), t: g.t, b: g.b, e: g.e, th: g.th, to: g.to } : {}];
}

export async function greetAdmin(req, env, path) {
  const L = await all(env), d = ymd(IST());
  if (path === "/admin/greets") {
    const out = await Promise.all(L.map(async g => { const s = g.push ? await env.PUSH.get("ev:" + evId(g), "json") : null; return { ...g, sent: s && s.done ? s.sent : null, sentAt: s && s.done ? s.at : null }; }));
    return [{ list: out.sort((a, b) => a.from.localeCompare(b.from)), today: d }];
  }
  if (req.method !== "POST") return [{ error: "not found" }, 404];
  const b = await req.json().catch(() => ({}));
  if (path === "/admin/greetdel") { await env.PUSH.put("greets", JSON.stringify(L.filter(g => g.id !== b.id))); return [{ ok: true }]; }
  const g = { id: /^[a-z0-9]{2,20}$/.test(b.id || "") ? b.id : "g" + Date.now().toString(36), t: clean(b.t, 60), b: clean(b.b, 180), e: clean(b.e, 4), th: LOOKS.includes(b.th) ? b.th : "plain",
    from: b.from, to: b.to || b.from, ban: b.ban ? 1 : 0, push: b.push ? 1 : 0, at: /^([01]\d|2[0-3]):[0-5]\d$/.test(b.at || "") ? b.at : "09:00" };
  if (g.t.length < 3) return [{ error: "Please write a title." }, 400];
  if (!DAY.test(g.from || "") || !DAY.test(g.to)) return [{ error: "Please choose the date." }, 400];
  if (g.to < g.from) return [{ error: "The last day is before the first day." }, 400];
  if (Date.parse(g.to) - Date.parse(g.from) > 15 * 864e5) return [{ error: "A banner can stay for 15 days at most." }, 400];
  if (g.to < d) return [{ error: "That date is already over." }, 400];
  if (!g.ban && !g.push) return [{ error: "Choose the banner, the notification or both." }, 400];
  if (g.push && g.at < "05:30" && g.at !== "00:00") return [{ error: "Notifications can go out from 5:30 AM." }, 400];
  const N = [...L.filter(x => x.id !== g.id), g].filter(x => x.to >= ymd(new Date(IST() - 400 * 864e5))).slice(-60);
  await env.PUSH.put("greets", JSON.stringify(N));
  return [{ ok: true, id: g.id }];
}

// called by the timer: each wish goes out once, to every phone with alerts on
export async function greetCron(env, budget) {
  const n = IST(), d = ymd(n), hm = n.toISOString().slice(11, 16);
  for (const g of await all(env)) {
    if (!g.push || g.from !== d || hm < g.at || hm >= "22:30" || budget <= 0) continue;
    budget = await broadcast(env, { id: evId(g), type: "all", k: "greet", t: `${g.e ? g.e + " " : ""}${g.t}`, b: g.b, u: "https://marketvedapro.com/#today" }, budget);
  }
  return budget;
}
