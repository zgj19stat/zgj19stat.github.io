// Only the compact map and update index are loaded together. Details share a cache by shard.
export function snapshot(base) {
  const cache = new Map();
  function get(path) {
    if (!cache.has(path)) {
      cache.set(
        path,
        fetch(base + path)
          .then((response) => {
            if (!response.ok) throw new Error(path + " " + response.status);
            return response.json();
          })
          .catch((error) => {
            cache.delete(path);
            throw error;
          }),
      );
    }
    return cache.get(path);
  }
  async function paper(id) {
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(id));
    const bucket = new Uint8Array(bytes)[0].toString(16).padStart(2, "0");
    const record = (await get("papers/" + bucket + ".json"))[id];
    if (!record) throw new Error("Missing paper " + id);
    return record;
  }
  return { get, paper, base };
}

export function rows(columns, themes) {
  return columns.id.map((id, i) => {
    const mask = columns.themes[i];
    const fallback = themes.map((_, bit) => bit).filter((bit) => mask & (1 << bit));
    return {
      id,
      x: columns.x[i],
      y: columns.y[i],
      ring: columns.ring[i],
      mask,
      first: columns.theme1?.[i] ?? fallback[0],
      second: columns.theme2?.[i] ?? fallback[1] ?? -1,
      anchor: columns.a1[i],
      month: columns.month[i],
      flags: columns.flags[i],
      dir: columns.dir[i],
    };
  });
}

export function matches(p, selected, month) {
  return p.month <= month && selected.every((bit) => (p.mask & (1 << bit)) !== 0);
}

export function safeUrl(value) {
  try {
    const u = new URL(value);
    return ["http:", "https:"].includes(u.protocol) ? u.href : null;
  } catch {
    return null;
  }
}

export function bibtex(p) {
  const clean = (value) =>
    String(value)
      .replace(/[{}\\]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  const fields = {
    title: p.title,
    author: p.authors.map((a) => a.name).join(" and "),
    year: p.date.slice(0, 4),
    journal: p.venue,
    url: safeUrl(p.links.doi || p.links.arxiv || p.links.oa || p.links.s2),
  };
  const key = p.id.replace(/[^a-zA-Z0-9:-]/g, "_");
  return (
    "@article{" +
    key +
    ",\n" +
    Object.entries(fields)
      .filter(([, v]) => v)
      .map(([k, v]) => "  " + k + " = {" + clean(v) + "}")
      .join(",\n") +
    "\n}\n"
  );
}
