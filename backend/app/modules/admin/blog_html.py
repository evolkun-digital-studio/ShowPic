import re
import uuid
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit

ALLOWED = {
    "p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "code", "ul", "ol", "li",
    "strong", "b", "em", "i", "u", "s", "strike", "span", "a", "img", "figure", "figcaption", "hr",
    "table", "thead", "tbody", "tfoot", "tr", "th", "td",
}
VOID = {"br", "img", "hr"}
DROP = {"script", "style", "iframe", "object", "template", "svg", "math", "head", "noscript"}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
MEDIA_URL = re.compile(r"/(?:api/v1/blog|internal/admin/backend/blogs)/media/([a-f0-9-]{36})")
STYLE = {
    "text-align": {"left", "center", "right", "justify"},
    "font-weight": {"bold", "700", "600"},
    "font-style": {"italic"},
    "text-decoration": {"underline", "line-through", "underline line-through"},
    "text-decoration-line": {"underline", "line-through", "underline line-through"},
}


def safe_url(value: str, *, links=False, absolute=False) -> bool:
    if not value or "\\" in value or re.search(r"[\x00-\x20\x7f]", value):
        return False
    if not absolute and value.startswith("/") and not value.startswith("//"):
        return True
    if links and value.startswith("#"):
        return True
    try:
        url = urlsplit(value)
        return (url.scheme in {"https", "http"} and bool(url.hostname) and url.username is None
                or links and url.scheme == "mailto" and bool(url.path))
    except ValueError:
        return False


def media_url(media_id) -> str:
    return f"/api/v1/blog/media/{media_id}"


def media_id(value):
    if not value or not safe_url(value):
        return None
    match = MEDIA_URL.fullmatch(urlsplit(value).path)
    if match:
        try:
            return uuid.UUID(match[1])
        except ValueError:
            return None
    return None


def normalize_media(value):
    local_id = media_id(value)
    return media_url(local_id) if local_id else value


class ArticleHTML(HTMLParser):
    def __init__(self, *, headings=False, private_media=False):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.text = []
        self.toc = []
        self.media_ids = set()
        self.stack = []
        self.blocked = []
        self.heading = None
        self.headings = headings
        self.private_media = private_media

    def handle_startendtag(self, tag, attrs):
        if tag not in DROP:
            self.handle_starttag(tag, attrs)
            self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        if self.blocked or tag in DROP:
            if tag in DROP:
                self.blocked.append(tag)
            return
        if tag not in ALLOWED:
            return
        values = dict(attrs)
        safe = {}
        if tag in {"a", "img"}:
            key = "href" if tag == "a" else "src"
            url = (values.get(key) or "").strip()
            if safe_url(url, links=tag == "a"):
                if tag == "img":
                    local_id = media_id(url)
                    if local_id:
                        self.media_ids.add(local_id)
                        url = f"/internal/admin/backend/blogs/media/{local_id}" if self.private_media else media_url(local_id)
                    safe["loading"] = "lazy"
                    safe["decoding"] = "async"
                safe[key] = url
            elif tag == "img":
                return
            for attr in ("title", "alt") if tag == "img" else ("title",):
                if values.get(attr) is not None:
                    safe[attr] = values[attr]
        if tag in {"td", "th", "img", "ol"}:
            for key in ("width", "height") if tag == "img" else ("start",) if tag == "ol" else ("colspan", "rowspan"):
                value = values.get(key) or ""
                if re.fullmatch(r"[1-9][0-9]{0,3}", value):
                    safe[key] = value
        declarations = {}
        for declaration in (values.get("style") or "").lower().split(";"):
            key, _, value = declaration.partition(":")
            if value.strip() in STYLE.get(key.strip(), ()):
                declarations[key.strip()] = value.strip()
        if values.get("align") in STYLE["text-align"]:
            declarations["text-align"] = values["align"]
        if declarations:
            safe["style"] = ";".join(f"{key}:{value}" for key, value in declarations.items())
        if tag in HEADINGS and self.headings:
            if self.heading:
                self.handle_endtag(self.heading[0])
            anchor = f"section-{len(self.toc) + 1}"
            safe["id"] = anchor
            self.heading = (tag, anchor, [])
        attributes = "".join(f' {key}="{escape(value, quote=True)}"' for key, value in safe.items())
        self.parts.append(f"<{tag}{attributes}>")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
            return
        if tag not in self.stack:
            return
        while self.stack:
            current = self.stack.pop()
            self.parts.append(f"</{current}>")
            if self.heading and current == self.heading[0]:
                level, anchor, parts = self.heading
                self.toc.append({"id": anchor, "title": " ".join("".join(parts).split()), "level": int(level[1])})
                self.heading = None
            if current == tag:
                break

    def handle_data(self, data):
        if self.blocked:
            return
        self.parts.append(escape(data))
        self.text.append(data)
        if self.heading:
            self.heading[2].append(data)

    def finish(self, content):
        self.feed(content)
        self.close()
        self.blocked.clear()
        while self.stack:
            self.handle_endtag(self.stack[-1])
        return "".join(self.parts)


def sanitize_content(content):
    return ArticleHTML().finish(content)
