// City jewellery-shop gold & silver rates, from DpCloud's "Gold Silver Live Price India" on RapidAPI (worker secret RAPIDAPI_KEY).
// A city is fetched only when someone opens it, at most twice a day (after 10:15 and 15:00 IST), two calls each time
// (gold, silver), and never more than MONTH_CAP calls a month (the Pro plan has 100,000). Without the key nothing is fetched.
// The feed's own 24K is 22K / 0.916; 24K is worked out here as 22K x 24/22, which is how the market quotes it.
const HOST = "gold-silver-live-price-india.p.rapidapi.com", MONTH_CAP = 12000;
const CITIES = ["Hyderabad","Warangal","Karimnagar","Nizamabad","Khammam","Visakhapatnam","Vijayawada","Guntur","Nellore","Tirupati","Kakinada","Rajahmundry","Kurnool","Anantapur","Srikakulam","Vizianagaram","Ongole","Eluru","Kadapa","Chennai","Coimbatore","Madurai","Tiruchirappalli","Salem","Bengaluru","Mysuru","Mangaluru","Hubballi","Belagavi","Kochi","Thiruvananthapuram","Kozhikode","Thrissur","Mumbai","Pune","Nagpur","Nashik","Aurangabad","Solapur","Ahmedabad","Surat","Vadodara","Rajkot","Delhi","Gurugram","Noida","Faridabad","Jaipur","Jodhpur","Udaipur","Kota","Lucknow","Kanpur","Varanasi","Agra","Prayagraj","Meerut","Kolkata","Siliguri","Patna","Ranchi","Jamshedpur","Bhubaneswar","Cuttack","Raipur","Bhopal","Indore","Gwalior","Jabalpur","Chandigarh","Ludhiana","Amritsar","Dehradun","Shimla","Jammu","Srinagar","Guwahati","Panaji","Puducherry"];
const ALIAS = {"Bengaluru":"Bangalore","Mysuru":"Mysore","Mangaluru":"Mangalore","Hubballi":"Hubli","Belagavi":"Belgaum","Gurugram":"Gurgaon","Prayagraj":"Allahabad","Puducherry":"Pondicherry"}; // the feed's older city names
const ist = () => new Date(Date.now() + 330 * 60000);
const n = v => { const x = parseFloat(String(v ?? "").replace(/[₹,\s]/g, "")); return isFinite(x) && x > 0 ? x : null; };
// the slot whose rate should be showing now: today 15:00, today 10:15, or yesterday 15:00
export function slotNow(t = ist()) {
  const m = t.getUTCHours() * 60 + t.getUTCMinutes(), day = d => d.toISOString().slice(0, 10);
  return m >= 900 ? day(t) + "pm" : m >= 615 ? day(t) + "am" : day(new Date(t - 864e5)) + "pm";
}
// answers look like {"Hyderabad_22k":11640,...} and {"Hyderabad_1g":160,...}, per gram
export function readFeed(g, s) {
  const pick = (o, end) => { const k = Object.keys(o || {}).find(x => x.toLowerCase().endsWith(end)); return k ? n(o[k]) : null; };
  const g22 = pick(g, "_22k"), kg = (pick(s, "_1g") || 0) * 1000;
  if (!g22 || g22 < 4000 || g22 > 60000) throw new Error("no 22K");
  return { g24: Math.round(g22 * 24 / 22), g22: Math.round(g22), s: kg > 30000 && kg < 1e6 ? Math.round(kg) : null };
}
export async function shopRateApi(env, city) {
  const name = CITIES.find(x => x.toLowerCase() === String(city || "").toLowerCase()), key = !!env.RAPIDAPI_KEY;
  if (!env.PUSH) return [{ none: true, key }];
  const mon = "shop:n:" + ist().toISOString().slice(0, 7);
  if (!name) return [{ none: true, key, used: +(await env.PUSH.get(mon) || 0), log: JSON.parse(await env.PUSH.get("shop:log") || "null") }];
  const feed = ALIAS[name] || name, k = "shop3:" + feed.toLowerCase(), slot = slotNow(), old = JSON.parse(await env.PUSH.get(k) || "null");
  const give = v => v && Date.now() - Date.parse(v.at) < 36 * 36e5 ? [{ ...v, city: name }] : [{ none: true, city: name }];
  if (!key || (old && old.slot === slot)) return give(old);
  if (await env.PUSH.get("shop:wait:" + feed)) return give(old);
  const used = +(await env.PUSH.get(mon) || 0);
  if (used >= MONTH_CAP) return give(old);
  await env.PUSH.put("shop:wait:" + feed, "1", { expirationTtl: 900 }); // one try per city in 15 minutes
  await env.PUSH.put(mon, String(used + 2), { expirationTtl: 86400 * 40 });
  try {
    const get = async m => {
      const r = await fetch(`https://${HOST}/${m}_price_india_city_value/`, { headers: { city: feed, "x-rapidapi-key": env.RAPIDAPI_KEY, "x-rapidapi-host": HOST }, signal: AbortSignal.timeout(12000) });
      if (!r.ok) throw new Error(m + " " + r.status);
      return r.json();
    };
    const [g, s] = await Promise.all([get("gold"), get("silver").catch(() => null)]); // gold still shows if silver fails
    const v = { ...readFeed(g, s), slot, gst: false, src: "Gold Silver Live Price India", at: new Date().toISOString() };
    await env.PUSH.put(k, JSON.stringify(v), { expirationTtl: 86400 * 7 });
    return give(v);
  } catch (e) {
    await env.PUSH.put("shop:log", JSON.stringify({ at: new Date().toISOString(), feed, err: String(e.message).slice(0, 80) }), { expirationTtl: 86400 * 7 });
    return give(old);
  }
}
