function shortLastLine(block) {
  if (!block.getClientRects().length) return false;
  const range = document.createRange();
  range.selectNodeContents(block);
  const lines = [];
  for (const rect of range.getClientRects()) {
    if (rect.width < 0.5 || !rect.height) continue;
    const line = lines.find((l) => Math.abs(l.top - rect.top) < 2);
    if (line) {
      line.left = Math.min(line.left, rect.left);
      line.right = Math.max(line.right, rect.right);
    } else lines.push({ top: rect.top, left: rect.left, right: rect.right });
  }
  if (lines.length < 2) return false;
  const last = lines.sort((a, b) => a.top - b.top).at(-1);
  return last.right - last.left < block.clientWidth / 3;
}

export function typeset(root) {
  for (const el of root.querySelectorAll("[data-type]")) {
    el.style.maxWidth = "";
    if (!shortLastLine(el)) continue;
    const width = el.getBoundingClientRect().width;
    for (let percent = 98; percent >= 74; percent -= 2) {
      el.style.maxWidth = Math.floor((width * percent) / 100) + "px";
      if (!shortLastLine(el)) break;
    }
  }
}

export function watchType(root) {
  window.__hyperlensRunts = () =>
    [...root.querySelectorAll("[data-type]")].filter(shortLastLine).map((el) => el.textContent);
  let pending;
  const reflow = () => {
    cancelAnimationFrame(pending);
    pending = requestAnimationFrame(() => typeset(root));
  };
  window.addEventListener("resize", reflow);
  document.fonts.ready.then(reflow);
  document.fonts.addEventListener("loadingdone", reflow);
}
