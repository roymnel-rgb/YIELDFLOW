// TEST FIXTURE: serves the fake PayPal API over HTTP on 127.0.0.1 so the real
// Workers runtime (wrangler pages dev) can be tested end to end offline.
// Usage: node mock_paypal_server.mjs <port>
import { createServer } from "node:http";
import { FakePayPal } from "./fakes.mjs";

const pp = new FakePayPal();
const port = Number(process.argv[2] || 8799);
createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const body = Buffer.concat(chunks).toString();
  if (req.url === "/__control" && req.method === "POST") {
    Object.assign(pp, JSON.parse(body));
    res.end("{}");
    return;
  }
  if (req.url === "/__calls") {
    res.setHeader("content-type", "application/json");
    res.end(JSON.stringify(pp.calls));
    return;
  }
  const r = await pp.fetch(`http://127.0.0.1:${port}${req.url}`, { method: req.method, body: body || undefined, headers: req.headers });
  res.statusCode = r.status;
  res.setHeader("content-type", "application/json");
  res.end(await r.text());
}).listen(port, "127.0.0.1", () => console.log(`mock paypal on ${port}`));
