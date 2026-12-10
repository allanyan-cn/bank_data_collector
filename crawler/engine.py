from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from email.message import Message
from email.utils import parsedate_to_datetime
import logging
import re
from time import monotonic, sleep
from urllib.parse import urldefrag, urljoin

from cssselect import SelectorError
from lxml import etree, html
from parsel import Selector
import requests

from .config import SiteRule, url_parts
from .robots import RobotsRules


LOGGER = logging.getLogger(__name__)
REDIRECTS = {301, 302, 303, 307, 308}
RETRYABLE = {408, 429, 500, 502, 503, 504}
MAX_RETRY_WAIT_SECONDS = 60
MAX_HTML_BYTES = 8 * 1024 * 1024
MAX_ROBOTS_BYTES = 512 * 1024
DIGITS = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)"
INTEGER = re.compile(rf"[+-]?{DIGITS}")
NUMBER = re.compile(rf"[+-]?(?:{DIGITS}(?:\.[0-9]*)?|\.[0-9]+)")


def utc_text(instant):
    return instant.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class PageError(Exception):
    def __init__(self, message, fetched_at=None):
        super().__init__(message)
        self.fetched_at = fetched_at


def retry_after(value):
    if not value:
        return None
    value = value.strip()
    if value.isascii() and value.isdigit():
        # Cap very large values while keeping them above the in-batch wait limit.
        return int(value[:10]) if len(value) <= 10 else MAX_RETRY_WAIT_SECONDS + 1
    try:
        limit = parsedate_to_datetime(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if limit.tzinfo is None:
        limit = limit.replace(tzinfo=UTC)
    return max(0, (limit - datetime.now(UTC)).total_seconds())


def body_bytes(response, limit):
    body = bytearray()
    try:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            body.extend(chunk)
            if len(body) > limit:
                raise PageError(f"Response exceeds {limit} bytes")
    except requests.RequestException as error:
        raise PageError(f"Response body could not be read: {error}") from error
    return bytes(body)


class SiteFetcher:
    def __init__(self, session, rule):
        self.session = session
        self.rule = rule
        self.next_request = 0.0
        self.paused = False
        self.robots = {}
        self.session.headers["User-Agent"] = rule.user_agent
        if rule.accept_header is not None:
            self.session.headers["Accept"] = rule.accept_header
        if rule.accept_language is not None:
            self.session.headers["Accept-Language"] = rule.accept_language

    def request(self, url):
        for attempt in range(self.rule.max_retries + 1):
            if self.paused:
                raise PageError("Site rate limited for the remainder of this batch")
            delay = self.next_request - monotonic()
            if delay > 0:
                sleep(delay)
            self.next_request = monotonic() + self.rule.min_interval_seconds
            can_retry = attempt < self.rule.max_retries
            try:
                response = self.session.get(
                    url, timeout=self.rule.timeout_seconds, stream=True, allow_redirects=False
                )
            except requests.RequestException as error:
                if (
                    not can_retry
                    or isinstance(error, requests.exceptions.SSLError)
                    or not isinstance(error, (requests.Timeout, requests.ConnectionError))
                ):
                    raise PageError(f"HTTP request failed: {error}") from error
                self.next_request = max(self.next_request, monotonic() + min(2 ** min(attempt, 5), 30))
                continue

            if response.status_code not in RETRYABLE:
                return response
            delay = retry_after(response.headers.get("Retry-After"))
            if delay is None:
                delay = min(2 ** min(attempt, 5), 30)
            if response.status_code in {429, 503} or can_retry:
                if delay > MAX_RETRY_WAIT_SECONDS:
                    self.paused = True
                else:
                    self.next_request = max(self.next_request, monotonic() + delay)
            if not can_retry or self.paused:
                return response
            response.close()
        raise AssertionError("retry loop did not return")

    def follow(self, url, *, check_robots):
        for _ in range(6):
            if check_robots:
                self.check_access(url)
            response = self.request(url)
            if response.status_code not in REDIRECTS:
                return response
            with response:
                location = response.headers.get("Location")
                if not location:
                    raise PageError("HTTP redirect did not contain a Location header")
                try:
                    url = urldefrag(urljoin(url, location)).url
                    url_parts(url)
                except ValueError as error:
                    raise PageError(f"Invalid redirect URL: {error}") from error
        raise PageError("Too many HTTP redirects")

    def check_access(self, url):
        parts = url_parts(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self.robots:
            try:
                with self.follow(origin + "/robots.txt", check_robots=False) as response:
                    if response.status_code in {404, 410}:
                        policy = RobotsRules("", self.rule.user_agent)
                    elif response.status_code == 200:
                        policy = RobotsRules(
                            body_bytes(response, MAX_ROBOTS_BYTES).decode("utf-8-sig", "replace"),
                            self.rule.user_agent,
                        )
                    else:
                        raise PageError(f"robots.txt could not be checked: HTTP {response.status_code}")
            except PageError as error:
                policy = str(error)
            self.robots[origin] = policy

        policy = self.robots[origin]
        if isinstance(policy, str):
            raise PageError(policy)
        if not policy.allows(url):
            raise PageError("robots.txt disallows this URL")

    def fetch(self, url):
        with self.follow(url, check_robots=True) as response:
            fetched_at = utc_text(datetime.now(UTC))
            if response.status_code != 200:
                raise PageError(f"HTTP {response.status_code}", fetched_at)
            content_type = response.headers.get("Content-Type")
            message = Message()
            if content_type:
                message["Content-Type"] = content_type
                if message.get_content_type() not in {"text/html", "application/xhtml+xml"}:
                    raise PageError(f"Expected HTML, received {message.get_content_type()}", fetched_at)
            try:
                raw = body_bytes(response, MAX_HTML_BYTES)
                if not raw.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<") and not raw.startswith(
                    (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")
                ):
                    raise PageError("Response does not contain markup")
                declared = message.get_content_charset()
                # Detect an HTML declaration first when the server omits the charset.
                parser = html.HTMLParser(encoding=declared, no_network=True)
                document = html.document_fromstring(raw, parser=parser, base_url=response.url)
                if not declared and document.getroottree().docinfo.encoding in {None, "ISO-8859-1"}:
                    try:
                        raw.decode("utf-8-sig")
                    except UnicodeError:
                        pass
                    else:
                        parser = html.HTMLParser(encoding="UTF-8", no_network=True)
                        document = html.document_fromstring(raw, parser=parser, base_url=response.url)
                return Selector(root=document, type="html"), fetched_at
            except (PageError, LookupError, ValueError, etree.LxmlError) as error:
                raise PageError(f"Cannot read HTML: {error}", fetched_at) from error


def values(selector, item):
    if item.selector_type == "xpath":
        matches = selector.xpath(item.selector)
        found = []
        for match in matches:
            value = match.root
            if isinstance(value, etree._Element):
                raise ValueError("XPath must return text, an attribute, or a scalar")
            if isinstance(value, bool):
                value = "true" if value else "false"
            elif isinstance(value, float) and value.is_integer():
                value = int(value)
            found.append(str(value))
        return found

    found = []
    for match in selector.css(item.selector):
        if item.extract == "attribute":
            if not isinstance(match.root, etree._Element):
                raise ValueError("CSS attribute extraction requires an element selector")
            if item.attribute_name in match.attrib:
                found.append(match.attrib[item.attribute_name])
        elif isinstance(match.root, etree._Element):
            found.append(match.xpath("string(.)").get())
        else:
            found.append(str(match.root))
    return found


def convert(raw, data_type):
    value = raw.strip()
    if data_type == "text":
        return value
    if data_type == "date":
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("Expected a date in YYYY-MM-DD format")
        return date.fromisoformat(value).isoformat()
    if data_type == "integer":
        if not INTEGER.fullmatch(value):
            raise ValueError("Expected an integer with optional thousands separators")
        return str(int(value.replace(",", "")))
    percent = data_type == "percent"
    if percent:
        if not value.endswith("%"):
            raise ValueError("Expected a percent sign")
        value = value[:-1].rstrip()
    if not NUMBER.fullmatch(value):
        raise ValueError("Expected a decimal with optional thousands separators")
    number = Decimal(value.replace(",", "") + ("e-2" if percent else ""))
    return format(number, "f")


def extract(selector, item):
    try:
        matched = values(selector, item)
    except (ValueError, SelectorError, etree.LxmlError) as error:
        return None, None, "selector_error", str(error)
    if not matched:
        return None, None, "no_match", "Selector did not match a value"
    if len(matched) > 1:
        return None, None, "multiple_matches", f"Selector matched {len(matched)} values"
    raw = matched[0]
    if not raw.strip():
        return raw, None, "empty_value", "Matched value is empty"
    try:
        normalized = convert(raw, item.data_type)
    except (ValueError, InvalidOperation) as error:
        return raw, None, "conversion_failed", str(error)
    return raw, normalized, "succeeded", None


def crawl_sites(sites: tuple[SiteRule, ...], scheduled_at):
    for site in sites:
        if not site.enabled:
            continue
        by_url = defaultdict(list)
        for page in site.pages:
            if page.items:
                by_url[page.url].append(page)
        with requests.Session() as session:
            fetcher = SiteFetcher(session, site.request)
            for url, pages in by_url.items():
                LOGGER.info("Fetching %s: %s", site.key, url)
                try:
                    selector, fetched_at = fetcher.fetch(url)
                    page_failure = None
                except PageError as error:
                    LOGGER.warning("%s: %s", url, error)
                    selector, fetched_at, page_failure = None, error.fetched_at, str(error)
                for page in pages:
                    for item in page.items:
                        raw, normalized, status, error = (
                            (None, None, "page_failed", page_failure)
                            if page_failure is not None
                            else extract(selector, item)
                        )
                        yield {
                            "scheduled_at": scheduled_at,
                            "fetched_at": fetched_at,
                            "site_key": site.key,
                            "site_name": site.name,
                            "page_name": page.name,
                            "page_url": page.url,
                            "data_item_key": item.key,
                            "data_item_name": item.name,
                            "data_type": item.data_type,
                            "raw_value": raw,
                            "normalized_value": normalized,
                            "rule_site_version_id": site.version_id,
                            "status": status,
                            "error_message": error,
                        }
