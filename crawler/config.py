from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import re
from urllib.parse import urlsplit

import yaml


class ConfigError(ValueError):
    """A YAML rule cannot be used by the crawler."""


class UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise ConfigError(f"invalid or duplicate YAML key {key!r} at line {key_node.start_mark.line + 1}")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


@dataclass(frozen=True)
class RequestRule:
    user_agent: str
    accept_header: str | None
    accept_language: str | None
    timeout_seconds: int
    min_interval_seconds: float
    max_retries: int


@dataclass(frozen=True)
class ItemRule:
    key: str
    name: str
    selector_type: str
    selector: str
    data_type: str
    extract: str | None
    attribute_name: str | None


@dataclass(frozen=True)
class PageRule:
    key: str
    name: str
    url: str
    items: tuple[ItemRule, ...]


@dataclass(frozen=True)
class SiteRule:
    key: str
    name: str
    enabled: bool
    version_id: int | None
    request: RequestRule
    pages: tuple[PageRule, ...]


def mapping(value, fields):
    if not isinstance(value, dict):
        raise ConfigError("expected a mapping")
    unknown = value.keys() - set(fields.split())
    if unknown:
        raise ConfigError(f"unknown fields: {', '.join(sorted(unknown))}")
    return value


def text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field} must be a non-empty string")
    return value.strip()


def key(value, field):
    value = text(value, field)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", value):
        raise ConfigError(f"invalid {field}: {value!r}")
    return value


def integer(value, field, minimum):
    if type(value) is not int or value < minimum:
        raise ConfigError(f"{field} must be an integer >= {minimum}")
    return value


def url_parts(url):
    if any(char.isspace() or ord(char) < 32 for char in url):
        raise ValueError("URL contains whitespace or a control character")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        raise ValueError("expected an absolute HTTP or HTTPS URL without credentials")
    _ = parts.port  # Accessing port also validates its syntax and range.
    return parts


def header(value, field):
    if value is None:
        return None
    value = text(value, field)
    if any(ord(char) < 32 or ord(char) > 126 for char in value):
        raise ConfigError(f"{field} must contain only printable ASCII characters")
    return value


def request_rule(value):
    value = mapping(value, "user_agent accept_header accept_language timeout_seconds min_interval_seconds max_retries")
    interval = value.get("min_interval_seconds", 2)
    if type(interval) not in (int, float) or not 0 <= interval or not isfinite(interval):
        raise ConfigError("min_interval_seconds must be a finite non-negative number")
    return RequestRule(
        user_agent=header(value.get("user_agent", "BankPublicInfoCollector/1.0"), "user_agent")
        or "BankPublicInfoCollector/1.0",
        accept_header=header(value.get("accept_header"), "accept_header"),
        accept_language=header(value.get("accept_language"), "accept_language"),
        timeout_seconds=integer(value.get("timeout_seconds", 10), "timeout_seconds", 1),
        min_interval_seconds=float(interval),
        max_retries=integer(value.get("max_retries", 1), "max_retries", 0),
    )


def read_items(value, factory, field):
    if not isinstance(value, list):
        raise ConfigError(f"{field} must be a list")
    seen = set()
    result = []
    for index, entry in enumerate(value, start=1):
        try:
            rule = factory(entry)
            if rule.key in seen:
                raise ConfigError(f"duplicate key: {rule.key!r}")
        except (ValueError, OverflowError) as error:
            raise ConfigError(f"{field}[{index}]: {error}") from error
        seen.add(rule.key)
        result.append(rule)
    return tuple(result)


def item_rule(value):
    value = mapping(value, "data_item_key data_item_name selector_type selector data_type extract attribute_name")
    selector_type = text(value.get("selector_type"), "selector_type")
    data_type = text(value.get("data_type"), "data_type")
    if selector_type not in {"css", "xpath"}:
        raise ConfigError("selector_type must be css or xpath")
    if data_type not in {"text", "integer", "decimal", "date", "percent"}:
        raise ConfigError(f"unsupported data_type: {data_type!r}")
    extract = value.get("extract")
    attribute = value.get("attribute_name")
    if selector_type == "css":
        if extract is None:
            extract = "text"
        if extract not in ("text", "attribute"):
            raise ConfigError("CSS extract must be text or attribute")
        if extract == "attribute":
            attribute = text(attribute, "attribute_name")
        elif attribute is not None:
            raise ConfigError("attribute_name requires extract: attribute")
    elif extract is not None or attribute is not None:
        raise ConfigError("XPath must specify its extraction target in the expression")
    return ItemRule(
        key=key(value.get("data_item_key"), "data_item_key"),
        name=text(value.get("data_item_name"), "data_item_name"),
        selector_type=selector_type,
        selector=text(value.get("selector"), "selector"),
        data_type=data_type,
        extract=extract,
        attribute_name=attribute,
    )


def page_rule(value):
    value = mapping(value, "page_key page_name url page_url data_items")
    if "url" in value and "page_url" in value:
        raise ConfigError("provide page_url or url, only once")
    url = text(value.get("page_url", value.get("url")), "page_url")
    if url_parts(url).fragment or "#" in url:
        raise ConfigError("page_url must not contain a fragment")
    return PageRule(
        key=key(value.get("page_key"), "page_key"),
        name=text(value.get("page_name"), "page_name"),
        url=url,
        items=read_items(value.get("data_items"), item_rule, "data_items"),
    )


def site_rule(value):
    value = mapping(value, "site_key site_name is_enabled rule_site_version_id request pages")
    enabled = value.get("is_enabled", True)
    if type(enabled) is not bool:
        raise ConfigError("is_enabled must be a YAML boolean")
    version = value.get("rule_site_version_id")
    return SiteRule(
        key=key(value.get("site_key"), "site_key"),
        name=text(value.get("site_name"), "site_name"),
        enabled=enabled,
        version_id=integer(version, "rule_site_version_id", 1) if version is not None else None,
        request=request_rule(value.get("request", {})),
        pages=read_items(value.get("pages"), page_rule, "pages"),
    )


def load_rules(directory: Path) -> tuple[SiteRule, ...]:
    if not directory.is_dir():
        raise ConfigError(f"YAML directory not found: {directory}")
    paths = sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in {".yaml", ".yml"}
    )
    if not paths:
        raise ConfigError(f"no .yaml or .yml files in {directory}")
    sites = []
    seen = set()
    for path in paths:
        try:
            rule = site_rule(yaml.load(path.read_text(encoding="utf-8-sig"), Loader=UniqueKeyLoader))
            if rule.key in seen:
                raise ConfigError(f"duplicate site_key: {rule.key!r}")
        except (OSError, UnicodeError, OverflowError, ValueError, yaml.YAMLError) as error:
            raise ConfigError(f"{path}: {error}") from error
        seen.add(rule.key)
        sites.append(rule)
    return tuple(sites)
