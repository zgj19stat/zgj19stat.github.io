// Run against Jekyll with real snapshot data mounted. The suite uses a fresh headless browser.
const { chromium } = require(process.env.PLAYWRIGHT_PACKAGE || "playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const base = process.argv[2] || "http://127.0.0.1:4000";
const output = process.argv[3];
const paperCount = (count, lang) => lang === "en"
  ? `${count.toLocaleString("en")} ${count === 1 ? "paper" : "papers"}`
  : `${count} 篇论文`;
async function settled(page) {
  await page.locator('.hl-panel[aria-busy="false"]').waitFor();
  await page.evaluate(() => document.fonts.ready);
}
async function audit(page, state) {
  await settled(page);
  const runts = await page.evaluate(() => window.__hyperlensRunts());
  assert.equal(runts.length, 0, state + " " + JSON.stringify(runts));
  assert.ok(
    await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    state + " overflow",
  );
}
(async () => {
  const browser = await chromium.launch({ headless: true });
  let count = 0;
  try {
    if (output) await fs.mkdir(output, { recursive: true });
    for (const width of [1360, 1024, 390])
      for (const lang of ["en", "zh"]) {
        const ctx = await browser.newContext({
          viewport: { width, height: 950 },
          reducedMotion: "reduce",
        });
        // Keep shared academic-site assets local and avoid third-party analytics/MathJax calls.
        await ctx.route(/^https?:/, async (route) => {
          const url = new URL(route.request().url());
          if (url.origin === new URL(base).origin) return route.continue();
          if (url.hostname === "zgj19stat.github.io")
            return route.fulfill({
              response: await ctx.request.get(base + url.pathname + url.search),
            });
          return route.fulfill({ status: 200, contentType: "application/javascript", body: "" });
        });
        const page = await ctx.newPage();
        const errors = [];
        page.on("pageerror", (e) => errors.push(e.message));
        page.on("console", (m) => {
          if (m.type() === "error") errors.push(m.text() + " " + m.location().url);
        });
        page.setDefaultTimeout(8000);
        const url = base + (lang === "en" ? "" : "/cn") + "/hyperlens/";
        assert.equal((await page.goto(url)).status(), 200);
        await settled(page);
        const meta = await page.evaluate(async () =>
          Promise.all(
            ["lens", "points"].map((k) =>
              fetch("/hyperlens/data/" + k + ".json").then((r) => r.json()),
            ),
          ),
        );
        const [lens, pts] = meta;
        assert.equal(await page.locator("[data-theme]").count(), lens.themes.length);
        assert.equal(await page.locator(".hl-map").isVisible(), width >= 900);
        assert.equal(await page.locator('[data-tab="people"]').count(), 0);
        const relevance = page.locator(".hl-ring-filter select");
        assert.equal(await relevance.inputValue(), "0", "the first view must be core-only");
        const coreCount = pts.ring.filter((ring) => ring === 0).length;
        assert.ok((await page.locator(".hl-status").innerText()).endsWith(paperCount(coreCount, lang)));
        const readings = page.locator(".hl-reading-link");
        const ids = await readings.evaluateAll((links) => links.map((a) => a.dataset.paper));
        if (ids.length) {
          assert.equal(new Set(ids).size, ids.length);
          for (const id of ids) {
            assert.equal(await page.locator(".hl-paper").evaluateAll(
              (links, k) => links.filter((a) => a.dataset.paper === k).length, id), 1);
          }
          await readings.first().click();
          const deep = page.locator("dialog[open].hl-deep");
          await deep.locator(".hl-comparison").waitFor();
          assert.equal(await deep.locator(".hl-reading-block").count(), 4);
          assert.doesNotMatch(await deep.innerText(), /Where to start|建议先读/);
          assert.ok(await deep.evaluate((d) => d.scrollWidth <= d.clientWidth));
          if (ids.length > 1) {
            await deep.locator(".hl-reading-nav button").last().click();
            await deep.locator(".hl-reading-nav span", { hasText: "2 / " }).waitFor();
          }
          await deep.locator(".hl-close").click();
          await audit(page, "reading navigation");
        }
        if (output && width === 1360)
          await page.screenshot({ fullPage: true, path: path.join(output, "m2-" + lang + ".png") });
        await relevance.selectOption("2");
        for (let n = 0; n <= 2; n++) {
          if (n)
            await page
              .locator("[data-theme]")
              .nth(n - 1)
              .click();
          for (const tab of ["today", "work"]) {
            await page.locator('[data-tab="' + tab + '"]').click();
            await audit(page, lang + width + " themes=" + n + " " + tab);
            count++;
          }
          const expected = pts.themes.filter((mask) =>
            Array.from({ length: n }, (_, i) => i).every((i) => mask & (1 << i)),
          ).length;
          assert.ok(
            (await page.locator(".hl-status").innerText()).endsWith(paperCount(expected, lang)),
            lang + " count",
          );
        }
        for (const i of [1, 0]) await page.locator("[data-theme]").nth(i).click();
        for (const a of lens.anchors) {
          if (width >= 900) {
            const anchor = page.locator('[data-anchor="' + a.key + '"]');
            await anchor.hover({ position: { x: 7, y: 7 } });
            await anchor.focus();
            await page.locator(".hl-tip").waitFor();
            await audit(page, a.key + " focus");
            count++;
            await anchor.press("Enter");
          } else await page.locator('[data-work="' + a.key + '"]').click();
          await settled(page);
          assert.equal(await page.locator(".hl-panel-title").innerText(), a.title);
          await audit(page, a.key + " dossier");
          count++;
          await page.locator(".hl-panel .hl-more").first().click();
          await settled(page);
        }
        await page.locator('[data-tab="today"]').click();
        await settled(page);
        if (width >= 900) {
          const canvas = page.locator(".hl-map canvas");
          await canvas.scrollIntoViewIfNeeded();
          const box = await canvas.boundingBox(),
            fit = Math.min(box.width, box.height) / (2 * lens.geometry.field_radius + 68);
          for (const i of [0, Math.floor(pts.id.length / 2), pts.id.length - 1]) {
            const x = box.x + box.width / 2 + pts.x[i] * fit,
              y = box.y + box.height / 2 + pts.y[i] * fit;
            await page.mouse.move(x, y);
            await page.locator(".hl-tip").waitFor();
            await audit(page, "paper hover " + i);
            count++;
            await page.mouse.click(x, y);
            await page.locator(".hl-dialog[open] .hl-dialog-body .hl-links").first().waitFor();
            await audit(page, "map modal " + i);
            count++;
            await page.keyboard.press("Escape");
          }
          await page.mouse.move(box.x + 5, box.y + 5);
          const first = page.locator(".hl-anchor").first();
          const before = await first.getAttribute("style");
          await page.mouse.wheel(0, -380);
          await page.waitForFunction(
            (before) => document.querySelector(".hl-anchor").getAttribute("style") !== before,
            before,
          );
          const reset = page.locator(".hl-map-tools").getByRole("button");
          assert.equal(await reset.count(), 1);
          assert.equal(await reset.innerText(), lang === "en" ? "Reset view" : "还原视图");
          await reset.click();
          await page.waitForFunction(
            (before) => document.querySelector(".hl-anchor").getAttribute("style") === before,
            before,
          );
        }
        await page.locator(".hl-paper").first().click();
        await page.locator(".hl-dialog[open] .hl-dialog-body .hl-links").first().waitFor();
        const dialogBody = page.locator(".hl-dialog-body");
        if (await dialogBody.getByRole("heading", { name: /Why this paper is related|为什么相关/ }).count()) {
          assert.match(await dialogBody.locator("h3").first().innerText(), /Why this paper is related|为什么相关/);
        }
        const similarity = dialogBody.locator(".hl-similarity");
        assert.equal(await similarity.getAttribute("open"), null);
        await similarity.locator("summary").click();
        assert.match(await similarity.locator("p").last().innerText(), /\(0\.\d{2}\)/);
        await audit(page, "list modal");
        count++;
        const download = page.waitForEvent("download");
        await page.locator(".hl-dialog-body button").last().click();
        assert.ok((await download).suggestedFilename().endsWith(".bib"));
        await page.keyboard.press("Escape");
        const slider = page.locator('input[type="range"]');
        await slider.focus();
        await slider.press("Home");
        await settled(page);
        const firstCount = await page.locator(".hl-status").innerText();
        assert.ok(!firstCount.match(/· 0 (papers|篇)/), "Playback starts with real papers");
        assert.ok(await page.locator(".hl-month").innerText());
        await page.locator(".hl-play").click();
        await page.waitForFunction(() => Number(document.querySelector("#hl-month").value) > 0);
        await page.locator(".hl-play").click();
        await slider.focus();
        await slider.press("End");
        await settled(page);
        await page.locator(".hl-foot summary").click();
        await audit(page, "about");
        count++;
        await page.locator("[data-language-switch]").click();
        await settled(page);
        assert.equal(
          await page.locator("#hyperlens").getAttribute("data-lang"),
          lang === "en" ? "zh" : "en",
        );
        const researchURL = base + (lang === "en" ? "" : "/cn") + "/publications/";
        await page.goto(researchURL);
        const themeLabel = page.locator('[data-hyperedge-label="agent"]');
        if (await themeLabel.isVisible()) {
          await themeLabel.focus();
          await page.locator('[data-research-map-panel] [data-lens-theme="agent"]').click();
          await settled(page);
          assert.equal(
            await page.locator('[data-theme="mas"]').getAttribute("aria-pressed"),
            "true",
          );
          await page.goBack();
        }
        assert.equal(await page.locator('.publication-item a[href*="/hyperlens/#anchor="]').count(), 0);
        await page.goto(url + "#anchor=Distributed%20Hub");
        await settled(page);
        assert.equal(
          await page.locator(".hl-panel-title").innerText(),
          "Distributed Hub Detection in Heterogeneous Graphical Models",
        );
        await page.locator("[data-language-switch]").click();
        await settled(page);
        assert.equal(
          await page.locator(".hl-panel-title").innerText(),
          "Distributed Hub Detection in Heterogeneous Graphical Models",
        );
        assert.equal(errors.length, 0, lang + width + " browser errors " + JSON.stringify(errors));
        console.log(lang, width, "passed");
        await ctx.close();
      }
    console.log(count + " layout and interaction states passed");
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
