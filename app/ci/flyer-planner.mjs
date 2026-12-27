// Plans a flight through the page in the drone app's web view, over its devtools (adb forward tcp:9222 …), as someone
// would: a photo, a line, how far away it was, Approve, Choose it to fly. node flyer-planner.mjs <folder for pictures>
import { execFileSync } from 'node:child_process';
import { writeFileSync } from 'node:fs';
const OUT = process.argv[2], wait = ms => new Promise(r => setTimeout(r, ms));
const picture = name => writeFileSync(`${OUT}/${name}.png`, execFileSync('adb', ['exec-out', 'screencap', '-p'], { maxBuffer: 1e8 }));
const page = (await (await fetch('http://127.0.0.1:9222/json')).json()).find(t => t.type === 'page');
console.log('the page:', page?.url.replace(/k=.*/, 'k=…'));
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((yes, no) => { ws.onopen = yes; ws.onerror = no; });
let n = 0; const asked = new Map();
ws.onmessage = m => { const d = JSON.parse(m.data); asked.get(d.id)?.(d); asked.delete(d.id); };
const run = async js => {
  const d = await new Promise(yes => { asked.set(++n, yes); ws.send(JSON.stringify({ id: n, method: 'Runtime.evaluate', params: { expression: `(async () => { ${js} })()`, awaitPromise: true, returnByValue: true, userGesture: true } })); });
  if (d.result?.exceptionDetails) throw new Error(d.result.exceptionDetails.exception?.description || 'it failed');
  return d.result?.result?.value;
};
const until = async (js, what, ms = 60000) => {
  for (const end = Date.now() + ms; ;) {
    if (await run(`return !!(${js})`).catch(() => false)) return;      // a page being left answers nothing
    if (Date.now() > end) throw new Error(`waited for ${what}: ` + await run('return document.body.innerText.slice(0, 600)').catch(e => e.message));
    await wait(300);
  }
};
const timed = async (what, f) => { const t = Date.now(); await f(); console.log(`${what}: ${((Date.now() - t) / 1000).toFixed(1)} s`); };

await until(`document.querySelector('#flights') && !/Loading/.test(document.querySelector('#flights').textContent)`, 'the list of flights');
await run(`const c = Object.assign(document.createElement('canvas'), { width: 2000, height: 1500 }), g = c.getContext('2d');
  g.fillStyle = '#8fb4dc'; g.fillRect(0, 0, 2000, 1500); g.fillStyle = '#867c70'; g.fillRect(200, 200, 1600, 1300);
  g.strokeStyle = '#e02020'; g.lineWidth = 12; g.beginPath(); g.moveTo(900, 1300); g.lineTo(1000, 800); g.lineTo(1100, 350); g.stroke();
  const b = await new Promise(r => c.toBlob(r, 'image/jpeg', .9)), d = new DataTransfer(); d.items.add(new File([b], 'Emulator wall.jpg', { type: 'image/jpeg' }));
  const f = document.querySelector('#file'); f.files = d.files; f.dispatchEvent(new Event('change'));`);
await timed('a flight made from a photo', () => until(`document.querySelector('#panel section')`, 'the flight to open'));
await timed('lines looked for', () => until(`document.querySelector('#found [data-acc]')`, 'the red line to be found'));
await run(`document.querySelector('#found [data-acc]').click(); document.querySelector('#f-scale-away').click();`);
await run(`const a = document.querySelector('#f-away-m'); a.value = '12'; a.dispatchEvent(new Event('input', { bubbles: true })); a.dispatchEvent(new Event('change', { bubbles: true }));`);
await timed('planned', () => until(`document.querySelector('#save').textContent === 'Saved' && !document.querySelector('#f-approve').disabled`, 'a plan that can be approved'));
await run('scrollTo(0, 0)'); await wait(500); picture('3-drawn');
await run(`document.querySelector('#f-approve').click(); for (const c of document.querySelectorAll('#dlg .chk')) c.click(); document.querySelector('#dlg-yes').click();`);
await until(`document.querySelector('#f-fly')`, 'the approval');
await run(`document.querySelector('#approval').scrollIntoView()`); await wait(500); picture('4-approved');
run(`document.querySelector('#f-fly').click()`).catch(() => {});       // the page goes with it
await wait(1000);
process.exit(0);
