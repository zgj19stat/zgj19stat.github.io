import { el, prose, button, download } from "./ui.js";
import { matches, bibtex, safeUrl } from "./data.js";
import { dateLabel } from "./i18n.js";
import { readings, readingBody, readingList, readingNote } from "./reading.js";
import { typeset } from "./typeset.js";

function link(label, url) {
  const a = el("a", "hl-link", label);
  a.href = url;
  return a;
}
function stats(parent, labels, values) {
  const box = el("dl", "hl-stats");
  labels.forEach((label, i) => {
    if (values[i] === 0) return;
    const cell = el("div");
    cell.append(prose("dt", "", label), el("dd", "", values[i]));
    box.append(cell);
  });
  if (box.childElementCount) parent.append(box);
}

export function details(dialog, store, model, state, L, lang) {
  const body = el("div", "hl-dialog-body");
  const close = button("×", () => dialog.close(), "hl-close");
  close.setAttribute("aria-label", L.close);
  dialog.append(close, body);
  dialog.setAttribute("aria-labelledby", "hl-paper-title");
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog && !body.contains(e.target)) {
      const b = dialog.getBoundingClientRect();
      if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom)
        dialog.close();
    }
  });
  let serial = 0;
  dialog.addEventListener("close", () => {
    // A later paper may already be open when the queued close event fires.
    if (!dialog.open) serial++;
  });
  return async function open(id) {
    const version = ++serial;
    dialog.scrollTop = 0;
    body.replaceChildren(prose("h2", "", L.loading));
    body.firstChild.id = "hl-paper-title";
    if (!dialog.open) dialog.showModal();
    try {
      const p = await store.paper(id);
      if (version !== serial || !dialog.open) return;
      const pt = model.byId.get(id);
      const deep = p.card?.version === 2;
      dialog.classList.toggle("hl-deep", deep);
      const title = prose("h2", "", p.title);
      title.id = "hl-paper-title";
      body.replaceChildren(
        prose("div", "hl-kicker", L.detail),
        title,
        prose("p", "hl-authors", p.authors.map((a) => a.name).join(", ")),
        prose(
          "p",
          "hl-meta",
          [p.venue, dateLabel(p.date, L), L.rings[pt.ring]].filter(Boolean).join(" · "),
        ),
      );
      const section = (header, text) => {
        if (!text) return;
        body.append(prose("h3", "", header), prose("p", "", text));
      };
      if (deep) {
        readingBody(body, p, readings(model.points, state), open, L, lang);
      } else if (p.judgement) {
        const why =
          p.judgement["why_" + lang] || (p.judgement.why_en && "EN · " + p.judgement.why_en);
        if (p.assessment?.basis === "title") body.append(prose("p", "hl-meta", L.titleAssessment));
        const work = model.lens.anchors.find((a) => a.key === p.judgement.closest_anchor);
        section(L.relatedTo + " · " + (work?.short || p.judgement.closest_anchor), why);
        body.append(
          prose(
            "p",
            "hl-meta",
            L.grade + " " + p.judgement.grade + "/3 · " + L.relation[p.judgement.relation],
          ),
        );
      } else body.append(prose("p", "hl-meta", L.pending));
      if (!deep) readingNote(body, p, L, lang);
      const links = el("div", "hl-links"),
        seen = new Set();
      for (const [key, label] of Object.entries(L.linkLabels)) {
        const url = safeUrl(p.links[key]);
        if (url && !seen.has(url)) {
          links.append(link(label, url));
          seen.add(url);
        }
      }
      if (deep) {
        for (const [label, u] of [[L.code, p.card.code_url], ...p.card.data_urls.map((u) => [L.data, u])]) {
          const url = safeUrl(u);
          if (url && !seen.has(url)) {
            links.append(link(label, url));
            seen.add(url);
          }
        }
      }
      body.append(links);
      section(
        L.themeFilter,
        p.themes.map((id) => model.lens.themes.find((t) => t.id === id).name).join(" · "),
      );
      const similarity = el("details", "hl-similarity");
      similarity.append(
        el("summary", "", L.closestWorks),
        prose("p", "hl-meta", L.similarityHelp),
        prose(
          "p", "",
          p.closest
            .map((c) => model.lens.anchors[c.index].short + " (" + c.cosine.toFixed(2) + ")")
            .join(" · "),
        ),
      );
      body.append(similarity);
      if (p.card && !deep) {
        const card = p.card[lang] || p.card.en;
        if (card) {
          body.append(prose("h3", "", L.guideTitle));
          const src = safeUrl(p.card.url);
          if (src) body.append(link(L.basis[p.card.basis], src));
          section(L.readFirst, card.read_first);
          for (const [key, label] of Object.entries(L.cardFields)) {
            const basis = L.basis[p.card.source?.[key]];
            section(basis ? label + " · " + basis : label, card[key]);
          }
          section(L.models, p.card.models_used?.join(", "));
          const resources = el("div", "hl-links");
          for (const [label, url] of [
            [L.code, p.card.code_url],
            ...(p.card.data_urls || []).map((u) => [L.data, u]),
          ]) {
            if (safeUrl(url)) resources.append(link(label, safeUrl(url)));
          }
          if (resources.childElementCount) body.append(resources);
        }
      }
      if (deep && p.abstract) {
        const abstract = el("details", "hl-original-abstract");
        abstract.append(el("summary", "", L.abstract), prose("p", "", p.abstract));
        abstract.ontoggle = () => typeset(abstract);
        body.append(abstract);
      } else if (p.abstract_source === "arXiv") section(L.abstract, p.abstract);
      for (const c of p.contexts || [])
        section(L.evidence, typeof c === "string" ? c : c.sentence || c.text);
      const citation = bibtex(p),
        actions = el("div", "hl-links");
      const save = () => download(id.replace(/[^\w-]/g, "_") + ".bib", citation);
      const cp = button(L.copyBib, async () => {
        try {
          await navigator.clipboard.writeText(citation);
          cp.textContent = L.copied;
        } catch {
          save();
        }
      });
      actions.append(cp, button(L.downloadBib, save));
      body.append(actions);
      typeset(body);
    } catch {
      if (version !== serial || !dialog.open) return;
      body.replaceChildren(
        prose("h2", "", L.failed),
        button(L.retry, () => open(id)),
      );
      body.firstChild.id = "hl-paper-title";
    }
  };
}

export function sidePanel(panel, store, model, state, L, lang, onWork, open) {
  let serial = 0;
  let showNew = false;
  const { lens, points, today, byId } = model;
  const batch = 5;
  async function paperList(parent, ids, initial, version, { citedWork, showDateAndGuide } = {}) {
    let index = 0;
    const list = el("div", "hl-paper-list");
    parent.append(list);
    async function add(n) {
      const slice = ids.slice(index, index + n);
      const items = await Promise.all(slice.map((id) => store.paper(id)));
      if (version !== serial) return;
      for (const p of items) {
        const b = button("", () => open(p.id), "hl-paper");
        b.dataset.paper = p.id;
        const pt = byId.get(p.id);
        const meta = [
          p.venue,
          showDateAndGuide && dateLabel(p.date, L),
          L.rings[pt.ring],
          L.relation[p.judgement?.relation],
          showDateAndGuide && p.card && L.guideTitle,
        ].filter(Boolean);
        b.append(
          prose("span", "hl-paper-title", p.title),
          prose("span", "hl-meta", meta.join(" · ")),
        );
        list.append(b);
        if (citedWork) {
          for (const context of (p.contexts || []).filter(
            (c) => c.anchor === citedWork && c.text,
          )) {
            list.append(prose("blockquote", "hl-context", context.text));
            if (context.intents?.length)
              list.append(prose("p", "hl-meta", context.intents.join(" · ")));
          }
        }
      }
      index += slice.length;
      if (index < ids.length) {
        const more = button(
          L.more(ids.length - index),
          async () => {
            more.disabled = true;
            try {
              more.remove();
              await add(batch);
            } catch {
              retry(list, () => add(batch));
            }
          },
          "hl-more",
        );
        list.append(more);
      }
      typeset(list);
    }
    await add(initial);
  }
  function retry(parent, job) {
    const msg = el("div", "hl-error");
    msg.append(
      prose("p", "", L.failed),
      button(L.retry, () => {
        msg.remove();
        job().catch(() => retry(parent, job));
      }),
    );
    parent.append(msg);
  }
  function setNewView(value) {
    showNew = value;
    render();
    panel.querySelector(".hl-new-toggle")?.focus({ preventScroll: true });
  }
  async function render() {
    const version = ++serial;
    panel.replaceChildren();
    panel.dataset.view = state.tab;
    panel.setAttribute("aria-busy", "true");
    panel.scrollTop = 0;
    const visible = points.filter((p) => matches(p, state.selected, state.month, state.maxRing));
    const ids = new Set(visible.map((p) => p.id));
    if (state.tab !== "today") showNew = false;
    try {
      if (state.tab === "today") {
        const newPapers = visible.filter((p) => p.flags & 2);
        const newHeading = L.new + " · " + L.count(newPapers.length);
        if (showNew) {
          panel.append(
            button(L.backToToday, () => setNewView(false), "hl-new-toggle"),
            prose("h2", "hl-panel-title", newHeading),
          );
          if (!newPapers.length) {
            panel.append(prose("p", "hl-empty", L.noNew));
          } else {
            newPapers.sort(
              (a, b) => (b.flags & 16) - (a.flags & 16) || a.ring - b.ring || b.time - a.time,
            );
            await paperList(
              panel,
              newPapers.map((p) => p.id),
              batch,
              version,
              { showDateAndGuide: true },
            );
          }
          return;
        }
        const counters = el("div", "hl-today-stats");
        const newButton = button("", () => setNewView(true), "hl-new-toggle hl-new-count");
        newButton.setAttribute("aria-label", newHeading);
        const arrow = el("span", "hl-stat-arrow", "›");
        arrow.setAttribute("aria-hidden", "true");
        newButton.append(
          el("span", "hl-stat-number", newPapers.length),
          el("span", "hl-stat-label", L.new),
          arrow,
        );
        const thisMonth = el("div");
        const monthCount = visible.filter((p) => p.month === Math.floor(state.month)).length;
        thisMonth.append(
          el("span", "hl-stat-number", monthCount),
          el("span", "hl-stat-label", L.thisMonth),
        );
        counters.append(newButton, thisMonth);
        panel.append(counters);
        const guides = readings(visible, state);
        const shown = new Set();
        const jobs = [];
        if (guides.length) {
          const papers = await Promise.all(guides.map((p) => store.paper(p.id)));
          if (version !== serial) return;
          const deep = papers.filter((p) => p.card?.version === 2);
          readingList(panel, deep, today, L, lang, open);
          const legacy = papers.filter((p) => p.card && p.card.version !== 2);
          if (legacy.length) {
            const group = el("section", "hl-group");
            group.append(prose("h3", "", L.legacyGuides));
            panel.append(group);
            jobs.push(paperList(group, legacy.map((p) => p.id), 3, version));
          }
          for (const p of papers) if (p.card) shown.add(p.id);
        }
        for (const a of lens.anchors) {
          const group = (today.groups[a.key] || [])
            .filter((id) => ids.has(id) && !shown.has(id))
            .sort((a, b) => byId.get(a).ring - byId.get(b).ring);
          if (!group.length) continue;
          const section = el("section", "hl-group");
          const heading = button("", () => onWork(a.key), "hl-group-heading");
          heading.append(prose("span", "", L.near(a.short)), el("small", "", group.length));
          section.append(heading);
          panel.append(section);
          jobs.push(paperList(section, group, 1, version));
        }
        if (!jobs.length && !shown.size) panel.append(prose("p", "hl-empty", L.noNew));
        await Promise.all(jobs);
      } else if (state.tab === "fronts") {
        const payload = await store.get("fronts.json");
        if (version !== serial) return;
        const active = state.selected.map((i) => lens.themes[i].id);
        const displayTheme = new Map(lens.themes.map((t) => [t.id, t.name]));
        const directions = payload.directions.filter(
          (d) => !active.length || active.includes(d.theme),
        );
        if (!directions.length) panel.append(prose("p", "hl-empty", L.directionEmpty));
        if (!payload.momentum_available) panel.append(prose("p", "hl-meta", L.trendPending));
        for (const d of [...directions].sort(
          (a, b) => Number(b.rising) - Number(a.rising) || b.count - a.count,
        )) {
          const row = el("section", "hl-group");
          row.append(
            prose("h3", "", lang === "zh" ? d.name_zh : d.name),
            prose("p", "", lang === "zh" ? d.description_zh : d.description),
            prose(
              "p",
              "hl-meta",
              [displayTheme.get(d.theme), L.count(d.count), d.rising && L.rising]
                .filter(Boolean)
                .join(" · "),
            ),
          );
          if (d.momentum != null) {
            row.append(
              prose(
                "p",
                "hl-meta",
                L.momentum(d.momentum.toFixed(2), d.lower.toFixed(2), d.upper.toFixed(2)),
              ),
            );
          }
          panel.append(row);
        }
        const pairs = (payload.white_space || []).filter((pair) =>
          active.every((t) => pair.themes.includes(t)),
        );
        if (pairs.length) {
          panel.append(prose("h3", "", L.overlap), prose("p", "hl-meta", L.overlapAbout));
          const table = el("table", "hl-overlap");
          table.setAttribute("aria-label", L.overlap);
          const head = el("thead"),
            headRow = el("tr");
          headRow.append(el("td"));
          const keys = lens.themes.filter((theme) =>
            pairs.some((p) => p.themes.includes(theme.id)),
          );
          for (const t of keys) {
            const cell = el("th", "", L.themeShort[t.id]);
            cell.scope = "col";
            cell.title = t.name;
            cell.setAttribute("aria-label", t.name);
            headRow.append(cell);
          }
          head.append(headRow);
          table.append(head);
          const body = el("tbody");
          const lookup = new Map(pairs.map((p) => [[...p.themes].sort().join("+"), p]));
          for (const [index, first] of keys.entries()) {
            const row = el("tr");
            const header = el("th", "", L.themeShort[first.id]);
            header.scope = "row";
            header.title = first.name;
            header.setAttribute("aria-label", first.name);
            row.append(header);
            for (const [column, second] of keys.entries()) {
              const pair = index < column && lookup.get([first.id, second.id].sort().join("+"));
              const cell = el("td", "", pair ? pair.ratio.toFixed(2) : "");
              if (pair) {
                const hint = [
                  first.name + " × " + second.name,
                  L.overlapPapers(pair.count),
                  pair.anchored && L.overlapAnchor,
                ].filter(Boolean);
                cell.title = hint.join(" · ");
                cell.setAttribute("aria-label", [...hint, pair.ratio.toFixed(2)].join(" · "));
                cell.classList.toggle("hl-overlap-above", pair.ratio > 1);
                if (pair.anchored) cell.append(el("sup", "", "·"));
              }
              row.append(cell);
            }
            body.append(row);
          }
          table.append(body);
          panel.append(table);
        }
      } else if (!state.work) {
        panel.append(prose("h2", "hl-panel-title", L.allWorks));
        for (const a of lens.anchors) {
          const b = button("", () => onWork(a.key), "hl-work");
          b.dataset.work = a.key;
          b.append(
            el("span", "hl-work-key", a.short),
            prose("span", "hl-paper-title", a.title),
            prose("span", "hl-meta", L.statuses[a.status]),
          );
          panel.append(b);
        }
      } else {
        const a = lens.anchors.find((a) => a.key === state.work),
          ai = lens.anchors.indexOf(a);
        const work = await store.get("works/" + encodeURIComponent(a.key) + ".json");
        if (serial !== version) return;
        const beam = visible.filter((p) => p.anchor === ai);
        const citing = work.citing.filter((id) => ids.has(id));
        panel.append(
          button("‹ " + L.back, () => onWork(null), "hl-more"),
          prose("div", "hl-kicker", a.short),
          prose("h2", "hl-panel-title", a.title),
          prose(
            "p",
            "hl-meta",
            [
              L.statuses[a.status],
              a.venue,
              ...a.themes.map((id) => lens.themes.find((t) => t.id === id).name),
            ]
              .filter(Boolean)
              .join(" · "),
          ),
        );
        const links = el("div", "hl-links");
        for (const item of a.links)
          if (safeUrl(item.url)) links.append(link(item.label, safeUrl(item.url)));
        panel.append(links, prose("p", "hl-beam", L.beam(beam.length)));
        stats(
          panel,
          [L.core, L.last3, L.citeIt],
          [
            beam.filter((p) => p.ring === 0).length,
            beam.filter((p) => p.month > Math.floor(state.month) - 3).length,
            citing.length,
          ],
        );
        const ranked = work.closest_new.filter((id) => ids.has(id));
        if (ranked.length) {
          panel.append(prose("h3", "", L.closestNew));
          await paperList(panel, ranked, 3, version);
        }
        if (serial !== version) return;
        if (citing.length) {
          panel.append(prose("h3", "", L.citations));
          await paperList(panel, citing, 3, version, { citedWork: a.key });
        }
        if (serial !== version) return;
        // Venue totals in M1 are for the full dossier. Only present them with that scope.
        if (
          !state.selected.length &&
          state.maxRing === 2 &&
          state.month === state.latest &&
          Object.keys(work.venues).length
        ) {
          panel.append(prose("h3", "", L.venues));
          for (const [v, n] of Object.entries(work.venues)
            .sort((a, b) => b[1] - a[1])
            .slice(0, 6))
            panel.append(prose("p", "hl-venue", v + " · " + n));
        }
        if (!beam.length) panel.append(prose("p", "hl-empty", L.noPapers));
        const actions = el("div", "hl-links");
        if (beam.length) {
          const db = button(L.dossierBib, async () => {
            db.disabled = true;
            try {
              const records = await Promise.all(beam.map((p) => store.paper(p.id)));
              download(a.key + ".bib", records.map(bibtex).join("\n"));
            } catch {
              retry(actions, () => render());
            } finally {
              db.disabled = false;
            }
          });
          actions.append(db);
        }
        actions.append(
          link(
            L.feed,
            store.base +
              "feeds/" +
              encodeURIComponent(a.key) +
              (lang === "zh" ? ".zh.xml" : ".xml"),
          ),
        );
        panel.append(actions);
      }
    } catch {
      if (version === serial) retry(panel, render);
    } finally {
      if (serial === version) {
        typeset(panel);
        panel.setAttribute("aria-busy", "false");
      }
    }
  }
  return render;
}
