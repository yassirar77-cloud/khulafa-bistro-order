// TinyASR (Telegram, Apache 2.0, see LICENSE) for the private page /uji-dengar only.
// Engine files are copied from github.com/dkaraush/tinyasr at COMMIT. The 31 MB Malay + Indonesian model is
// downloaded from there once, checked, and kept by the browser. Sound never leaves the phone.
const COMMIT = 'c2e03f26442ab2e4b9e14c3919a85eede2f86d84';
const MODEL = `https://raw.githubusercontent.com/dkaraush/tinyasr/${COMMIT}/models/id-ms.tzf.gz`;
const SHA256 = '6182c427226c7ac59e92690fb86cde8414eba8ecb41af1d048bfb19d0e552756', SIZE = 31307751;
const HERE = '/static/tinyasr/', STORE = 'tinyasr-v1';

let worker = null, n = 0;
const waiting = new Map();
const ask = (msg, move) => new Promise((ok, no) => { const id = ++n; waiting.set(id, {ok, no}); worker.postMessage({...msg, id}, move); });

const gunzip = buf => new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
async function get(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url.split('/').pop()}: ${r.status}`);
  return r.arrayBuffer();
}
export const cached = async () => { try { return !!(await (await caches.open(STORE)).match(MODEL)); } catch (e) { return false; } };
async function model(onProgress) {
  const store = await caches.open(STORE).catch(() => null), had = store && await store.match(MODEL);
  if (had) return had.arrayBuffer();
  const r = await fetch(MODEL);
  if (!r.ok) throw new Error('model: ' + r.status);
  const parts = [], reader = r.body.getReader();
  for (let got = 0, s; !(s = await reader.read()).done;) { parts.push(s.value); got += s.value.length; onProgress(Math.min(1, got / SIZE)); }
  const buf = await new Blob(parts).arrayBuffer();
  const sum = [...new Uint8Array(await crypto.subtle.digest('SHA-256', buf))].map(b => b.toString(16).padStart(2, '0')).join('');
  if (sum !== SHA256) throw new Error('fail model tidak lengkap, cuba lagi');
  if (store) await store.put(MODEL, new Response(buf.slice(0))).catch(() => {});      // a full phone just downloads again
  return buf;
}

export async function load(onProgress) {
  let wasm = await get(HERE + 'tinyasr-relaxed.wasm');       // faster, where the phone can run it
  if (!WebAssembly.validate(wasm)) wasm = await get(HERE + 'tinyasr.wasm');
  const vad = await gunzip(await get(HERE + 'silero_vad.onnx.gz')), asr = await gunzip(await model(onProgress));
  if (worker) worker.terminate();
  worker = new Worker(HERE + 'worker.js');
  worker.onmessage = ({data}) => { const w = waiting.get(data.id); waiting.delete(data.id); data.error ? w.no(new Error(data.error)) : w.ok(data.text); };
  worker.onerror = e => { waiting.forEach(w => w.no(new Error(e.message || 'TinyASR berhenti'))); waiting.clear(); };
  await ask({type: 'init', wasm, vad, model: asr}, [wasm, vad, asr]);
}
export const transcribe = pcm => ask({type: 'hear', pcm}, [pcm.buffer]);
