"""Only network boundary. No system proxy, cookies, automatic retries or browser fallback."""

import hashlib
import http.client
import ipaddress
import os
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

UA = "ProductLens/0.1 (local product research; India)"
MAX_BYTES = 6 * 1024 * 1024
CHALLENGE = re.compile(
    rb"anomaly-modal|id=[\"']challenge-form|<title[^>]*>\s*(?:just a moment|access denied|robot check|captcha|attention required)"
    rb"|verify (?:that )?you are (?:a )?human|please complete the security check|enter the characters you see below"
    rb"|unusual traffic from your computer|<form[^>]+(?:captcha|challenge-platform)", re.I,
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Denied(ValueError):
    pass


def public_ip(raw):
    ip = ipaddress.ip_address(raw)
    if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or
            ip.is_link_local or ip.is_unspecified or getattr(ip, "ipv4_mapped", None) or
            getattr(ip, "sixtofour", None) or getattr(ip, "teredo", None) or
            ip in ipaddress.ip_network("64:ff9b::/96") or
            ip in ipaddress.ip_network("168.63.129.16/32")):
        raise Denied("Non-public or special-use destination")
    return ip


def normalize(url):
    if len(url) > 3000 or re.search(r"[\x00-\x20\x7f\\]", url):
        raise Denied("Unsafe or oversized URL")
    u = urlsplit(url)
    if u.scheme not in ("https", "http") or not u.hostname or "@" in u.netloc or "%" in u.netloc:
        raise Denied("Only public HTTP(S) URLs without credentials are allowed")
    if u.port is not None and u.port != (443 if u.scheme == "https" else 80):
        raise Denied("Nonstandard port")
    host = u.hostname.encode("idna").decode("ascii").lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if ("." not in host or not re.fullmatch(r"[a-z0-9.\-]+", host)
                or host.endswith((".localhost", ".local", ".internal", ".home.arpa", ".onion"))
                or host.replace(".", "").isdigit()):
            raise Denied("Invalid public hostname")
    else:
        host = str(public_ip(host))
        if ":" in host:
            host = f"[{host}]"
    path = quote(u.path or "/", safe="/%:~!$&'()*+,;=@-._")
    query = quote(u.query, safe="/%:~!$&'()*+,;=@-._?")
    return urlunsplit((u.scheme, host, path, query, ""))


def resolve(host, port):
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    if not answers:
        raise OSError("Empty DNS answer")
    for family, _, _, _, addr in answers:
        if family not in (socket.AF_INET, socket.AF_INET6):
            raise Denied("Unexpected address family")
        public_ip(addr[0])
    return sorted(answers, key=lambda a: a[0] != socket.AF_INET)[0]


def dial(answer, timeout):
    family, kind, protocol, _, addr = answer
    sock = socket.socket(family, kind, protocol)
    try:
        sock.settimeout(timeout)
        sock.connect(addr)
        if sock.getpeername()[0] != addr[0]:
            raise Denied("Peer does not match validated address")
        return sock
    except Exception:
        sock.close()
        raise


@dataclass
class Page:
    url: str
    final_url: str
    status: str = "error"
    http: int | None = None
    detail: str = ""
    at: str = field(default_factory=now)
    redirects: list[str] = field(default_factory=list)
    sha256: str = ""
    content_type: str = ""
    body: bytes = field(default=b"", repr=False)

    def metadata(self):
        return {k: v for k, v in vars(self).items() if k != "body"}


def rules_allow(body, path):
    groups, agents, rules = [], [], []
    for line in body.decode("utf-8-sig", "replace").splitlines():
        key, _, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
        elif key in ("allow", "disallow", "crawl-delay"):
            rules.append((key, value))
    groups.append((agents, rules))
    specific = any("productlens" in a for a, _ in groups)
    choices, delay = [(0, True)], 0.0
    for names, entries in groups:
        if ("productlens" if specific else "*") not in names:
            continue
        for key, rule in entries:
            if not rule:
                continue
            if key == "crawl-delay":
                if re.fullmatch(r"\d+(?:\.\d+)?", rule):
                    delay = max(delay, float(rule))
                continue
            # Sequential matching avoids unbounded regex backtracking on remote text.
            pieces = unquote(rule.removesuffix("$")).split("*")
            target = unquote(path)
            if not target.startswith(pieces[0]):
                continue
            pos = len(pieces[0])
            for part in pieces[1:]:
                idx = target.find(part, pos)
                if idx < 0:
                    break
                pos = idx + len(part)
            else:
                if not rule.endswith("$") or pos == len(target) or (
                    len(pieces) > 1 and target.endswith(pieces[-1]) and len(target) >= pos
                ):
                    choices.append((len(rule.replace("*", "").rstrip("$")), key == "allow"))
    return max(choices)[1], delay


class Transport:
    def __init__(self):
        self.lock = threading.Lock()
        self.next_time = {}
        self.robots = {}
        self.context = ssl.create_default_context()

    def throttle(self, host, delay):
        with self.lock:
            current = time.monotonic()
            gap = self.next_time.get(host, 0) - current
            if gap > 8 or delay > 8:
                raise Denied("Rate limit or crawl delay. Try later")
            self.next_time[host] = max(self.next_time.get(host, 0), current) + max(delay, 1.1)
        if gap > 0:
            time.sleep(gap)

    def cooldown(self, host, retry_after=""):
        seconds = 300
        if retry_after:
            try:
                seconds = max(seconds, int(retry_after) if retry_after.isdecimal() else
                              parsedate_to_datetime(retry_after).timestamp() - time.time())
            except (ValueError, TypeError, OverflowError, OSError):
                pass
        with self.lock:
            self.next_time[host] = max(self.next_time.get(host, 0), time.monotonic() + seconds)

    def policy(self, url):
        u = urlsplit(url)
        root = f"{u.scheme}://{u.netloc}"
        expires, page = self.robots.get(root, (0, None))
        if expires < time.monotonic():
            page = self.get(root + "/robots.txt", mode="robots", limit=512_000)
            with self.lock:
                if len(self.robots) >= 256:
                    self.robots.clear()
                self.robots[root] = (time.monotonic() + (900 if page.status == "ok" else 120), page)
        if page.http in (404, 410):
            return 0
        if page.status != "ok" or "html" in page.content_type:
            raise Denied(f"robots.txt unavailable ({page.http or page.detail})")
        allowed, delay = rules_allow(page.body, u.path + ("?" + u.query if u.query else ""))
        if not allowed:
            raise Denied("Disallowed by robots.txt")
        return delay

    def get(self, url, *, mode="web", limit=MAX_BYTES, delay=0):
        page = Page(url, url)
        try:
            # A loopback SearXNG is an explicit operator-only endpoint. No user URL,
            # redirect, hostname or arbitrary path can use this exception.
            configured = os.getenv("SEARXNG_URL", "").rstrip("/")
            local_search = (mode == "searx" and
                            re.fullmatch(r"http://127\.0\.0\.1:[1-9]\d{0,4}", configured)
                            and url.startswith(configured + "/search?"))
            current = url if local_search else normalize(url)
            for hop in range(5):
                page.final_url, page.http = current, None
                u = urlsplit(current)
                https = u.scheme == "https"
                port = u.port or (443 if https else 80)
                answer = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", port)) if local_search else resolve(u.hostname, port)
                wait = self.policy(current) if mode == "web" else 0
                self.throttle(u.hostname, max(delay, wait))
                conn = (http.client.HTTPSConnection(u.hostname, timeout=9, context=self.context)
                        if https else http.client.HTTPConnection(u.hostname, timeout=9))
                # Keep hostname for Host, SNI and certificate verification. Never resolve twice on connect.
                conn._create_connection = lambda *args: dial(answer, 9)
                deadline = time.monotonic() + 20
                try:
                    target = u.path + ("?" + u.query if u.query else "")
                    conn.request("GET", target, headers={"User-Agent": UA, "Accept-Encoding": "identity",
                                                        "Accept": "*/*", "Connection": "close"})
                    with conn.getresponse() as resp:
                        page.at = now()
                        page.http = resp.status
                        page.content_type = resp.getheader("Content-Type", "").lower()[:180]
                        if resp.status in (301, 302, 303, 307, 308):
                            if mode == "searx":
                                raise Denied("Search endpoint redirect refused")
                            loc = resp.getheader("Location")
                            if not loc or hop == 4:
                                raise Denied("Invalid or excessive redirects")
                            dest = normalize(urljoin(current, loc))
                            if https and not dest.startswith("https://"):
                                raise Denied("HTTPS downgrade")
                            if mode == "api" and urlsplit(dest).hostname != u.hostname:
                                raise Denied("Cross-host API redirect")
                            if dest in page.redirects or dest == current:
                                raise Denied("Redirect loop")
                            page.redirects.append(dest)
                            current = dest
                            continue
                        if resp.status in (401, 403, 407, 429, 451, 202):
                            self.cooldown(u.hostname, resp.getheader("Retry-After", ""))
                            raise Denied(f"Access restricted or pending (HTTP {resp.status})")
                        if resp.status != 200:
                            if resp.status == 503:
                                self.cooldown(u.hostname, resp.getheader("Retry-After", ""))
                            page.status = "not_found" if resp.status in (404, 410) else "error"
                            page.detail = f"HTTP {resp.status}"
                            return page
                        if resp.getheader("Content-Encoding", "identity").lower() != "identity":
                            raise Denied("Unexpected content encoding")
                        if int(resp.getheader("Content-Length", "0")) > limit:
                            raise Denied("Response too large")
                        buf = bytearray()
                        while len(buf) <= limit:
                            if time.monotonic() > deadline:
                                raise TimeoutError("Read deadline")
                            chunk = resp.read1(min(65536, limit + 1 - len(buf)))
                            if not chunk:
                                break
                            buf.extend(chunk)
                        if len(buf) > limit:
                            raise Denied("Response too large")
                        if resp.length:
                            raise OSError("Truncated body")
                        if CHALLENGE.search(buf):
                            self.cooldown(u.hostname)
                            raise Denied("Challenge or CAPTCHA")
                        page.body = bytes(buf)
                        page.sha256 = hashlib.sha256(buf).hexdigest()
                        page.status = "ok"
                        return page
                finally:
                    conn.close()
        except Denied as exc:
            page.status, page.detail = "blocked", str(exc)
        except (ValueError, OSError, http.client.HTTPException, UnicodeError, OverflowError) as exc:
            page.detail = f"{type(exc).__name__}: {str(exc)[:180]}"
        return page


transport = Transport()
