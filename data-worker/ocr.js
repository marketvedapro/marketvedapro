// PAN photo reading: the phone sends one photo (a PAN card, or a screenshot of a PAN list) only after the user agrees.
// Workers AI reads it and we answer with "Name | PAN" lines. The photo and the text are never stored or logged.
import { sha } from "./push.js";
const PER_DEVICE = 40, MAX_BYTES = 1_500_000;
const b64 = buf => { let s = ""; const a = new Uint8Array(buf); for (let i = 0; i < a.length; i += 0x8000) s += String.fromCharCode.apply(null, a.subarray(i, i + 0x8000)); return btoa(s); };
const MODELS = ["@cf/meta/llama-4-scout-17b-16e-instruct", "@cf/mistralai/mistral-small-3.1-24b-instruct"];
const PROMPT = "This image is an Indian PAN card or a screenshot listing several people with their PAN numbers. " +
  "Find EVERY PAN number (exactly 5 capital letters, 4 digits, 1 capital letter, like ABCDE1234F) and the name of the person it belongs to. " +
  "On a PAN card the holder's name is under the label 'Name' (not the father's name). Copy letters and digits exactly; do not guess or invent. " +
  "Reply with one line per PAN in the form: NAME | PAN. Reply with nothing else. If the image is not a PAN card or a list of PANs, or no PAN can be read clearly, reply only NONE.";
export async function ocrApi(req, env, url) {
  if (req.method !== "POST") return [{ error: "POST only" }, 405];
  if (!env.AI) return [{ error: "Photo reading is not available right now. Please type the PAN." }, 503];
  const buf = await req.arrayBuffer();
  if (buf.byteLength < 2000) return [{ error: "That photo is empty. Try another one." }, 400];
  if (buf.byteLength > MAX_BYTES) return [{ error: "That photo is too big. Try a smaller one." }, 413];
  const dev = (url.searchParams.get("d") || "").slice(0, 40);
  const day = new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10), k = `ocr:${day}:${await sha(dev || req.headers.get("cf-connecting-ip") || "x")}`;
  const n = +(await env.PUSH.get(k)) || 0;
  if (n >= PER_DEVICE) return [{ error: "Photo limit for today is reached. Please type or paste the PANs." }, 429];
  const type = /png/i.test(req.headers.get("Content-Type") || "") ? "image/png" : "image/jpeg";
  const img = `data:${type};base64,${b64(buf)}`;
  let text = "", lastErr = "";
  for (const m of MODELS) {
    try {
      const r = await env.AI.run(m, { max_tokens: 700, temperature: 0, messages: [{ role: "user", content: [{ type: "text", text: PROMPT }, { type: "image_url", image_url: { url: img } }] }] });
      text = String((r && (r.response ?? r.result?.response)) || "");
      if (typeof r?.response === "object") text = JSON.stringify(r.response);
      if (/[A-Z]{5}[0-9]{4}[A-Z]/i.test(text) || /NONE/.test(text)) break;
    } catch (e) { lastErr = String(e && e.message || e).slice(0, 120); }
  }
  await env.PUSH.put(k, String(n + 1), { expirationTtl: 2 * 86400 });
  // keep only lines that hold a PAN, so nothing else from the photo (father's name, date of birth) goes back
  const lines = text.split(/\r?\n/).map(x => x.replace(/[*`#>]/g, "").trim()).filter(x => /\b[A-Z]{5}[0-9]{4}[A-Z]\b/i.test(x)).slice(0, 40);
  if (!lines.length && lastErr && !text) return [{ error: "Couldn't read the photo just now. Try again, or paste the text." }, 502];
  return [{ lines, none: !lines.length }, 200];
}
