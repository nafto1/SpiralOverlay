import hashlib
import io
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from PIL import Image

from catalog import CODEX_SOURCE, name_key


WIZARD404 = "https://www.wizard404.com/"
IMAGE_HOSTS = {"assets.wizard404.com", "w101helpersite.vercel.app", "wiki.wizard101central.com",
               "raw.githubusercontent.com", "wizard404.com", "www.wizard404.com"}
MAX_BYTES = 3 * 1024 * 1024


def trusted_image(address, base):
    absolute = urljoin(base, address)
    url = urlsplit(absolute)
    if url.scheme != "https" or url.hostname not in IMAGE_HOSTS or url.username or url.password:
        return ""
    if url.hostname == "raw.githubusercontent.com" and not url.path.startswith("/Ian4448/spiral-boss-codex/"):
        return ""
    if not url.path.casefold().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif")):
        return ""
    return absolute


def mob_page(address):
    url = urlsplit(address)
    if url.scheme == "https" and url.hostname in ("wizard404.com", "www.wizard404.com"):
        if re.fullmatch(r"/mob/\d+/?", url.path):
            return WIZARD404.rstrip("/") + url.path
    return ""


class MobPortrait(HTMLParser):
    def __init__(self, name):
        super().__init__()
        self.name = name_key(name)
        self.url = ""

    def handle_starttag(self, tag, attrs):
        if self.url or tag != "img":
            return
        attributes = dict(attrs)
        if name_key(attributes.get("alt") or "") != self.name:
            return
        src = attributes.get("data-src") or attributes.get("src") or ""
        self.url = trusted_image(src, WIZARD404)


def receive(url, accept):
    request = Request(url, headers={"Accept": accept, "User-Agent": "SpiralBossOverlay/0.6"})
    with urlopen(request, timeout=6) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Portrait response is too large")
    return data


def load_portrait(folder, name, address, source):
    key = hashlib.sha256(f"{name}|{address}|{source}".encode()).hexdigest()
    cache = folder / f"{key}.webp"
    if cache.is_file():
        try:
            with Image.open(cache) as saved:
                return saved.convert("RGBA")
        except OSError:
            pass

    page = mob_page(source)
    portrait = trusted_image(address, WIZARD404 if page else CODEX_SOURCE) if address else ""
    candidates = [portrait] if portrait else []
    url = urlsplit(portrait)
    if url.hostname == "w101helpersite.vercel.app" and url.path.startswith("/img/"):
        candidates.append("https://raw.githubusercontent.com/Ian4448/spiral-boss-codex/main/site" + url.path)
    if not candidates and page:
        parser = MobPortrait(name)
        parser.feed(receive(page, "text/html").decode("utf-8", errors="replace"))
        if parser.url:
            candidates.append(parser.url)
    for candidate in candidates:
        try:
            with Image.open(io.BytesIO(receive(candidate, "image/*"))) as source_image:
                if source_image.width * source_image.height > 5_000_000:
                    continue
                image = source_image.convert("RGBA")
                image.thumbnail((512, 512), Image.Resampling.LANCZOS)
        except (OSError, ValueError):
            continue
        try:
            folder.mkdir(parents=True, exist_ok=True)
            temporary = cache.with_suffix(".tmp")
            image.save(temporary, "WEBP", quality=88)
            temporary.replace(cache)
        except OSError:
            pass
        return image
    return None
