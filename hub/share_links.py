"""A cloud's share link made the address its file comes from (stage 63.5) - for the links anyone who has them may
open, with no account: Google Drive, Dropbox, OneDrive, Yandex Disk, each the way the cloud itself gives a shared
file to a program. Any other address is a file's address already.

Pure functions: nothing is asked of any site here - the fetch (hub/fetched.py) goes where they say, by the web
tool's rules. A link is known by its site's name alone, whole: a name that only looks like a cloud's is not one.

- Google Drive: a file's link (`/file/d/<id>/…`, `open?id=`, `uc?id=`) - `uc?export=download&id=<id>`; a large file
  is asked about first («can't scan for viruses… download anyway»): `confirmed` answers that form - Google's own
  only. A document, a sheet, a presentation of Google's has no file of its own: it is asked for as one AFO reads -
  .docx, .csv (the sheet shown), .pdf.
- Dropbox: `dl=1` in place of `dl=0`.
- OneDrive: the shares API by the link itself (`/shares/u!<the link, base64>/root/content`); a SharePoint link -
  `download=1`.
- Yandex Disk: its public API says where the file is (`asks`: the answer is JSON with `href`) - by the link, and by
  the path inside a shared folder.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import SplitResult, parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit

from common.i18n import N_

# the clouds by the names people know them by (the window's words: «страница Google Диска, а не файл»)
CLOUDS = {"google": N_("Google Диск"), "dropbox": N_("Dropbox"), "onedrive": N_("OneDrive"),
          "yandex": N_("Яндекс Диск")}  # fmt: skip
GOOGLE_ID = r"[A-Za-z0-9_-]{10,}"
GOOGLE_FILE = re.compile(rf"^/file/(?:u/\d+/)?d/({GOOGLE_ID})(?:/|$)")
GOOGLE_OWN = re.compile(rf"^/(document|spreadsheets|presentation)/(?:u/\d+/)?d/({GOOGLE_ID})(?:/|$)")
# what a document of Google's own is asked for as: its export's last part
GOOGLE_AS = {"document": "export?format=docx", "spreadsheets": "export?format=csv", "presentation": "export/pdf"}
# where Google's «download anyway» may send the fetch: Google's own - a page names no other site
FORM_HOSTS = frozenset({"drive.usercontent.google.com", "drive.google.com"})
SCHEMES = ("https",)  # and how a cloud's page or answer may send it on at all
YANDEX = re.compile(r"^(disk\.(360\.)?yandex\.[a-z.]{2,6}|yadi\.sk)$")
YANDEX_API = "https://cloud-api.yandex.net/v1/disk/public/resources/download"
ONEDRIVE_API = "https://api.onedrive.com/v1.0/shares/u!{link}/root/content"


@dataclass(frozen=True)
class Link:
    """Where the fetch of a link begins: `url`; `cloud` - whose share link it was (CLOUDS), '' - a plain address;
    `asks` - `url` does not give the file but says where it is (JSON with `href`)."""

    url: str
    cloud: str = ""
    asks: bool = False


def _with(url: str, **params: str) -> str:
    """The address with these query fields, in place of its own of the same names."""
    parts = urlsplit(url)
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in params]
    return urlunsplit(parts._replace(query=urlencode([*kept, *params.items()]), fragment=""))


def _google(url: str, host: str, path: str, query: dict[str, str], fragment: str) -> Link:
    if host == "docs.google.com" and (own := GOOGLE_OWN.match(path)):
        kind, file_id = own.groups()
        made = f"https://docs.google.com/{kind}/d/{file_id}/{GOOGLE_AS[kind]}"
        sheet = query.get("gid") or dict(parse_qsl(fragment)).get("gid", "")
        return Link(made + (f"&gid={quote(sheet, safe='')}" if kind == "spreadsheets" and sheet else ""), "google")
    found = GOOGLE_FILE.match(path)
    file_id = found.group(1) if found else query.get("id", "") if path in ("/open", "/uc") else ""
    if not re.fullmatch(GOOGLE_ID, file_id):
        return Link(url, "google")  # a folder, a page of Drive's: no one file - its page is said as the cloud's
    key = query.get("resourcekey", "")  # an old shared file's: without it Google answers «нет доступа»
    made = f"https://drive.google.com/uc?export=download&id={file_id}"
    return Link(made + (f"&resourcekey={quote(key, safe='')}" if key else ""), "google")


def _yandex(url: str, parts: SplitResult) -> Link:
    """Yandex Disk's public link: `/i/<key>` - a file, `/d/<key>` - a file or a folder, `/d/<key>/<path>` - a file
    inside a shared folder."""
    pieces = parts.path.strip("/").split("/")
    if len(pieces) < 2 or pieces[0] not in ("i", "d"):
        return Link(url, "yandex")
    public = f"{parts.scheme}://{parts.netloc}/{pieces[0]}/{pieces[1]}"
    asked = f"{YANDEX_API}?public_key={quote(public, safe='')}"
    if len(pieces) > 2:
        asked += "&path=" + quote("/" + unquote("/".join(pieces[2:])), safe="")
    return Link(asked, "yandex", asks=True)


def direct(url: str) -> Link:
    """The share link as the address its file comes from; any other address - as it is."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return Link(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    if host in ("drive.google.com", "docs.google.com"):
        return _google(url, host, parts.path, query, parts.fragment)
    if host in ("dropbox.com", "www.dropbox.com"):
        return Link(_with(url, dl="1"), "dropbox")
    if host in ("1drv.ms", "onedrive.live.com") and not parts.path.startswith("/download"):
        link = base64.urlsafe_b64encode(url.encode("utf-8")).decode("ascii").rstrip("=")
        return Link(ONEDRIVE_API.format(link=link), "onedrive")
    if host.endswith(".sharepoint.com"):
        return Link(_with(url, download="1"), "onedrive")
    if YANDEX.fullmatch(host):
        return _yandex(url, parts)
    return Link(url)


class _Form(HTMLParser):
    """Google's «download anyway»: the form's address and its hidden fields; the older page's link with the word."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.action = ""
        self.fields: list[tuple[str, str]] = []
        self.link = ""
        self._inside = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        had = {k: v or "" for k, v in attrs}
        if tag == "form" and had.get("id") == "download-form":
            self.action, self._inside = had.get("action", ""), True
        elif tag == "input" and self._inside and had.get("type") == "hidden" and had.get("name"):
            self.fields.append((had["name"], had.get("value", "")))
        elif tag == "a" and not self.link and "confirm=" in had.get("href", "") and "export=download" in had["href"]:
            self.link = had["href"]

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._inside = False


def confirmed(page: str, url: str) -> str | None:
    """Google Drive asked whether to download a large file all the same (`page`, the answer to `url`): the address
    that says «yes» - the form's own with its hidden fields, or the older page's link. None - the page is no such
    question, or it sends elsewhere than to Google over https: a page does not lead the fetch to a site it names."""
    form = _Form()
    form.feed(page)
    form.close()
    if form.action and form.fields:
        made = _with(urljoin(url, form.action), **dict(form.fields))
    elif form.link:
        made = urljoin(url, form.link)
    else:
        return None
    parts = urlsplit(made)
    return made if parts.scheme in SCHEMES and (parts.hostname or "").lower() in FORM_HOSTS else None


def href_of(answer: bytes) -> str | None:
    """Where the file is, as a cloud's API said it (`Link.asks`): JSON with `href`, an https address; None - it did
    not say."""
    try:
        said = json.loads(answer)
    except ValueError:
        return None
    href = said.get("href") if isinstance(said, dict) else None
    return href if isinstance(href, str) and href.split("://", 1)[0].lower() in SCHEMES else None
