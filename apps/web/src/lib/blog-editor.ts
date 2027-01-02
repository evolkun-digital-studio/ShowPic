const allowed = new Set("P DIV BR H1 H2 H3 H4 H5 H6 BLOCKQUOTE PRE CODE UL OL LI STRONG B EM I U S STRIKE SPAN A IMG FIGURE FIGCAPTION HR TABLE THEAD TBODY TFOOT TR TH TD".split(" "));
const remove = new Set("SCRIPT STYLE IFRAME OBJECT EMBED TEMPLATE SVG MATH NOSCRIPT META LINK BASE".split(" "));
const styles: Record<string, RegExp> = {
  "text-align": /^(left|center|right|justify)$/,
  "font-weight": /^(bold|600|700)$/,
  "font-style": /^italic$/,
  "text-decoration": /^(underline|line-through|underline line-through)$/,
  "text-decoration-line": /^(underline|line-through|underline line-through)$/,
};

export function safeEditorUrl(value: string, link = false) {
  const url = value.trim();
  return !!url && !/[\s\\\u0000-\u001f]/.test(url) && (/^\/(?!\/)/.test(url)
    || /^https?:\/\/[^/]/i.test(url) || (link && /^(#|mailto:)/i.test(url)));
}

function normalizeOfficeLists(content: DocumentFragment) {
  let list: HTMLOListElement | HTMLUListElement | null = null;
  let previous: Element | null = null;
  for (const paragraph of content.querySelectorAll("p[style]")) {
    if (!/mso-list:\s*l\d/i.test(paragraph.getAttribute("style") || "")) continue;
    const marker = [...paragraph.querySelectorAll("span[style]")]
      .find((span) => /mso-list:\s*ignore/i.test(span.getAttribute("style") || ""));
    if (!marker) continue;
    const label = marker.textContent?.trim() || "";
    const tag = /^(?:\d+|[a-z]+)[.)]/i.test(label) ? "ol" : "ul";
    if (!list || list.localName !== tag || paragraph.previousElementSibling !== previous || list.parentNode !== paragraph.parentNode) {
      list = document.createElement(tag);
      const start = /^([1-9]\d{0,3})[.)]/.exec(label)?.[1];
      if (tag === "ol" && start) list.setAttribute("start", start);
      paragraph.before(list);
    }
    marker.remove();
    const item = document.createElement("li");
    item.append(...paragraph.childNodes);
    list.append(item);
    previous = list;
    paragraph.remove();
  }
}

export function sanitizeEditorHTML(html: string) {
  // Template contents are inert while sanitization is in progress.
  const template = document.createElement("template");
  template.innerHTML = html;
  normalizeOfficeLists(template.content);
  for (const node of template.content.querySelectorAll("*")) {
    if (node.namespaceURI !== "http://www.w3.org/1999/xhtml" || remove.has(node.tagName)) { node.remove(); continue; }
    if (!allowed.has(node.tagName)) { node.replaceWith(...node.childNodes); continue; }
    const formatting = (node.getAttribute("style") || "").split(";").flatMap((item) => {
      const [property, value] = item.toLowerCase().split(":").map((part) => part.trim());
      return value && styles[property]?.test(value) ? [`${property}:${value}`] : [];
    });
    const align = node.getAttribute("align");
    if (align && styles["text-align"].test(align)) formatting.push(`text-align:${align}`);
    for (const attr of [...node.attributes]) {
      const { name, value } = attr;
      const image = node.tagName === "IMG";
      const keep = (name === "href" && node.tagName === "A" && safeEditorUrl(value, true))
        || (name === "src" && image && safeEditorUrl(value))
        || (name === "title" && (image || node.tagName === "A"))
        || (name === "alt" && image)
        || (((image && ["width", "height"].includes(name)) || (["TH", "TD"].includes(node.tagName) && ["rowspan", "colspan"].includes(name))
          || (name === "start" && node.tagName === "OL")) && /^[1-9]\d{0,3}$/.test(value));
      if (!keep) node.removeAttribute(name);
    }
    if (formatting.length) node.setAttribute("style", formatting.join(";"));
    if (node.tagName === "IMG" && !node.hasAttribute("src")) node.remove();
  }
  return template.innerHTML;
}
