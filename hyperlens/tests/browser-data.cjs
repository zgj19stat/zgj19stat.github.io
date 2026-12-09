// Run with Node and Playwright from an M1 site bundle. The two Hyperlens pages arrive in M2.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_PACKAGE || "playwright");

async function main() {
  const directory = path.resolve(process.argv[2]);
  const browser = await chromium.launch();
  try {
    for (const lang of ["en", "zh"]) {
      const page = await browser.newPage({ locale: lang === "en" ? "en-US" : "zh-CN" });
      const errors = [];
      page.on("pageerror", error => errors.push(error.message));
      page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
      await page.route("https://hyperlens.test/**", async route => {
        const pathname = decodeURIComponent(new URL(route.request().url()).pathname);
        if (pathname === "/test-document") {
          return route.fulfill({ contentType: "text/html", body: '<!doctype html><meta charset="utf-8">' });
        }
        if (!pathname.startsWith("/hyperlens/data/")) return route.abort();
        const name = pathname.slice("/hyperlens/data/".length);
        try {
          const body = await fs.readFile(path.join(directory, name));
          return route.fulfill({ body, contentType: name.endsWith(".xml") ? "application/atom+xml" : "application/json" });
        } catch {
          return route.fulfill({ status: 404 });
        }
      });
      await page.goto("https://hyperlens.test/test-document");
      const info = await page.evaluate(async lang => {
        async function get(file) {
          const response = await fetch("/hyperlens/data/" + file);
          if (!response.ok) throw new Error(file + " " + response.status);
          return response;
        }
        const [meta, points, lens] = await Promise.all(["meta", "points", "lens"].map(async name => (await get(name+".json")).json()));
        const ids = [points.id[0], points.id.at(-1)];
        for (const id of ids) {
          const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(id)));
          const bucket = hash[0].toString(16).padStart(2, "0");
          const papers = await (await get("papers/"+bucket+".json")).json();
          if (!papers[id]?.title) throw new Error("Missing paper " + id);
        }
        const key = lens.anchors[points.a1[0]].key;
        const dossier = await (await get("works/"+encodeURIComponent(key)+".json")).json();
        const suffix = lang === "zh" ? ".zh.xml" : ".xml";
        const feed = new DOMParser().parseFromString(await (await get("feeds/"+encodeURIComponent(key)+suffix)).text(),"application/xml");
        if (feed.documentElement.localName !== "feed" || feed.documentElement.getAttribute("xml:lang") !== lang) throw new Error("Invalid Atom feed");
        return { points: points.id.length, count: meta.counts.field, dossier: dossier.key, expected: key };
      }, lang);
      assert.ok(info.points > 0);
      assert.equal(info.points, info.count);
      assert.equal(info.dossier, info.expected);
      assert.deepEqual(errors, []);
      console.log(lang, info.points, "points; paper shards, dossier and localized Atom feed passed");
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
