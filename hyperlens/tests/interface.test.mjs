import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

async function source(name) {
  const file = new URL("../../assets/hyperlens/" + name + ".js", import.meta.url);
  return import("data:text/javascript;base64," + (await readFile(file)).toString("base64"));
}
const { copy, monthLabel } = await source("i18n");
const { rows, matches, safeUrl, bibtex, timelineSteps, resolvePaper } = await source("data");
test("Retired links open the surviving work without adding a second point", () => {
  const ids = new Map([["doi:main", {}]]);
  assert.equal(resolvePaper("doi:old", ids, {"doi:old": "doi:main"}), "doi:main");
  assert.equal(resolvePaper("doi:main", ids), "doi:main");
  assert.equal(resolvePaper("doi:old", ids, {"doi:old": "doi:missing"}), null);
  assert.equal(resolvePaper("__proto__", ids), null);
  assert.equal(ids.size, 1);
});
function keys(obj, prefix = "") {
  return Object.entries(obj)
    .flatMap(([key, v]) => {
      const name = prefix + key;
      return v && typeof v === "object" ? keys(v, name + ".") : [name];
    })
    .sort();
}
test("English and Chinese expose the same interface strings and month origin", () => {
  assert.deepEqual(keys(copy.en), keys(copy.zh));
  assert.equal(monthLabel(47, copy.zh), "2026年12月");
  assert.match(monthLabel(0, copy.en), /Jan 2023/);
});
test("Theme rank controls colour, while all memberships control intersections", () => {
  const columns = {
    id: ["a"],
    x: [1],
    y: [2],
    ring: [1],
    themes: [7],
    a1: [0],
    month: [47],
    dir: [-1],
    flags: [2],
  };
  const themes = [{}, {}, {}];
  const p = rows({ ...columns, theme1: [2], theme2: [0] }, themes)[0];
  assert.deepEqual([p.first, p.second], [2, 0]);
  assert.deepEqual([rows(columns, themes)[0].first, rows(columns, themes)[0].second], [0, 1]);
  assert.ok(matches(p, [0, 1], 47));
  assert.ok(matches(p, [0, 1], 47, 1));
  assert.ok(!matches(p, [0, 1], 47, 0));
  assert.ok(!matches(p, [0, 3], 47));
  assert.ok(!matches(p, [], 46));
});
test("External links and citation exports handle real metadata as text", () => {
  assert.equal(safeUrl("javascript:alert(1)"), null);
  assert.equal(safeUrl(null), null);
  const bib = bibtex({
    id: "arxiv:123",
    title: "A {test}",
    authors: [{ name: "One" }, { name: "Two" }],
    date: "2026-12-01",
    venue: "arXiv",
    links: { arxiv: "https://arxiv.org/abs/123" },
  });
  assert.match(bib, /One and Two/);
  assert.match(bib, /year = \{2026\}/);
  assert.match(bib, /title = \{A test\}/);
});

test("Playback skips empty periods and reveals a dense month by actual paper dates", () => {
  const points = [2, 2, 3, 8].map((day) => ({
    month: 47,
    day,
    time: 47 + (day - 1) / 32,
    mask: 1,
  }));
  const steps = timelineSteps(points);
  assert.deepEqual(
    steps.map((s) => s.day),
    [2, 3, 8],
  );
  assert.deepEqual(
    steps.map((s) => points.filter((p) => matches(p, [], s.at)).length),
    [2, 3, 4],
  );
  assert.deepEqual(timelineSteps([{ month: 47 }, { month: 47 }]), [{ month: 47, at: 47 }]);
  assert.deepEqual(timelineSteps([]), []);
});
