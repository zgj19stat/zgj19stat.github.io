import { el, prose, button } from "./ui.js";
import { safeUrl, matches } from "./data.js";
import { dateLabel } from "./i18n.js";

export function readings(points, state) {
  return points.filter((p) => p.flags & 16 && matches(p, state.selected, state.month, state.maxRing))
    .sort((a, b) => (b.flags & 2) - (a.flags & 2) || b.time - a.time || b.id.localeCompare(a.id));
}

export function readingList(panel, papers, today, L, lang, open) {
  const digest = new Map((today.sentences || []).map((s) => [s.ids[0], s[lang]]));
  for (const fresh of [true, false]) {
    const items = papers.filter((p) => digest.has(p.id) === fresh);
    if (!items.length) continue;
    const group = el("section", "hl-group hl-readings");
    group.append(el("h3", "", fresh ? L.digest : digest.size && papers.some((p) => digest.has(p.id)) ? L.otherGuides : L.dailyGuides));
    for (const p of items) {
      const card = p.card;
      const b = button("", () => open(p.id), "hl-paper hl-reading-link");
      b.dataset.paper = p.id;
      b.title = p.title;
      const top = el("span", "hl-reading-byline");
      top.append(el("strong", "", card.anchor), el("span", "", L.basis[card.basis]));
      b.append(top, prose("span", "hl-paper-title", card[lang].headline));
      if (fresh) b.append(prose("span", "hl-brief", digest.get(p.id)));
      b.append(el("span", "hl-reading-date", dateLabel(p.date, L) + "   ·   " + L.openReading + " →"));
      group.append(b);
    }
    panel.append(group);
  }
}

function evidenceLink(text, url, fragment = "") {
  const href = safeUrl(url);
  if (!href) return el("span", "", text);
  const a = el("a", "hl-link", text);
  a.href = href + (fragment ? "#" + fragment : "");
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function reference(key, card, L) {
  const url = card.url;
  if (key === "abstract" || key === "front") return evidenceLink(L.basis.abstract, url);
  const page = key.match(/^page=(\d+)$/);
  const item = key.match(/\.(T|F)(\d+)$/);
  const section = key.match(/^([SA])(\d+)(?:\.SS(\d+))?(?:\.SSS(\d+))?/);
  const paragraph = key.match(/\.Px(\d+)$/);
  let label = key;
  if (page) label = L.pageNumber(page[1]);
  else if (item) label = (item[1] === "T" ? L.tableNumber : L.figureNumber)(card.reference_numbers?.[key] || item[2]);
  else if (section) {
    const main = section[1] === "A" ? String.fromCharCode(64 + Number(section[2])) : section[2];
    label = "§" + [main, ...section.slice(3)].filter((n) => n && n !== "0").join(".");
    if (paragraph) label += " ¶" + paragraph[1];
  }
  return evidenceLink(label, url, key);
}

function chartView(chart, lang) {
  const figure = el("figure", "hl-figure");
  figure.append(prose("figcaption", "", chart[lang]));
  const pct = chart.unit === "percent";
  const max = pct ? 100 : Math.max(1, ...chart.rows.map((r) => Number(r.value)));
  for (const { label, value } of chart.rows) {
    const row = el("div", "hl-result-row");
    const track = el("span", "hl-result-track");
    const bar = el("span");
    bar.style.width = (100 * Number(value)) / max + "%";
    track.append(bar);
    row.append(el("span", "", label), track, el("strong", "", value + (pct ? "%" : "")));
    figure.append(row);
  }
  return figure;
}

export function readingNote(body, p, L, lang) {
  const note = p.reading_note;
  if (!note?.[lang]) return;
  const block = el("aside", "hl-reading-note");
  const heading = el("div", "hl-block-heading");
  const refs = el("div", "hl-sources");
  for (const key of note.refs) refs.append(reference(key, note, L));
  heading.append(el("h3", "", note.kind === "correction" ? L.readingCorrection : L.readingNote), refs);
  block.append(heading, prose("p", "", note[lang]));
  body.append(block);
}

export function readingBody(body, p, order, open, L, lang) {
  const card = p.card, text = card[lang];
  const top = el("div", "hl-reading-top");
  const badge = el("span", "hl-kicker", L.guideTitle + " · " + L.basis[card.basis]);
  if (card.basis === "abstract") badge.classList.add("hl-abstract-only");
  top.append(badge);
  const pos = order.findIndex((r) => r.id === p.id);
  if (order.length > 1 && pos >= 0) {
    const nav = el("div", "hl-reading-nav");
    const step = (direction) => open(order[(pos + direction + order.length) % order.length].id);
    const prev = button("←", () => step(-1)), next = button("→", () => step(1));
    prev.setAttribute("aria-label", L.previousReading);
    next.setAttribute("aria-label", L.nextReading);
    nav.append(prev, el("span", "", (pos + 1) + " / " + order.length), next);
    top.append(nav);
  }
  const title = prose("h2", "", text.headline);
  title.id = "hl-paper-title";
  title.tabIndex = -1;
  const original = el("div", "hl-original");
  original.append(evidenceLink(p.title, card.url));
  const meta = [p.authors.map((a) => a.name).join(", "), p.venue, dateLabel(p.date, L)].filter(Boolean);
  body.replaceChildren(top, title, original, prose("p", "hl-byline", meta.join(" · ")),
    prose("p", "hl-lead", text.summary));
  readingNote(body, p, L, lang);
  const comparison = el("section", "hl-comparison");
  const source = el("div", "hl-sources");
  source.append(el("span", "", L.analysis), evidenceLink(card.anchor + " · " + L.basis[card.anchor_basis], card.anchor_url));
  comparison.append(prose("h3", "", L.relatedTo + " · " + card.anchor),
    prose("p", "", text.comparison), source);
  body.append(comparison);
  for (const key of ["method", "results", "limitations", "takeaway"]) {
    const block = el("section", "hl-reading-block");
    const header = el("div", "hl-block-heading");
    const refs = el("div", "hl-sources");
    if (key === "takeaway") refs.append(el("span", "", L.analysis));
    else if (card.basis !== "abstract")
      for (const id of card.references[key]) refs.append(reference(id, card, L));
    const heading = card.basis === "abstract" && key === "results" ? L.abstractResult : L.deepFields[key];
    header.append(el("h3", "", heading), refs);
    block.append(header, prose("p", "", text[key]));
    if (key === "results" && card.chart) block.append(chartView(card.chart, lang));
    body.append(block);
  }
  title.focus({ preventScroll: true });
}
