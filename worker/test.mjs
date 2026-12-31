// Tests the server on this computer with a made-up Nadeo and a made-up site: node test.mjs (npm install first). Asks nothing from outside.
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { rmSync } from "node:fs";

const UID = "TestMapUid0000000000000001", UID2 = "TestMapUid0000000000000002", ID = "00000000-0000-4000-8000-000000000001", acc = n => `${String(n).padStart(8, "0")}-aaaa-4bbb-8ccc-dddddddddddd`;
const MORE = Array.from({ length: 30 }, (_, i) => "TestMapUid00000000000001" + String(i).padStart(2, "0"));
let ghRuns = [], log = [], mode = "ok", first = 20000, expired = false;
const nadeo = createServer((q, a) => {
  const u = new URL(q.url, "http://x"), json = (d, s = 200) => { a.writeHead(s, { "Content-Type": "application/json" }); a.end(JSON.stringify(d)); };
  if (u.pathname === "/data/speedruns.json") return json({ _at: 5, "Fall 2026": { u: "https://www.speedrun.com/tm?h=fall&x=cat1-var1.val1" }, Training: { u: "https://www.speedrun.com/tm?h=training&x=cat2" }, Odd: { u: "https://example.com/tm?x=cat3" } });
  if (/^\/(games|variables|leaderboards)\//.test(u.pathname)) { log.push([u.pathname + u.search]);
    if (mode === "sr down") return json({}, 420);
    if (u.pathname === "/games/tm") return json({ data: { id: "game1" } });
    if (u.pathname.startsWith("/variables/")) return json({ data: { values: { values: { val1: { label: "Fall 2026" }, val2: { label: "Winter 2027" }, val3: { label: "Any%" } } } } });
    if (u.pathname.endsWith("cat2")) return json({}, 404);
    return json({ data: { weblink: "https://www.speedrun.com/tm?x=" + u.searchParams.get("var-var1"), runs: [{ place: 1, run: { times: { primary_t: 1023.45 }, date: "2026-11-24", weblink: "https://www.speedrun.com/tm/runs/a", players: [{ rel: "user", id: "u1" }, { rel: "guest", name: "Guest" }] } }],
      players: { data: [{ rel: "user", id: "u1", names: { international: "tobias2g" }, location: { country: { code: "ch/zh" } } }, { rel: "guest", name: "Guest" }] } } }); }
  if (u.pathname.startsWith("/repos/")) {
    let b = ""; q.on("data", d => b += d); q.on("end", () => { log.push([q.method === "POST" ? "start" : "runs", b && JSON.parse(b), q.headers.authorization, u.pathname]);
      if (mode === "gh down") return json({}, 503);
      if (q.method !== "POST") return json({ workflow_runs: ghRuns });
      if (mode === "gh lost") { ghRuns = [{ created_at: new Date().toISOString(), status: "queued", display_title: "Update points: daily" }]; return json({}, 502); }
      a.writeHead(204); a.end(); }); return; }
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
const start = (...more) => new Promise((ok, no) => { const p = spawn("npx", ["wrangler", "dev", "--port", "8799", "--ip", "127.0.0.1", ...[`SITE:${M}`, `CORE:${M}`, `LIVE:${M}`, `GITHUB:${M}`, `SPEEDRUN:${M}`, "RUNS_GAP:1", "RETRY_MS:1", ...more].flatMap(v => ["--var", v])], { env, detached: true });
  let out = ""; const t = setTimeout(() => no(new Error(out)), 60000); for (const s of [p.stdout, p.stderr]) s.on("data", d => { out += d; if (/Ready on/.test(out)) { clearTimeout(t); ok(p); } }); });
const stop = p => new Promise(r => { p.on("exit", r); process.kill(-p.pid, "SIGTERM"); });
const post = (uid, ip = "1.1.1.1", origin = "https://tmpoints.com") => fetch(`${W}/map/${uid}`, { method: "POST", headers: { Origin: origin, "CF-Connecting-IP": ip } });
let bad = 0; const is = (name, got, want) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) bad++; console.log(ok ? "ok  " : "FAIL", name, ok ? "" : `${JSON.stringify(got)} instead of ${JSON.stringify(want)}`); };
const kinds = () => log.map(x => x[0]).filter(x => x !== "site").join(" ");

rmSync(new URL(".wrangler/state", import.meta.url), { recursive: true, force: true });          // the last test's times and limits
let w = await start();
try {
  is("without the login: setup", [(await post(UID)).status, kinds()], [503, ""]);
  await stop(w); log = []; w = await start("NADEO_LOGIN: user ", "NADEO_PASSWORD:pass", "PRESS_GAP:4000");
  is("nothing fetched yet", (await fetch(`${W}/map/${UID}?since=0`)).status, 204);
  is("a wrong address", [(await fetch(`${W}/`)).status, (await fetch(`${W}/map/x`)).status], [404, 404]);
  is("another site's page", [(await post(UID, "1.1.1.1", "https://example.com")).status, kinds()], [403, ""]);
  const [a, b] = await Promise.all([post(UID), post(UID, "2.2.2.2")]), d = await a.json(), d2 = await b.json();
  is("two at once: one fetch", kinds(), "login top login dates");
  is("the login without spaces", Buffer.from(log.find(x => x[0] === "login")[1].slice(6), "base64").toString(), "user:pass");
  is("the same times to both", d.rows, d2.rows);
  is("rows", [d.rows.length, d.rows[0], d.rows[5], d.rows[99].slice(0, 2)], [100, ["00000001aa", 20000, 1798718400], ["00000006aa", 20005, 0], ["00000100aa", 20099]]);
  is("wait and CORS", [d.wait > 1790 && d.wait <= 1800, a.headers.get("Access-Control-Allow-Origin")], [true, "https://tmpoints.com"]);
  const t = log.filter(x => x[1] > 1e12); is("the gap between requests", t[1][1] - t[0][1] >= 1400, true);
  const n = log.length; await post(UID); is("again too soon: the saved times", log.length, n);
  is("for the other visitors", [(await (await fetch(`${W}/map/${UID}?since=${d.at - 1}`)).json()).rows.length, (await fetch(`${W}/map/${UID}?since=${d.at}`)).status], [100, 204]);
  is("a map that isn't the site's", (await post("TestMapUid0000000000000009")).status, 404);
  log = []; expired = true; mode = "nodates"; const e = await (await post(UID2)).json();
  is("an old token, and no dates", [kinds(), e.rows.length, e.rows[0][2]], ["top login top dates", 100, 0]);
  is("the gap between presses", log.find(x => x[0] === "top")[1] - t[1][1] >= 3900, true);
  const again = async () => { await stop(w); await new Promise(r => setTimeout(r, 500)); w = await start("NADEO_LOGIN:user", "NADEO_PASSWORD:pass", "PRESS_GAP:1500"); };
  await again();
  is("the times stay over a restart", (await fetch(`${W}/map/${UID}?since=0`)).status, 200);
  mode = "empty"; log = []; const s = []; for (let i = 0; i < 11; i++) s.push((await post(MORE[i], "3.3.3.3")).status);
  is("an empty answer is not saved, 10 presses an hour for one visitor", [s.filter(x => x === 502).length, s[10], log.filter(x => x[0] === "top").length, (await fetch(`${W}/map/${MORE[0]}?since=0`)).status], [10, 429, 10, 204]);
  await again(); is("the visitor's presses stay over a restart, another one's are their own", [(await post(MORE[11], "3.3.3.3")).status, (await post(MORE[11], "4.4.4.4")).status], [429, 502]);
  const v6 = []; for (let i = 0; i < 11; i++) v6.push((await post(MORE[12 + i], i % 2 ? `2001:db8:1:2:aaaa::${i + 1}` : `2001:0db8:1:2::${i + 1}`)).status);
  is("one IPv6 network is one visitor", [v6.filter(x => x === 502).length, v6[10], (await post(MORE[22], "2001:db8:1:3::1")).status], [10, 429, 502]);
  mode = "ok"; const q = (await Promise.all([24, 25, 26, 27, 28, 29].map((i, j) => post(MORE[i], `5.5.5.${j}`)))).map(x => x.status);
  is("four at a time, the rest later", [q.filter(x => x === 200).length, q.filter(x => x === 503).length], [4, 2]);
  mode = "down"; log = []; const down = (await post(MORE[22], "6.6.6.1")).status, after = (await post(MORE[23], "6.6.6.2")).status; await again();
  is("Nadeo in trouble: a rest, also over a restart", [down, after, (await post(MORE[23], "6.6.6.3")).status, log.filter(x => x[0] === "top").length], [502, 503, 503, 1]);
  const runs = (method, origin = "https://tmpoints.com") => fetch(`${W}/speedruns?since=0`, { method, headers: { Origin: origin } });
  mode = "sr down"; log = []; is("speedrun.com refuses: nothing is saved, and a rest", [(await runs("POST")).status, (await runs("POST")).status, log.length, (await runs("GET")).status, (await runs("POST", "https://example.com")).status], [502, 503, 1, 204, 403]);
  rmSync(new URL(".wrangler/state", import.meta.url), { recursive: true, force: true }); await again(); mode = "ok"; log = [];
  const [r1, r2] = await Promise.all([runs("POST"), runs("POST")]), sr = await r1.json(), n1 = log.length;
  is("the speedruns, a new campaign's too, once for two presses", [log.map(x => x[0]), (await r2.json()).at === sr.at], [["/games/tm", "/variables/var1", "/leaderboards/game1/category/cat1?top=5&embed=players&var-var1=val2", "/leaderboards/game1/category/cat1?top=5&embed=players&var-var1=val1", "/leaderboards/game1/category/cat2?top=5&embed=players"], true]);
  is("a run", [Object.keys(sr.records), sr.records["Fall 2026"], sr.wait > 21500], [["Winter 2027", "Fall 2026"], { t: 1023450, p: "tobias2g, Guest", u: "https://www.speedrun.com/tm?x=val1", top: [[1023450, "tobias2g, Guest", "ch", "2026-11-24", "https://www.speedrun.com/tm/runs/a"]] }, true]);
  await runs("POST"); is("again too soon: the saved ones", [log.length, (await (await runs("GET")).json()).at], [n1, sr.at]);
  const tick = async time => { log = []; const r = await fetch(`${W}/cdn-cgi/handler/scheduled?cron=x&time=${Date.parse(time)}`); await r.text(); return log.map(x => x[0] === "start" ? x[1].inputs.mode : x[0]).join(" "); };
  const old = { created_at: "2026-12-31T10:00:00Z", status: "completed", display_title: "Update points: hourly" };
  mode = "ok"; ghRuns = [old]; is("no key: nothing is started", await tick("2027-01-01T16:07:00Z"), "");
  await stop(w); await new Promise(r => setTimeout(r, 500)); w = await start("GITHUB_KEY:key ");
  is("every hour", await tick("2027-01-01T16:07:00Z"), "runs hourly");
  const g = log.find(x => x[0] === "start"); is("what GitHub is asked", [g[1], g[2], g[3]], [{ ref: "main", inputs: { mode: "hourly", timer: "true" } }, "Bearer key", "/repos/arttumts/campaign-leaderboard/actions/workflows/update.yml/dispatches"]);
  is("the nights, Monday's and Sunday's", [await tick("2027-01-02T00:17:00Z"), await tick("2027-01-04T00:17:00Z"), await tick("2027-01-03T22:17:00Z"), await tick("2027-01-02T22:17:00Z")], ["runs daily", "", "runs weekly", ""]);
  ghRuns = [{ ...old, status: "in_progress", display_title: "Update points: daily" }]; is("one is going: no hourly run, but a nightly one", [await tick("2027-01-01T16:07:00Z"), await tick("2027-01-02T00:17:00Z")], ["runs", "runs daily"]);
  ghRuns = [old]; mode = "gh down"; is("GitHub is down: four tries", await tick("2027-01-02T00:17:00Z"), "runs runs runs runs");
  mode = "gh lost"; is("started although the answer was lost: not twice", await tick("2027-01-02T00:17:00Z"), "runs daily runs");
} finally { await stop(w).catch(() => {}); nadeo.close(); }
console.log(bad ? `${bad} failed` : "all passed"); process.exit(bad ? 1 : 0);
