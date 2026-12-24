// City jewellery-shop gold & silver rates, from the "Gold Silver Rates India" feed on RapidAPI (worker secret RAPIDAPI_KEY).
// A city is fetched only when someone opens it, at most twice a day (after 10:15 and 15:00 IST), and never more than
// MONTH_CAP times a month, so the plan's limit is never passed. Without the key nothing is fetched.
// The feed's own 24K is 22K x 1.05, which is not the market's 24K, so 24K is worked out from 22K (x 24/22).
const HOST = "gold-silver-rates-india.p.rapidapi.com", MONTH_CAP = 2900;
// app city -> [feed city, name shown]. Cities the feed does not have use the nearest one that it does.
const MAP = {"Hyderabad":["hyderabad","Hyderabad"],"Warangal":["hyderabad","Hyderabad"],"Karimnagar":["hyderabad","Hyderabad"],"Nizamabad":["hyderabad","Hyderabad"],"Khammam":["hyderabad","Hyderabad"],"Visakhapatnam":["visakhapatnam","Visakhapatnam"],"Vijayawada":["vijayawada","Vijayawada"],"Guntur":["vijayawada","Vijayawada"],"Nellore":["vijayawada","Vijayawada"],"Tirupati":["anantapur","Anantapur"],"Kakinada":["visakhapatnam","Visakhapatnam"],"Rajahmundry":["vijayawada","Vijayawada"],"Kurnool":["anantapur","Anantapur"],"Anantapur":["anantapur","Anantapur"],"Srikakulam":["visakhapatnam","Visakhapatnam"],"Vizianagaram":["visakhapatnam","Visakhapatnam"],"Ongole":["vijayawada","Vijayawada"],"Eluru":["vijayawada","Vijayawada"],"Kadapa":["anantapur","Anantapur"],"Chennai":["chennai","Chennai"],"Coimbatore":["coimbatore","Coimbatore"],"Madurai":["madurai","Madurai"],"Tiruchirappalli":["trichy","Tiruchirappalli"],"Salem":["salem","Salem"],"Bengaluru":["bangalore","Bengaluru"],"Mysuru":["mysore","Mysuru"],"Mangaluru":["mangalore","Mangaluru"],"Hubballi":["mangalore","Mangaluru"],"Belagavi":["mangalore","Mangaluru"],"Kochi":["kochi","Kochi"],"Thiruvananthapuram":["trivandrum","Thiruvananthapuram"],"Kozhikode":["kozhikode","Kozhikode"],"Thrissur":["kochi","Kochi"],"Mumbai":["mumbai","Mumbai"],"Pune":["pune","Pune"],"Nagpur":["nagpur","Nagpur"],"Nashik":["mumbai","Mumbai"],"Aurangabad":["pune","Pune"],"Solapur":["pune","Pune"],"Ahmedabad":["ahmedabad","Ahmedabad"],"Surat":["surat","Surat"],"Vadodara":["ahmedabad","Ahmedabad"],"Rajkot":["ahmedabad","Ahmedabad"],"Delhi":["delhi","Delhi"],"Gurugram":["gurgaon","Gurugram"],"Noida":["delhi","Delhi"],"Faridabad":["faridabad","Faridabad"],"Jaipur":["jaipur","Jaipur"],"Jodhpur":["jaipur","Jaipur"],"Udaipur":["jaipur","Jaipur"],"Kota":["jaipur","Jaipur"],"Lucknow":["lucknow","Lucknow"],"Kanpur":["kanpur","Kanpur"],"Varanasi":["lucknow","Lucknow"],"Agra":["delhi","Delhi"],"Prayagraj":["lucknow","Lucknow"],"Meerut":["meerut","Meerut"],"Kolkata":["kolkata","Kolkata"],"Siliguri":["kolkata","Kolkata"],"Patna":["patna","Patna"],"Ranchi":["ranchi","Ranchi"],"Jamshedpur":["ranchi","Ranchi"],"Bhubaneswar":["bhubaneswar","Bhubaneswar"],"Cuttack":["bhubaneswar","Bhubaneswar"],"Raipur":["raipur","Raipur"],"Bhopal":["bhopal","Bhopal"],"Indore":["indore","Indore"],"Gwalior":["bhopal","Bhopal"],"Jabalpur":["bhopal","Bhopal"],"Chandigarh":["chandigarh","Chandigarh"],"Ludhiana":["ludhiana","Ludhiana"],"Amritsar":["ludhiana","Ludhiana"],"Dehradun":["dehradun","Dehradun"],"Shimla":["shimla","Shimla"],"Jammu":["srinagar","Srinagar"],"Srinagar":["srinagar","Srinagar"],"Guwahati":["guwahati","Guwahati"],"Panaji":["panaji","Panaji"],"Puducherry":["pondicherry","Puducherry"]};
const ist = () => new Date(Date.now() + 330 * 60000);
const n = v => { const x = parseFloat(String(v ?? "").replace(/[₹,\s]/g, "")); return isFinite(x) && x > 0 ? x : null; };
// the slot whose rate should be showing now: today 15:00, today 10:15, or yesterday 15:00
export function slotNow(t = ist()) {
  const m = t.getUTCHours() * 60 + t.getUTCMinutes(), day = d => d.toISOString().slice(0, 10);
  return m >= 900 ? day(t) + "pm" : m >= 615 ? day(t) + "am" : day(new Date(t - 864e5)) + "pm";
}
export function readFeed(j) {
  const g = j && j.data && j.data.gold, k = g && g["22k"], s = j && j.data && j.data.silver;
  const g22 = n(k && (k["1gram"] ?? (k["10grams"] && n(k["10grams"]) / 10))), kg = n(s && s["1kg"]) || (n(s && s["1gram"]) || 0) * 1000;
  if (!g22 || g22 < 4000 || g22 > 60000) throw new Error("no 22K");
  return { g24: Math.round(g22 * 24 / 22), g22, s: kg > 30000 && kg < 1e6 ? Math.round(kg) : null };
}
export async function shopRateApi(env, city) {
  const name = Object.keys(MAP).find(x => x.toLowerCase() === String(city || "").toLowerCase()), key = !!env.RAPIDAPI_KEY;
  if (!env.PUSH) return [{ none: true, key }];
  const mon = "shop:n:" + ist().toISOString().slice(0, 7);
  if (!name) return [{ none: true, key, used: +(await env.PUSH.get(mon) || 0), log: JSON.parse(await env.PUSH.get("shop:log") || "null") }];
  const [feed, shown] = MAP[name], k = "shop2:" + feed, slot = slotNow(), old = JSON.parse(await env.PUSH.get(k) || "null");
  const give = v => v && Date.now() - Date.parse(v.at) < 36 * 36e5 ? [{ ...v, city: shown }] : [{ none: true, city: name }];
  if (!key || (old && old.slot === slot)) return give(old);
  if (await env.PUSH.get("shop:wait:" + feed)) return give(old);
  const used = +(await env.PUSH.get(mon) || 0);
  if (used >= MONTH_CAP) return give(old);
  await env.PUSH.put("shop:wait:" + feed, "1", { expirationTtl: 900 }); // one try per city in 15 minutes
  await env.PUSH.put(mon, String(used + 1), { expirationTtl: 86400 * 40 });
  try {
    const r = await fetch(`https://${HOST}/api/Fetch-Gold-Silver/?city=${encodeURIComponent(feed)}`, { headers: { "x-rapidapi-key": env.RAPIDAPI_KEY, "x-rapidapi-host": HOST }, signal: AbortSignal.timeout(9000) });
    if (!r.ok) throw new Error("feed " + r.status);
    const v = { ...readFeed(await r.json()), slot, gst: false, src: "Gold Silver Rates India", at: new Date().toISOString() };
    await env.PUSH.put(k, JSON.stringify(v), { expirationTtl: 86400 * 7 });
    return give(v);
  } catch (e) {
    await env.PUSH.put("shop:log", JSON.stringify({ at: new Date().toISOString(), feed, err: String(e.message).slice(0, 80) }), { expirationTtl: 86400 * 7 });
    return give(old);
  }
}
