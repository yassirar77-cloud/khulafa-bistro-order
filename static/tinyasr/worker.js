// Runs TinyASR off the page's main thread. TinyASR takes one language per recognition: Malay here.
let x, models = 0;
const enc = new TextEncoder(), dec = new TextDecoder();
const mem = () => new Uint8Array(x.memory.buffer);           // the memory grows, so never keep this view
const put = b => { const p = x.tinyasr_alloc(b.length); mem().set(b, p); return p; };
const cstr = s => { const b = enc.encode(s + '\0'); return [put(b), b.length]; };
const str = p => { if (!p) return ''; const m = mem(); return dec.decode(m.slice(p, m.indexOf(0, p))); };

async function init({wasm, vad, model}) {
  x = (await WebAssembly.instantiate(wasm, {env: {now: () => performance.now() / 1000}})).instance.exports;
  const m = new Uint8Array(model), v = new Uint8Array(vad), pm = put(m), pv = put(v), err = x.tinyasr_alloc(512);
  mem()[err] = 0;
  models = x.tinyasr_load(pm, m.length, pv, v.length, err, 512);
  const why = str(err);
  x.tinyasr_dealloc(pm, m.length); x.tinyasr_dealloc(pv, v.length); x.tinyasr_dealloc(err, 512);
  if (!models) throw new Error(why || 'model tidak dapat dibuka');
}

function hear(pcm) {                                         // Float32Array, 16 kHz mono → text
  const [lang, n] = cstr('ms'), err = x.tinyasr_alloc(512);
  mem()[err] = 0;
  const f = x.tinyasr_file_new(models, lang, 0, err, 512), why = str(err);
  x.tinyasr_dealloc(lang, n); x.tinyasr_dealloc(err, 512);
  if (!f) throw new Error(why);
  const p = put(new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength));
  x.tinyasr_file_push(f, p, pcm.length); x.tinyasr_dealloc(p, pcm.byteLength);
  x.tinyasr_file_finish(f);
  const out = [];
  for (let r; (r = x.tinyasr_file_next(f));) out.push(...JSON.parse(str(r)).map(w => w.text));
  x.tinyasr_file_free(f);
  return out.join(' ').replace(/\s+/g, ' ').trim();
}

onmessage = async ({data}) => {
  try {
    if (data.type === 'init') { await init(data); postMessage({id: data.id}); }
    if (data.type === 'hear') postMessage({id: data.id, text: hear(data.pcm)});
  } catch (e) { postMessage({id: data.id, error: String(e && e.message || e)}); }
};
