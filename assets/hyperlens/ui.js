export function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}
export function prose(tag, cls, text) {
  const node = el(tag, cls, text);
  node.dataset.type = "";
  return node;
}
export function button(label, action, cls) {
  const node = el("button", cls, label);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}
export function download(name, contents) {
  const url = URL.createObjectURL(new Blob([contents], { type: "application/x-bibtex" }));
  const a = el("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
