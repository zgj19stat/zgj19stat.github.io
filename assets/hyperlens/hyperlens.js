import { copy, monthLabel, dateLabel } from "./i18n.js";
import { snapshot, rows, matches, timelineSteps } from "./data.js";
import { field } from "./map.js";
import { sidePanel, details } from "./panel.js";
import { el, prose, button } from "./ui.js";
import { typeset, watchType } from "./typeset.js";

const root = document.getElementById("hyperlens"),
  app = root.querySelector("[data-app]");
const lang = root.dataset.lang,
  L = copy[lang],
  store = snapshot(root.dataset.branchSrc || root.dataset.src);
watchType(root);
async function start() {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(prose("p", "", L.loading));
  try {
    const [meta, lens, columns, today] = await Promise.all(
      ["meta", "lens", "points", "today"].map((k) => store.get(k + ".json")),
    );
    const points = rows(columns, lens.themes);
    mount({
      meta,
      lens,
      points,
      today,
      byId: new Map(points.map((p) => [p.id, p])),
    });
  } catch {
    app.replaceChildren(prose("p", "", L.failed), button(L.retry, start));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

function mount(model) {
  const { meta, lens, points } = model;
  const steps = timelineSteps(points);
  const latest = steps.at(-1)?.at ?? 0;
  let stepIndex = Math.max(0, steps.length - 1);
  const state = {
    selected: [],
    month: latest,
    latest,
    tab: "today",
    work: null,
    maxRing: 2,
    people: null,
    directions: null,
  };
  const intro = root.querySelector("[data-intro]");
  intro.dataset.type = "";
  intro.textContent = L.intro(lens.anchors.length);
  const chips = el("div", "hl-chips"),
    toolbar = el("div", "hl-toolbar"),
    grid = el("div", "hl-grid");
  chips.setAttribute("role", "group");
  chips.setAttribute("aria-label", L.themeFilter);
  const mapColumn = el("div", "hl-map-column"),
    view = el("div", "hl-map"),
    sidebar = el("section", "hl-side");
  const tabs = el("div", "hl-tabs"),
    panel = el("div", "hl-panel"),
    dialog = el("dialog", "hl-dialog");
  tabs.setAttribute("role", "group");
  tabs.setAttribute("aria-label", L.panel);
  panel.tabIndex = 0;
  panel.setAttribute("aria-label", L.panel);
  panel.setAttribute("role", "region");
  sidebar.append(tabs, panel);
  mapColumn.append(view);
  grid.append(mapColumn, sidebar);
  const status = prose("div", "hl-status", "");
  status.setAttribute("role", "status");
  const controls = el("div", "hl-controls"),
    time = el("input"),
    month = el("output", "hl-month");
  time.type = "range";
  time.id = "hl-month";
  time.min = 0;
  time.max = stepIndex;
  time.value = stepIndex;
  time.setAttribute("aria-label", L.time);
  month.htmlFor = time.id;
  let timer;
  const play = button(
    L.play,
    () => {
      if (timer) {
        stop();
        return;
      }
      if (stepIndex === steps.length - 1) setStep(0);
      play.textContent = L.pause;
      play.setAttribute("aria-pressed", "true");
      timer = setInterval(() => {
        setStep(stepIndex + 1);
        if (stepIndex === steps.length - 1) stop();
      }, 1050);
    },
    "hl-play",
  );
  function stop() {
    clearInterval(timer);
    timer = null;
    play.textContent = L.play;
    play.setAttribute("aria-pressed", "false");
  }
  time.oninput = () => {
    stop();
    setStep(Number(time.value));
  };
  play.hidden = time.hidden = steps.length < 2;
  controls.append(play, time, month);
  const foot = el("footer", "hl-foot");
  const pct = (value) => Math.round(100 * value);
  const audit = meta.audit;
  const update = prose(
    "p",
    "",
    [
      L.updated(dateLabel(meta.updated_at, L)),
      L.count(meta.counts.field),
      meta.counts.screened == null
        ? L.judged(meta.counts.judged)
        : L.screened(meta.counts.screened, meta.counts.screening_pool),
      meta.counts.screened_out ? L.screenedOut(meta.counts.screened_out) : null,
      L.guides(meta.counts.cards || 0),
      Number.isFinite(audit?.lower)
        ? L.auditCoverage(
            pct(audit.recall),
            pct(audit.lower),
            pct(audit.upper),
            audit.weeks,
            audit.audited,
          )
        : null,
      audit?.unknown ? L.auditUnknown(audit.unknown) : null,
    ]
      .filter(Boolean)
      .join(" · "),
  );
  const info = el("details"),
    summary = el("summary", "", L.about);
  info.append(
    summary,
    prose("p", "", L.aboutText),
    prose("p", "", L.window(dateLabel(meta.window.start, L), dateLabel(meta.window.end, L))),
  );
  if (Number.isFinite(audit?.recall) && !Number.isFinite(audit?.lower))
    info.append(prose("p", "", L.recall(pct(audit.recall))));
  info.ontoggle = () => typeset(info);
  foot.append(update, info);
  const scope = el("div", "hl-scope");
  const ring = el("label", "hl-ring-filter");
  const filter = el("select");
  ring.append(el("span", "", L.ringFilter), filter);
  for (const value of [2, 0, 1]) {
    const option = el("option", "", L.ringOptions[value]);
    option.value = value;
    filter.append(option);
  }
  filter.value = String(state.maxRing);
  filter.onchange = () => {
    stop();
    state.maxRing = Number(filter.value);
    refresh();
  };
  scope.append(status, ring);
  toolbar.append(scope, controls);
  app.replaceChildren(chips, toolbar, grid, foot, dialog);
  const open = details(dialog, store, model, L, lang);
  const renderPanel = sidePanel(panel, store, model, state, L, lang, selectWork, open);
  const map = field(view, model, state, L, store, selectWork, open);
  const mapTools = el("div", "hl-map-tools"),
    hint = el("span", "hl-hint", L.hint);
  mapTools.append(hint, button(L.reset, map.reset));
  if (meta.research) {
    for (const [layer, source, label] of [
      ["directions", "fronts", L.directionLayer],
      ["people", "people", L.peopleLayer],
    ]) {
      if (layer === "directions" && !lens.directions.length) continue;
      const toggle = button(label, async () => {
        toggle.disabled = true;
        try {
          state[layer] = state[layer] ? null : await store.get(source + ".json");
          toggle.setAttribute("aria-pressed", String(Boolean(state[layer])));
          map.refresh();
        } catch {
          toggle.title = L.failed;
        } finally {
          toggle.disabled = false;
        }
      });
      toggle.setAttribute("aria-pressed", "false");
      mapTools.append(toggle);
    }
  }
  view.append(mapTools);
  const chipButtons = lens.themes.map((theme, i) => {
    const b = button(
      theme.name,
      () => {
        if (state.selected.includes(i)) state.selected = state.selected.filter((v) => v !== i);
        else state.selected = [...state.selected.slice(-1), i];
        state.work = null;
        updateAddress();
        refresh();
      },
      "hl-chip",
    );
    b.title = lang === "zh" ? theme.scope_zh : theme.scope;
    b.style.setProperty("--chip", theme.color);
    b.dataset.theme = theme.id;
    chips.append(b);
    return b;
  });
  const tabButtons = Object.entries(L.tabs)
    .filter(([key]) => meta.research || key === "today" || key === "work")
    .map(([key, label]) => {
      const b = button(label, () => {
        state.tab = key;
        if (key !== "work") state.work = null;
        updateAddress();
        refresh();
      });
      b.dataset.tab = key;
      tabs.append(b);
      return b;
    });
  function setStep(value) {
    stepIndex = value;
    state.month = steps[value].at;
    time.value = value;
    refresh();
  }
  function selectWork(key) {
    stop();
    state.work = key;
    state.tab = "work";
    updateAddress();
    refresh();
    panel.focus({ preventScroll: true });
  }
  function refresh() {
    chipButtons.forEach((b, i) =>
      b.setAttribute("aria-pressed", String(state.selected.includes(i))),
    );
    tabButtons.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tab === state.tab)));
    const chosen = state.selected.map((i) => lens.themes[i].name);
    const mode =
      chosen.length === 2
        ? L.intersection + " · " + chosen.join(" ∩ ")
        : chosen.length === 1
          ? L.lensOne(chosen[0])
          : L.whole;
    status.textContent =
      mode +
      " · " +
      L.count(points.filter((p) => matches(p, state.selected, state.month, state.maxRing)).length);
    const step = steps[stepIndex];
    month.value = !step
      ? ""
      : step.day
        ? dateLabel(Date.UTC(2023, step.month, step.day), L)
        : monthLabel(step.month, L);
    time.setAttribute("aria-valuetext", month.value);
    map.refresh();
    renderPanel();
    typeset(toolbar);
  }
  function updateAddress() {
    let fragment = "";
    if (state.work) fragment = "anchor=" + encodeURIComponent(state.work);
    else if (state.selected.length)
      fragment = "theme=" + state.selected.map((i) => lens.themes[i].id).join("+");
    history.replaceState(
      null,
      "",
      location.pathname + location.search + (fragment ? "#" + fragment : ""),
    );
  }
  function readAddress() {
    const query = new URLSearchParams(location.hash.slice(1));
    const anchor = lens.anchors.find((a) => a.key === query.get("anchor"));
    const ids = (query.get("theme") || "").split(/[ +]/);
    state.work = anchor?.key || null;
    state.tab = anchor ? "work" : "today";
    state.selected = anchor
      ? []
      : lens.themes
          .map((t, i) => (ids.includes(t.id) ? i : -1))
          .filter((i) => i >= 0)
          .slice(0, 2);
    refresh();
    const paper = query.get("paper");
    if (paper && model.byId.has(paper)) open(paper);
  }
  window.addEventListener("hashchange", readAddress);
  stop();
  readAddress();
  typeset(root);
}
start();
