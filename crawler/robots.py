from fnmatch import fnmatchcase
import re
from urllib.parse import quote, urlsplit


_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


def _path(value):
    value = quote(value, safe="/!$&'()*+,;=:@?[]%")
    return re.sub(
        r"%([0-9a-fA-F]{2})",
        lambda match: chr(int(match[1], 16)) if chr(int(match[1], 16)) in _UNRESERVED else match[0].upper(),
        value,
    )


class RobotsRules:
    def __init__(self, content, user_agent):
        self.rules = []
        groups = []
        agents = []
        rules = []
        for line in content.splitlines():
            field, delimiter, value = line.partition("#")[0].partition(":")
            if not delimiter:
                continue
            field, value = field.strip().lower(), value.strip()
            if field == "user-agent" and value:
                if rules:
                    groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(value.lower())
            elif agents and field in {"allow", "disallow"}:
                rules.append((field == "allow", value))
        if agents:
            groups.append((agents, rules))
        product = user_agent.split()[0].split("/")[0].lower()
        selected = [rules for agents, rules in groups if product in agents]
        if not selected:
            selected = [rules for agents, rules in groups if "*" in agents]
        for rules in selected:
            for allow, value in rules:
                if not value.startswith("/"):
                    continue
                anchored = value.endswith("$")
                path = _path(value[:-1] if anchored else value)
                pattern = "".join({"[": "[[]", "]": "[]]", "?": "[?]"}.get(char, char) for char in path)
                # A percent-encoded byte counts as one octet for rule precedence.
                octets = re.sub(r"%[0-9A-F]{2}", "x", path)
                self.rules.append((len(octets), allow, pattern if anchored else pattern + "*"))

    def allows(self, url):
        parts = urlsplit(url)
        target = _path((parts.path or "/") + ("?" + parts.query if parts.query else ""))
        matches = ((length, allow) for length, allow, pattern in self.rules if fnmatchcase(target, pattern))
        return max(matches, default=(0, True))[1]
