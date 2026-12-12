// Real dashboard HTML/script and network path; small DOM harness so Chromium is optional.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");

async function check() {
  const [origin, path] = process.argv.slice(2);
  const inputs = JSON.parse(readFileSync(path, "utf8"));
  const html = await (await fetch(origin + "/")).text();
  const script = html.match(/<script src="([^"]+)" defer>/)[1];
  const elements = new Map(Array.from(html.matchAll(/\bid="([\w-]+)"/g), ([, id]) => [id, node()]));
  function node() {
    return { value: "", hidden: false, files: [], textContent: "", listeners: {},
      addEventListener(event, fn) { this.listeners[event] = fn; },
      append() {}, replaceChildren() {} };
  }
  let posts = 0;
  const ctx = {
    document: { getElementById: id => elements.get(id), createElement: node },
    TextDecoder, Intl,
    fetch: (url, opts) => {
      if (opts?.method === "POST") {
        posts++;
        opts.headers.Origin = origin;
      }
      return fetch(origin + url, opts);
    }
  };
  elements.get("mode").value = "STANDARD";
  vm.runInNewContext(await (await fetch(origin + script)).text(), ctx);
  const click = id => elements.get(id).listeners.click();
  const choose = (id, data) => elements.get(id).files = [new Blob([Buffer.from(data, "base64")])];
  choose("sports", inputs.invalid);
  choose("schedule", inputs.schedule);
  await click("seal");
  assert.equal(posts, 0, "invalid UTF-8 must not make an HTTP action request");
  assert.match(elements.get("result").textContent, /UTF-8/);
  const empty = await (await fetch(origin + "/api/journal")).json();
  assert.equal(empty.local.length, 1);

  choose("sports", inputs.sports);
  await click("seal");
  assert.equal(posts, 1);
  assert.match(elements.get("result").textContent, /SEALED/);
  const after = await (await fetch(origin + "/api/journal")).json();
  assert.equal(after.local.length, 2);

  choose("ft", inputs.ft);
  await click("score");
  assert.equal(posts, 2);
  assert.match(elements.get("result").textContent, /Оценка записана/);
  const scored = JSON.parse(elements.get("raw").textContent);
  assert.equal(scored.ft_sha256, inputs.ft_sha256);
}
check().catch(error => { console.error(error); process.exitCode = 1; });
