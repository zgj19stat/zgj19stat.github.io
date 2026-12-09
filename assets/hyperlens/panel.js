import { el, prose, button, download } from "./ui.js";
import { matches, bibtex, safeUrl } from "./data.js";
import { dateLabel } from "./i18n.js";
import { typeset } from "./typeset.js";

function link(label, url) {
  const a = el("a", "hl-link", label);
  a.href = url;
  return a;
}
function stats(parent, labels, values) {
  const box = el("dl", "hl-stats");
  labels.forEach((label, i) => {
    const cell = el("div");
    cell.append(prose("dt", "", label), el("dd", "", values[i]));
    box.append(cell);
  });
  parent.append(box);
}

export function details(dialog, store, model, L, lang) {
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
    serial++;
  });
  return async function open(id) {
    const version = ++serial;
    body.replaceChildren(prose("h2", "", L.loading));
    body.firstChild.id = "hl-paper-title";
    if (!dialog.open) dialog.showModal();
    try {
      const p = await store.paper(id);
      if (version !== serial || !dialog.open) return;
      const pt = model.byId.get(id);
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
      const links = el("div", "hl-links"),
        seen = new Set();
      for (const [key, label] of Object.entries(L.linkLabels)) {
        const url = safeUrl(p.links[key]);
        if (url && !seen.has(url)) {
          links.append(link(label, url));
          seen.add(url);
        }
      }
      body.append(links);
      const section = (header, text) => {
        if (!text) return;
        body.append(prose("h3", "", header), prose("p", "", text));
      };
      section(
        L.themeFilter,
        p.themes.map((id) => model.lens.themes.find((t) => t.id === id).name).join(" · "),
      );
      section(
        L.closestWorks,
        p.closest
          .map((c) => model.lens.anchors[c.index].short + " (" + c.cosine.toFixed(2) + ")")
          .join(" · "),
      );
      if (p.judgement) {
        const why =
          p.judgement["why_" + lang] || (p.judgement.why_en && "EN · " + p.judgement.why_en);
        section(L.relation[p.judgement.relation] || L.detail, why);
      } else body.append(prose("p", "hl-meta", L.pending));
      if (p.card) {
        const card = p.card[lang] || p.card.en;
        if (card)
          for (const [key, label] of Object.entries(L.cardFields))
            section(label, card[key] && (p.card[lang] ? "" : "EN · ") + card[key]);
      }
      if (p.abstract_source === "arXiv") section(L.abstract, p.abstract);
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
  const { lens, points, today, byId } = model;
  const batch = 5;
  async function paperList(parent, ids, initial, version, citedWork = null) {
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
        const meta = [p.venue, L.rings[pt.ring], L.relation[p.judgement?.relation]].filter(Boolean);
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
  async function render() {
    const version = ++serial;
    panel.replaceChildren();
    panel.dataset.view = state.tab;
    panel.setAttribute("aria-busy", "true");
    panel.scrollTop = 0;
    const visible = points.filter((p) => matches(p, state.selected, state.month));
    const ids = new Set(visible.map((p) => p.id));
    try {
      if (state.tab === "today") {
        stats(panel, L.stats, [
          visible.filter((p) => p.flags & 2).length,
          visible.filter((p) => p.month === state.month).length,
          visible.filter((p) => p.flags & 4).length,
        ]);
        const brief = today["brief_" + lang] || (today.brief_en && "EN · " + today.brief_en);
        if (brief) panel.append(prose("p", "", brief));
        const jobs = [];
        for (const a of lens.anchors) {
          const group = (today.groups[a.key] || [])
            .filter((id) => ids.has(id))
            .sort((a, b) => byId.get(a).ring - byId.get(b).ring);
          if (!group.length) continue;
          const section = el("section", "hl-group");
          const heading = button("", () => onWork(a.key), "hl-group-heading");
          heading.append(prose("span", "", L.near(a.short)), el("small", "", group.length));
          section.append(heading);
          panel.append(section);
          jobs.push(paperList(section, group, 1, version));
        }
        if (!jobs.length) panel.append(prose("p", "hl-empty", L.noNew));
        await Promise.all(jobs);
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
            beam.filter((p) => p.month > state.month - 3).length,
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
          await paperList(panel, citing, 3, version, a.key);
        }
        if (serial !== version) return;
        // Venue totals in M1 are for the full dossier. Only present them with that scope.
        if (
          !state.selected.length &&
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
