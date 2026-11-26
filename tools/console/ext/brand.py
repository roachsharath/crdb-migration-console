"""Customer polish: branding (customer name, logo, accent colour) and optional trusted-header single sign-on.

Branding
--------
An admin sets it on the "Branding" page (menu: Admin > Branding). Stored in <console home>/x-brand.json.
  GET    /api/x/brand   any signed-in user  -> {"customer", "logo_data_url", "accent", "sso"}   (reports use this too)
  POST   /api/x/brand   admin               body {"customer", "logo_data_url", "accent"}; a key left out keeps its value,
                                            "" clears it
  DELETE /api/x/brand   admin               back to the default look
Logo: PNG, JPEG or SVG, at most 200 KB, sent as a base64 data URL. PNG/JPEG must carry the right magic bytes. SVG is
refused if it has scripts, event-handler attributes (on*), <foreignObject>/<iframe>/<embed>/<object>, DOCTYPE/ENTITY
declarations, javascript: URLs, or references to anything outside the file (href/xlink:href/url()/@import that are
not "#fragment"). Accent: "#rrggbb".

Single sign-on (optional, OFF by default)
-----------------------------------------
For a console behind an authenticating reverse proxy on the SAME host (oauth2-proxy, Cloudflare Access via
cloudflared, an ALB OIDC listener forwarding to a local proxy, ...):

    export MM_CONSOLE_TRUSTED_EMAIL_HEADER=X-Forwarded-Email     # the header your proxy sets to the signed-in email
    python3 tools/console/server.py --host 127.0.0.1 ...         # proxy -> http://127.0.0.1:<port>

A request that arrives from 127.0.0.1/::1 carrying that header is treated as signed in as that email; no password and
no session cookie are involved. The first visit creates a user record (role "user", random unusable password). In
sandbox mode only emails matching the allowed domain (MM_CONSOLE_EMAIL_RE, default @cockroachlabs.com) are accepted,
and the new user's sandbox database and lab schema are created in the background as at sign-up.

The header is NEVER trusted when the variable is unset, or when the TCP peer is not loopback (so a LAN or CloudFront
client cannot send it). Requirements on your side:
  * the proxy must be the only way to reach the console port (bind the console to 127.0.0.1) and must REPLACE or strip
    any copy of the header the browser sends (oauth2-proxy and Cloudflare Access do);
  * anyone with a shell or SSH tunnel on the host can send the header; that is the same trust as reading users.json;
  * the console must be set up first (an admin created via the normal first-run page); SSO never creates the first user;
  * "Sign out" is hidden for SSO users: sign out at the proxy.
The hook is a few marked lines in server.py H.user(); removing this file disables SSO even if the variable is set.
"""
import base64
import binascii
import os
import re
import secrets
import sys
import threading
import time
import xml.etree.ElementTree as ET

SRV = None
FILE = "x-brand.json"
MAX_LOGO = 200 * 1024
ACCENT_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DATA_RE = re.compile(r"^data:(image/png|image/jpeg|image/svg\+xml);base64,([A-Za-z0-9+/=\s]+)$")
EMAIL_RE = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")
SVG_BAD_TAGS = {"script", "foreignobject", "iframe", "embed", "object", "audio", "video", "handler", "listener"}
DEFAULT = {"customer": "", "logo_data_url": "", "accent": ""}


def init(srv):
    global SRV
    SRV = srv
    srv.SSO_USER = sso_user


# ------------------------------------------------------------------ branding
def load():
    b = dict(DEFAULT)
    b.update({k: v for k, v in SRV.jload(FILE, {}).items() if k in DEFAULT})
    return b


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def check_svg(raw):
    try:
        txt = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("the SVG isn't UTF-8 text")
    low = txt.lower()
    for bad, why in (("<!doctype", "a DOCTYPE"), ("<!entity", "an ENTITY declaration"), ("javascript:", "a javascript: URL"),
                     ("@import", "an @import"), ("<script", "a script")):
        if bad in low:
            raise ValueError(f"the SVG has {why}; export it without scripts or use a PNG")
    if re.search(r"<\?(?!xml[\s?])", low):
        raise ValueError("the SVG has a processing instruction; use a PNG")
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, ValueError) as e:
        raise ValueError(f"the SVG isn't valid XML ({e})")
    if _local(root.tag) != "svg":
        raise ValueError("that file isn't an SVG image")
    for el in root.iter():
        tag = _local(el.tag)
        if tag in SVG_BAD_TAGS:
            raise ValueError(f"the SVG has a <{tag}> element; use a PNG")
        for k, v in el.attrib.items():
            name = _local(k)
            if name.startswith("on"):
                raise ValueError(f"the SVG has an event handler ({name}); use a PNG")
            if name in ("href", "src") and not v.strip().startswith("#"):
                raise ValueError("the SVG links to another file or image; use a PNG")
            if tag in ("set", "animate") and name == "attributename" and _local(v.strip()) in ("href", "src"):
                raise ValueError("the SVG animates a link; use a PNG")
            if re.search(r"url\(\s*['\"]?\s*(?!#)", v, re.I):
                raise ValueError("the SVG refers to an external resource in url(); use a PNG")
        if tag == "style" and re.search(r"url\(\s*['\"]?\s*(?!#)", el.text or "", re.I):
            raise ValueError("the SVG's stylesheet refers to an external resource; use a PNG")


def check_logo(url):
    if not url:
        return ""
    if not isinstance(url, str) or len(url) > MAX_LOGO * 4 // 3 + 200:
        raise ValueError("logo too large: 200 KB at most")
    m = DATA_RE.match(url)
    if not m:
        raise ValueError("logo must be a PNG, JPEG or SVG image")
    try:
        raw = base64.b64decode(re.sub(r"\s", "", m.group(2)), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("logo data isn't valid base64")
    if len(raw) > MAX_LOGO:
        raise ValueError(f"logo too large ({len(raw) // 1024} KB): 200 KB at most")
    if not raw:
        raise ValueError("the logo file is empty")
    mime = m.group(1)
    if mime == "image/png" and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("that file isn't a PNG image")
    if mime == "image/jpeg" and not raw.startswith(b"\xff\xd8\xff"):
        raise ValueError("that file isn't a JPEG image")
    if mime == "image/svg+xml":
        check_svg(raw)
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


def get_brand(h, user, m, q):
    return 200, dict(load(), sso=bool(getattr(h, "_mm_sso", False)))


def set_brand(h, user, m, q):
    if not SRV.is_admin(user):
        return 403, {"error": "branding is for the console admin"}
    b = h.body()
    cur = load()
    if "customer" in b:
        name = re.sub(r"[\x00-\x1f\x7f<>]", "", str(b.get("customer") or "")).strip()
        if len(name) > 60:
            raise ValueError("customer name: 60 characters at most")
        cur["customer"] = name
    if "accent" in b:
        acc = (b.get("accent") or "").strip()
        if acc and not ACCENT_RE.match(acc):
            raise ValueError("accent colour must look like #6933ff")
        cur["accent"] = acc.lower()
    if "logo_data_url" in b:
        cur["logo_data_url"] = check_logo(b.get("logo_data_url"))
    cur["updated"] = time.time()
    cur["updated_by"] = user
    SRV.jsave(FILE, cur)
    return 200, load()


def reset_brand(h, user, m, q):
    if not SRV.is_admin(user):
        return 403, {"error": "branding is for the console admin"}
    p = os.path.join(SRV.HOME, FILE)
    if os.path.exists(p):
        os.remove(p)
    return 200, load()


# ------------------------------------------------------------------ trusted-header SSO (called from server.py H.user)
def sso_user(h, value):
    """Return the user name for a trusted SSO header value, creating the record on first visit, or None."""
    if not os.environ.get("MM_CONSOLE_TRUSTED_EMAIL_HEADER") or h.client_address[0] not in ("127.0.0.1", "::1"):
        return None   # belt and braces: server.py already checked both
    email = (value or "").strip().lower()
    if email.startswith("accounts.google.com:"):   # some proxies (e.g. IAP) prefix the issuer
        email = email.split(":", 1)[1]
    if not EMAIL_RE.match(email) or len(email) > 120:
        return None
    if SRV.SANDBOX and not SRV.ALLOWED_EMAIL.match(email):
        return None
    users = SRV.jload("users.json", {})
    if email not in users:
        if not users:
            return None   # first run: the admin is created on the setup page, never via SSO

        def add(us):
            if email in us:
                return False
            slug = base = re.sub(r"[^a-z0-9]+", "-", email.split("@")[0]).strip("-")[:20] or "user"
            taken = {u.get("slug") for u in us.values()}
            i = 2
            while slug in taken:
                slug = f"{base[:17]}-{i}"
                i += 1
            us[email] = {"pw": SRV.hash_pw(secrets.token_urlsafe(32)), "created": time.time(), "role": "user",
                         "slug": slug, "name": email, "sso": True}
            return True
        if SRV.jupdate("users.json", {}, add) and SRV.SANDBOX:
            def provision():
                try:
                    SRV.ensure_sandbox_db(email)
                    SRV.create_lab_schema(email)
                except Exception as e:   # the user can retry the lab schema from the dashboard
                    print(f"sso: provisioning {email} failed: {e}", file=sys.stderr)
            threading.Thread(target=provision, daemon=True).start()
    h._mm_sso = True
    return email


ROUTES = [
    ("GET", r"^/api/x/brand$", get_brand),
    ("POST", r"^/api/x/brand$", set_brand),
    ("DELETE", r"^/api/x/brand$", reset_brand),
]
