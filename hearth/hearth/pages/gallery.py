"""Gallery: photos you upload, shown on the Tonight page.

 Uploads only — the SD card is never read. It holds
~32,000 images across its year folders, every one of them would 404 the moment
the card is unplugged, and a gallery that large needs an index this app does not
want. You pick what goes in; the app only ever shows what you put there.

Storage is the directory Reflex already serves at /_upload, repointed at the
repo's gallery/ in rxconfig.py. No table: with a cap of 100 the directory *is*
the index, and a table would be a second copy that could disagree with it.

Up to ten of them sit on a turning wheel on Tonight; a click on a photo in
the gallery puts it on the wheel or takes it off. Which ten is wheel.json beside
the photos: still no table.

gallery/ is gitignored and copied nightly by backup_db.sh, which never deletes
from its copy — so a photo removed here is still recoverable from backups/gallery/
if it survived one night.
"""
from __future__ import annotations

import asyncio
import json
import math
import pathlib
import re

import reflex as rx
from PIL import Image, ImageOps
from starlette.responses import PlainTextResponse

from ..core.ui import notice_toast

MAX_PHOTOS = 100
WHEEL_MAX = 10
WHEEL_FILE = "wheel.json"          # not an image, so never listed as a photo
MAX_BYTES = 50_000_000             # one upload; phone photos are 3-18 MB
MAX_REQUEST = 1_000_000_000        # one Upload click, every photo together (~50 phone photos)
UPLOAD_ID = "gallery_upload"          # rx.upload ids must be literals, not state
THUMBS = "thumbs"                     # a sub-directory, so it is never listed as a photo
THUMB_PX = 480
# No HEIC: Pillow cannot open it without a plugin, and only Safari can display it.
ACCEPT = {"image/jpeg": [".jpg", ".jpeg"], "image/png": [".png"],
          "image/webp": [".webp"], "image/gif": [".gif"]}
EXTS = {e for exts in ACCEPT.values() for e in exts}

# Pillow refuses images over ~179 MP as a decompression-bomb guard, and warns past
# 89 MP. One of the first five photos is 108 MP, and 200 MP phone cameras exist.
# Uploads come only from the two of you over the tailnet, so the guard protects
# against nobody here; lifted to a ceiling well above any real camera.
Image.MAX_IMAGE_PIXELS = 400_000_000


def capped_uploads(app):
    """Refuse an upload over MAX_REQUEST before Starlette spools it to disk: the
    per-photo MAX_BYTES check runs only once the whole body is stored. A body
    without a Content-Length (a proxy may forward it chunked) is counted while
    it is read, and cut off at the limit."""
    async def guarded(scope, receive, send):
        if not (scope["type"] == "http" and scope["method"] == "POST"
                and scope["path"].startswith("/_upload")):
            return await app(scope, receive, send)
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None:
            if not length.decode("latin-1").isdecimal():
                return await PlainTextResponse("bad Content-Length", 400)(scope, receive, send)
            if int(length) > MAX_REQUEST:
                return await PlainTextResponse("upload too large", 413)(scope, receive, send)
            return await app(scope, receive, send)   # the server reads no more than it says
        read, refused = 0, False

        async def counted():
            nonlocal read, refused
            message = await receive()
            if message["type"] == "http.request" and not refused:
                read += len(message.get("body", b""))
                if read > MAX_REQUEST:
                    refused = True
                    await PlainTextResponse("upload too large", 413)(scope, receive, send)
                    return {"type": "http.disconnect"}   # the handler stops reading
            return message

        async def unless_refused(message):
            if not refused:                              # the 413 has been sent already
                await send(message)

        await app(scope, counted, unless_refused)
    return guarded


def _dir() -> pathlib.Path:
    d = rx.get_upload_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _photos() -> list[pathlib.Path]:
    """Newest first. Top level only, so thumbs/ is not a photo."""
    return sorted((p for p in _dir().iterdir()
                   if p.is_file() and p.suffix.lower() in EXTS),
                  key=lambda p: p.stat().st_mtime, reverse=True)


def _thumb(p: pathlib.Path) -> str:
    """Upload-relative path of a 480px thumbnail, made the first time it is needed.

    A phone photo is 3-18 MB; one of the first five was 18. At the cap that is
    hundreds of MB on a page that is mostly opened on a phone over the tailnet.
    Named after the whole filename, so a.jpg and a.png cannot share a thumbnail.
    """
    t = p.parent / THUMBS / f"{p.name}.jpg"
    if not t.exists() or t.stat().st_mtime < p.stat().st_mtime:
        t.parent.mkdir(exist_ok=True)
        with Image.open(p) as im:
            # JPEG only: decode at a reduced scale instead of expanding all 108 MP
            # (~324 MB) to throw most of it away. A no-op for other formats.
            im.draft("RGB", (THUMB_PX * 2, THUMB_PX * 2))
            im = ImageOps.exif_transpose(im)   # phones store rotation in EXIF
            im.thumbnail((THUMB_PX, THUMB_PX))
            im.convert("RGB").save(t, "JPEG", quality=82)
    return f"{THUMBS}/{t.name}"


def _listing() -> list[dict[str, str]]:
    out = []
    for p in _photos():
        try:
            thumb = _thumb(p)
        except Exception:          # unreadable image: show the original, not a hole
            thumb = p.name
        out.append({"name": p.name, "thumb": thumb})
    return out


def _wheel_read() -> list[str]:
    try:
        names = json.loads((_dir() / WHEEL_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []


def _wheel_write(names: list[str]) -> None:
    (_dir() / WHEEL_FILE).write_text(json.dumps(names), encoding="utf-8")


def wheel_k(n: int) -> float:
    """Ring radius in half slide widths: 1/tan(pi/n) closes n slides edge to
    edge. Floored at 1.2, or two and three slides would sit inside each other."""
    return max(1 / math.tan(math.pi / n), 1.2) if n > 1 else 0.0


def _safe_name(raw: str) -> str:
    """The uploaded name, stripped of any directory part, never overwriting."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "_",
                  pathlib.Path(raw or "photo").name).lstrip(".") or "photo"
    stem, suffix = pathlib.Path(base).stem, pathlib.Path(base).suffix
    p, n = _dir() / base, 1
    while p.exists():
        p, n = _dir() / f"{stem}-{n}{suffix}", n + 1
    return p.name


class GalleryState(rx.State):
    photos: list[dict[str, str]] = []     # {"name": ..., "thumb": ...}
    notice: str = ""
    wheel: list[str] = []                 # photo names, in the order picked
    turn: int = 0                         # slots turned; unbounded, so it never spins back

    @rx.var
    def slides(self) -> list[dict[str, str]]:
        thumbs = {p["name"]: p["thumb"] for p in self.photos}
        n = len(self.wheel)
        return [{"name": w, "thumb": thumbs.get(w, w), "angle": f"{i * 360 / n:g}deg"}
                for i, w in enumerate(self.wheel)]

    @rx.var
    def ring_k(self) -> str:
        return f"{wheel_k(len(self.wheel)):.4f}"

    @rx.var
    def ring_turn(self) -> str:
        n = len(self.wheel)
        return f"{-self.turn * 360 / n:g}deg" if n else "0deg"

    @rx.var
    def wheel_label(self) -> str:
        return f"{len(self.wheel)} of {WHEEL_MAX} on the wheel"

    @rx.var
    def count(self) -> int:
        return len(self.photos)

    @rx.var
    def full(self) -> bool:
        return len(self.photos) >= MAX_PHOTOS

    @rx.var
    def count_label(self) -> str:
        return f"{len(self.photos)} of {MAX_PHOTOS}"

    async def _refresh(self):
        # Thumbnails decode whole photos: in a thread, so the one backend
        # worker keeps serving the other pages meanwhile.
        self.photos = await asyncio.to_thread(_listing)
        names = {p["name"] for p in self.photos}
        self.wheel = [w for w in _wheel_read() if w in names]

    @rx.event
    async def load(self):
        await self._refresh()
        if self.full:
            self.notice = (f"The gallery is full — {MAX_PHOTOS} photos. "
                           "Delete some to make room for new ones.")

    @rx.event
    async def upload(self, files: list[rx.UploadFile]):
        room = MAX_PHOTOS - len(_photos())
        saved = skipped_full = skipped_type = 0
        skipped_big = 0
        for f in files:
            # The type check runs on the name we would save: "..jpg" becomes
            # "jpg", which _photos() never lists, so it slipped past the cap.
            name = _safe_name(f.name)
            if pathlib.Path(name).suffix.lower() not in EXTS:
                skipped_type += 1
                continue
            if saved >= room:
                skipped_full += 1
                continue
            data = await f.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                skipped_big += 1
                continue
            try:
                with open(_dir() / name, "xb") as out:    # never over a photo saved meanwhile
                    out.write(data)
            except FileExistsError:
                with open(_dir() / _safe_name(f.name), "xb") as out:
                    out.write(data)
            saved += 1
        await self._refresh()
        parts = [f"added {saved} photo{'s' * (saved != 1)}"]
        if skipped_type:
            parts.append(f"{skipped_type} not a JPEG, PNG, WebP or GIF")
        if skipped_big:
            parts.append(f"{skipped_big} too large (over {MAX_BYTES // 1_000_000} MB)")
        if skipped_full:
            parts.append(f"{skipped_full} left out — the gallery holds {MAX_PHOTOS}. "
                         "Delete some to make room")
        elif self.full:
            parts.append(f"that fills it: {MAX_PHOTOS} of {MAX_PHOTOS}")
        self.notice = "; ".join(parts)
        return rx.clear_selected_files(UPLOAD_ID)

    @rx.event
    async def delete(self, name: str):
        d = _dir().resolve()
        p = (d / name).resolve()
        if p.parent != d or not p.is_file():   # never anything outside gallery/
            return
        p.unlink()
        (d / THUMBS / f"{p.name}.jpg").unlink(missing_ok=True)
        if p.name in _wheel_read():
            _wheel_write([w for w in _wheel_read() if w != p.name])
        await self._refresh()
        self.notice = f"deleted {name}"


    @rx.event
    def toggle_wheel(self, name: str):
        if name in self.wheel:
            self.wheel = [w for w in self.wheel if w != name]
        elif len(self.wheel) >= WHEEL_MAX:
            self.notice = f"The wheel holds {WHEEL_MAX}. Take one off first."
            return
        elif name in {p["name"] for p in self.photos}:
            self.wheel = self.wheel + [name]
        else:
            return
        _wheel_write(self.wheel)
        self.turn = 0                     # the angles all moved with the count

    @rx.event
    def spin(self, by: int):
        self.turn += by


def _slide(p: rx.Var) -> rx.Component:
    """One photo on the ring; its angle is a custom property, see hearth.css."""
    return rx.link(
        rx.image(src=rx.get_upload_url(p["thumb"]), alt=p["name"], class_name="wheel-photo"),
        href=rx.get_upload_url(p["name"]), is_external=True,
        class_name="wheel-slide", style={"--angle": p["angle"]},
    )


def wheel() -> rx.Component:
    """The ring of picked photos, for Tonight. Nothing at all while it is empty:
    the gallery underneath says how to fill it."""
    return rx.cond(
        GalleryState.wheel.length() > 0,
        rx.vstack(
            rx.box(
                rx.box(rx.foreach(GalleryState.slides, _slide), class_name="wheel-ring",
                       style={"--k": GalleryState.ring_k, "--turn": GalleryState.ring_turn}),
                class_name="wheel-stage", role="region", aria_label="Photo wheel",
            ),
            rx.hstack(
                rx.icon_button(rx.icon("chevron-left", size=18), size="2", variant="soft",
                               aria_label="Turn the wheel left",
                               on_click=GalleryState.spin(-1)),
                rx.icon_button(rx.icon("chevron-right", size=18), size="2", variant="soft",
                               aria_label="Turn the wheel right",
                               on_click=GalleryState.spin(1)),
                spacing="3", justify="center", width="100%",
            ),
            spacing="2", width="100%",
        ),
        rx.fragment(),
    )


def _tile(p: rx.Var) -> rx.Component:
    on = GalleryState.wheel.contains(p["name"])
    return rx.box(
        # A click puts the photo on the wheel or takes it off; the original
        # opens from the wheel.
        rx.el.button(
            rx.image(src=rx.get_upload_url(p["thumb"]), alt=p["name"],
                     loading="lazy", class_name="gallery-thumb"),
            type="button", on_click=GalleryState.toggle_wheel(p["name"]),
            class_name="gallery-pick",
            title=rx.cond(on, "Take off the wheel", "Put on the wheel"),
            custom_attrs={"aria-pressed": on},
        ),
        rx.cond(on, rx.badge("on the wheel", size="1", class_name="gallery-on"),
                rx.fragment()),
        rx.icon_button(rx.icon("x", size=12), size="1", variant="soft",
                       color_scheme="red", class_name="gallery-del",
                       aria_label="Delete photo",
                       on_click=GalleryState.delete(p["name"])),
        class_name=rx.cond(on, "gallery-tile picked", "gallery-tile"),
    )


def section() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.heading("Gallery", size="5", as_="h2", class_name="block-head"),
            rx.spacer(),
            rx.text(GalleryState.wheel_label + " · " + GalleryState.count_label + " photos",
                    size="1", class_name="gallery-count"),
            width="100%", align="end",
        ),
        rx.text(f"Tap a photo to put it on the wheel above Tonight's cards, up to {WHEEL_MAX}.",
                size="1", class_name="gallery-count"),
        rx.cond(
            GalleryState.full,
            rx.callout(f"The gallery is full — {MAX_PHOTOS} photos. Delete some "
                       "before adding more.", icon="triangle_alert",
                       color_scheme="orange", size="1", width="100%"),
            rx.vstack(
                # The trigger sits outside the dropzone: a click inside it opens
                # the file picker, so a button in there would do both.
                rx.upload(
                    rx.text("Drop photos here, or click to choose", size="1"),
                    id=UPLOAD_ID, accept=ACCEPT, multiple=True,
                    max_files=MAX_PHOTOS, class_name="gallery-drop", width="100%",
                ),
                rx.hstack(
                    rx.foreach(rx.selected_files(UPLOAD_ID),
                               lambda f: rx.text(f, size="1", class_name="gallery-count")),
                    wrap="wrap", spacing="2",
                ),
                rx.button("Upload", size="1",
                          on_click=GalleryState.upload(
                              rx.upload_files(upload_id=UPLOAD_ID))),
                spacing="2", width="100%", align="start",
            ),
        ),
        rx.cond(
            GalleryState.count > 0,
            rx.grid(rx.foreach(GalleryState.photos, _tile),
                    columns=rx.breakpoints(initial="2", sm="3", lg="5"),
                    spacing="2", width="100%"),
            rx.text("No photos yet.", size="1", class_name="gallery-count"),
        ),
        notice_toast(GalleryState.notice),
        spacing="3", width="100%", align="start",
    )
