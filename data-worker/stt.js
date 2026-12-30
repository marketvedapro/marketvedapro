// Voice questions: the phone records a few seconds of audio and Cloudflare Workers AI (Whisper) turns it into text.
// Works the same on iPhone home-screen apps, where the browser's own speech recognition is not available.
import { sha } from "./push.js";
const PROMPT = { te: "షేర్ మార్కెట్ ప్రశ్న. నిఫ్టీ, సెన్సెక్స్, ఐపీఓ, GMP, బంగారం ధర, వెండి, రిలయన్స్, టీసీఎస్, ఇన్ఫోసిస్, HDFC బ్యాంక్, షేర్ ధర ఎంత?",
  en: "Indian stock market question about Nifty, Sensex, IPO, GMP, gold rate, Reliance, TCS, Infosys, HDFC Bank, share price." };
const PER_DEVICE = 25, MAX_BYTES = 1_500_000;
const b64 = buf => { let s = ""; const a = new Uint8Array(buf); for (let i = 0; i < a.length; i += 0x8000) s += String.fromCharCode.apply(null, a.subarray(i, i + 0x8000)); return btoa(s); };
export async function sttApi(req, env, url) {
  if (req.method !== "POST") return [{ error: "POST only" }, 405];
  if (!env.AI) return [{ error: "Voice is being set up. Please type for now." }, 503];
  const buf = await req.arrayBuffer();
  if (buf.byteLength < 800) return [{ error: "Didn't hear anything. Hold the mic a little longer." }, 400];
  if (buf.byteLength > MAX_BYTES) return [{ error: "That was too long. Please keep it under 20 seconds." }, 413];
  const search = url.searchParams.get("m") === "search", dev = (url.searchParams.get("d") || "").slice(0, 40);
  const day = new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10), k = `stt:${day}:${await sha(dev || req.headers.get("cf-connecting-ip") || "x")}`;
  const n = +(await env.PUSH.get(k)) || 0;
  if (n >= PER_DEVICE) return [{ error: "Voice limit for today is reached. Please type your question." }, 429];
  // Telugu or English is worked out from the speech itself. Only these two are supported, so when Whisper is unsure (Telugu is
  // sometimes taken for Hindi, Kannada or Tamil) it is read as Telugu.
  const audio = b64(buf);
  const hear = async lang => { const r = await env.AI.run("@cf/openai/whisper-large-v3-turbo", { audio, task: "transcribe", vad_filter: true, ...(lang ? { language: lang } : {}), ...(PROMPT[lang] ? { initial_prompt: PROMPT[lang] } : {}) });
    const g = (r?.segments || []).map(x => x.avg_logprob).filter(x => typeof x === "number");
    return { text: String(r?.text || "").trim(), lang: r?.transcription_info?.language || "", p: +r?.transcription_info?.language_probability || 0, lp: g.length ? g.reduce((x, y) => x + y, 0) / g.length : null }; };
  let text = "", heard = "", dbg;
  try {
    // both at once, to answer quickly. English is chosen only when the speech was heard as English: for unclear Telugu,
    // Whisper can make up a fluent English sentence, so "how sure is it" alone is not a safe test.
    const T = hear("te").catch(() => null), a = await hear(""), sure = a.lang === "en" && a.p >= 0.6 && a.text, t = sure ? null : await T; // clear English does not wait for the Telugu reading
    dbg = { lang: a.lang, p: a.p, lp: a.lp, auto: a.text, te: t && t.text, teLp: t && t.lp };
    const en = a.lang === "en" && a.text && (a.p >= 0.6 || !t || !t.text || (a.lp != null && t.lp != null && a.lp > t.lp + 0.3));
    text = en || !t || !t.text ? a.text : t.text; heard = en ? "en" : "te";
  } catch (e) { try { const r = await env.AI.run("@cf/openai/whisper", { audio: [...new Uint8Array(buf)] }); text = String(r?.text || "").trim(); } catch (e2) { return [{ error: "Couldn't understand the audio. Please try again." }, 502]; } }
  await env.PUSH.put(k, String(n + 1), { expirationTtl: 172800 });
  if (!text) return [{ error: "Didn't catch that. Please speak a little louder." }, 422];
  // the search box lists companies by their English names
  let name = "";
  if (search) {
    name = text.replace(/[.?!।]+$/, "").slice(0, 60);
    if (/[\u0C00-\u0C7F]/.test(text)) { name = "";
      try { const r = await env.AI.run("@cf/meta/llama-3.1-8b-instruct-fast", { temperature: 0, max_tokens: 20, messages: [
        { role: "system", content: "The text is what someone said in Telugu to search an Indian stock app. Output only the company or stock name in its usual English spelling, nothing else (రిలయన్స్ -> Reliance, టాటా మోటార్స్ -> Tata Motors, ఇన్ఫోసిస్ షేర్ ధర -> Infosys, ఎస్బీఐ -> SBIN)." }, { role: "user", content: text.slice(0, 200) }] });
        name = String(r?.response || "").trim().split("\n")[0].replace(/^["']|["'.]+$/g, "").slice(0, 60); } catch (e) { /* the spoken words are used instead */ } }
  }
  return [{ text: text.slice(0, 400), lang: heard, ...(name ? { name } : {}), ...(dev.startsWith("diag-") ? { dbg } : {}) }, 200];
}
