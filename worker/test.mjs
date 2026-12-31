// Tests the server on this computer with a made-up Nadeo and a made-up site: node test.mjs (npm install first). Asks nothing from outside.
import { spawn } from "node:child_process";
import { createServer } from "node:http";

const UID = "TestMapUid0000000000000001", UID2 = "TestMapUid0000000000000002", ID = "00000000-0000-4000-8000-000000000001", acc = n => `${String(n).padStart(8, "0")}-aaaa-4bbb-8ccc-dddddddddddd`;
const MORE = Array.from({ length: 30 }, (_, i) => "TestMapUid00000000000001" + String(i).padStart(2, "0"));
let log = [], mode = "ok", first = 20000, expired = false;
const nadeo = createServer((q, a) => {
  const u = new URL(q.url, "http://x"), json = (d, s = 200) => { a.writeHead(s, { "Content-Type": "application/json" }); a.end(JSON.stringify(d)); };
  if (u.pathname.startsWith("/data/")) { log.push(["site"]); return u.pathname === "/data/meta.json" ? json({ maps: [UID, UID2, ...MORE].map(uid => ({ uid, mid: ID })) }) : json({}, 404); }
  if (u.pathname.endsWith("/token/basic")) { log.push(["login", q.headers.authorization]); return mode === "login" ? json({}, 401) : json({ accessToken: "t" + log.length }); }
  log.push([u.pathname.includes("leaderboard") ? "top" : "dates", Date.now(), u]);
  if (expired) { expired = false; return json({}, 401); }
  if (mode === "down") return json({}, 503);
  if (mode === "empty") return json({ tops: [{ top: [] }] });
  if (u.pathname.includes("leaderboard")) return json({ tops: [{ top: Array.from({ length: 100 }, (_, i) => ({ accountId: acc(i + 1), position: i + 1, score: first + i })) }] });
  if (mode === "nodates") return json({}, 403);
  json(u.searchParams.get("accountIdList").split(",").map((accountId, i) => ({ accountId, recordScore: { time: first + i + (i === 5 ? 1 : 0) }, timestamp: "2026-12-31T12:00:00+00:00" })));
});
await new Promise(r => nadeo.listen(9123, r));
const env = { ...process.env, WRANGLER_SEND_METRICS: "false", CI: "1" }; for (const k of Object.keys(env)) if (/proxy/i.test(k)) delete env[k];
const M = "http://127.0.0.1:9123", W = "http://127.0.0.1:8799";
const start = (...more) => new Promise((ok, no) => { const p = spawn("npx", ["wrangler", "dev", "--port", "8799", "--ip", "127.0.0.1", ...[`SITE:${M}`, `CORE:${M}`, `LIVE:${M}`, ...more].flatMap(v => ["--var", v])], { env, detached: true });
  let out = ""; const t = setTimeout(() => no(new Error(out)), 60000); for (const s of [p.stdout, p.stderr]) s.on("data", d => { out += d; if (/Ready on/.test(out)) { clearTimeout(t); ok(p); } }); });
const stop = p => new Promise(r => { p.on("exit", r); process.kill(-p.pid, "SIGTERM"); });
const post = (uid, ip = "1.1.1.1", origin = "https://tmpoints.com") => fetch(`${W}/map/${uid}`, { method: "POST", headers: { Origin: origin, "CF-Connecting-IP": ip } });
let bad = 0; const is = (name, got, want) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) bad++; console.log(ok ? "ok  " : "FAIL", name, ok ? "" : `${JSON.stringify(got)} instead of ${JSON.stringify(want)}`); };
const kinds = () => log.map(x => x[0]).filter(x => x !== "site").join(" ");

let w = await start();
try {
  is("without the login: setup", [(await post(UID)).status, kinds()], [503, ""]);
  await stop(w); log = []; w = await start("NADEO_LOGIN: user ", "NADEO_PASSWORD:pass");
  is("nothing fetched yet", (await fetch(`${W}/map/${UID}?since=0`)).status, 204);
  is("a wrong address", [(await fetch(`${W}/`)).status, (await fetch(`${W}/map/x`)).status], [404, 404]);
  is("another site's page", [(await post(UID, "1.1.1.1", "https://example.com")).status, kinds()], [403, ""]);
  const [a, b] = await Promise.all([post(UID), post(UID, "2.2.2.2")]), d = await a.json(), d2 = await b.json();
  is("two at once: one fetch", kinds(), "login top login dates");
  is("the login without spaces", Buffer.from(log.find(x => x[0] === "login")[1].slice(6), "base64").toString(), "user:pass");
  is("the same times to both", d.rows, d2.rows);
  is("rows", [d.rows.length, d.rows[0], d.rows[5], d.rows[99].slice(0, 2)], [100, ["00000001aa", 20000, 1798718400], ["00000006aa", 20005, 0], ["00000100aa", 20099]]);
  is("wait and CORS", [d.wait > 590 && d.wait <= 600, a.headers.get("Access-Control-Allow-Origin")], [true, "https://tmpoints.com"]);
  const t = log.filter(x => x[1] > 1e12); is("the gap between requests", t[1][1] - t[0][1] >= 1400, true);
  const n = log.length; await post(UID); is("again too soon: the saved times", log.length, n);
  is("for the other visitors", [(await (await fetch(`${W}/map/${UID}?since=${d.at - 1}`)).json()).rows.length, (await fetch(`${W}/map/${UID}?since=${d.at}`)).status], [100, 204]);
  is("a map that isn't the site's", (await post("TestMapUid0000000000000009")).status, 404);
  log = []; expired = true; mode = "nodates"; const e = await (await post(UID2)).json();
  is("an old token, and no dates", [kinds(), e.rows.length, e.rows[0][2]], ["top login top dates", 100, 0]);
  await stop(w); await new Promise(r => setTimeout(r, 500)); w = await start("NADEO_LOGIN:user", "NADEO_PASSWORD:pass");
  is("the times stay over a restart", (await fetch(`${W}/map/${UID}?since=0`)).status, 200);
  mode = "empty"; log = []; const s = []; for (let i = 0; i < 21; i++) s.push((await post(MORE[i], "3.3.3.3")).status);
  is("an empty answer is not saved, 20 presses an hour for one visitor", [s.filter(x => x === 502).length, s[20], log.filter(x => x[0] === "top").length, (await fetch(`${W}/map/${MORE[0]}?since=0`)).status], [20, 429, 20, 204]);
  mode = "down"; log = []; is("Nadeo in trouble: a rest", [(await post(MORE[22])).status, (await post(MORE[23])).status, log.filter(x => x[0] === "top").length], [502, 503, 1]);
} finally { await stop(w).catch(() => {}); nadeo.close(); }
console.log(bad ? `${bad} failed` : "all passed"); process.exit(bad ? 1 : 0);
