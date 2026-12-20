// Voice questions: the phone records a few seconds of audio and Cloudflare Workers AI (Whisper) turns it into text.
// Works the same on iPhone home-screen apps, where the browser's own speech recognition is not available.
import { sha } from "./push.js";
const PER_DEVICE = 25, MAX_BYTES = 1_500_000;
const b64 = buf => { let s = ""; const a = new Uint8Array(buf); for (let i = 0; i < a.length; i += 0x8000) s += String.fromCharCode.apply(null, a.subarray(i, i + 0x8000)); return btoa(s); };
export async function sttApi(req, env, url) {
  if (req.method !== "POST") return [{ error: "POST only" }, 405];
  if (!env.AI) return [{ error: "Voice is being set up. Please type for now." }, 503];
  const buf = await req.arrayBuffer();
  if (buf.byteLength < 800) return [{ error: "Didn't hear anything. Hold the mic a little longer." }, 400];
  if (buf.byteLength > MAX_BYTES) return [{ error: "That was too long. Please keep it under 20 seconds." }, 413];
  const lang = url.searchParams.get("l") === "en" ? "en" : "te", dev = (url.searchParams.get("d") || "").slice(0, 40);
  const day = new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10), k = `stt:${day}:${await sha(dev || req.headers.get("cf-connecting-ip") || "x")}`;
  const n = +(await env.PUSH.get(k)) || 0;
  if (n >= PER_DEVICE) return [{ error: "Voice limit for today is reached. Please type your question." }, 429];
  let text = "";
  try { const r = await env.AI.run("@cf/openai/whisper-large-v3-turbo", { audio: b64(buf), language: lang, task: "transcribe", vad_filter: true,
      initial_prompt: lang === "te" ? "షేర్ మార్కెట్ ప్రశ్న. నిఫ్టీ, సెన్సెక్స్, ఐపీఓ, GMP, బంగారం ధర, వెండి, రిలయన్స్, టీసీఎస్, ఇన్ఫోసిస్, HDFC బ్యాంక్, షేర్ ధర ఎంత?" : "Indian stock market question about Nifty, Sensex, IPO, GMP, gold rate, Reliance, TCS, Infosys, HDFC Bank, share price." }); text = String(r?.text || "").trim(); }
  catch (e) { try { const r = await env.AI.run("@cf/openai/whisper", { audio: [...new Uint8Array(buf)] }); text = String(r?.text || "").trim(); } catch (e2) { return [{ error: "Couldn't understand the audio. Please try again." }, 502]; } }
  await env.PUSH.put(k, String(n + 1), { expirationTtl: 172800 });
  if (!text) return [{ error: "Didn't catch that. Please speak a little louder." }, 422];
  return [{ text: text.slice(0, 400) }, 200];
}
