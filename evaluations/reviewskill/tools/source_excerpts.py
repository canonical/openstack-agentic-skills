"""Deterministic redaction of selected primary-log lines; no network access."""

import re


class Redactor:
    """Maintain identity equality within a case without persisting raw mappings."""

    def __init__(self, hostnames=()):
        self.hostnames = sorted(set(hostnames), key=lambda value: (-len(value), value))
        self.identities = {}

    def identity(self, kind, value):
        if kind == "HOST":
            value = value.removesuffix(".maas")
        key = (kind, value)
        if key not in self.identities:
            number = 1 + sum(k[0] == kind for k in self.identities)
            self.identities[key] = f"<{kind}_{number}>"
        return self.identities[key]

    def redact(self, text):
        changes = []

        def replace(pattern, kind, flags=0):
            nonlocal text

            def substitute(match):
                changes.append(kind)
                return self.identity(kind, match.group())

            text = re.sub(pattern, substitute, text, flags=flags)

        # Positional cluster join credentials may not have a nearby secret key.
        replace(r"(?<![\w])[-A-Za-z0-9+/=_]{64,}(?![\w])", "OPAQUE")
        # Preserve key names but never their potentially sensitive values.
        pattern = r'''(?i)(\b(?:password|passwd|api[_-]?key|access[_-]?token|auth[_-]?token|token)\b["']?\s*[:=]\s*["']?)([^"'\s,;}]+)'''

        def secret(match):
            changes.append("SECRET")
            return match[1] + self.identity("SECRET", match[2])

        text = re.sub(pattern, secret, text)
        text, count = re.subn(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s:@]+:[^@\s/]+@", r"\1<REDACTED_AUTH>@", text)
        changes.extend(["URI_AUTH"] * count)
        replace(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b", "UUID")
        replace(r"\b[0-9a-fA-F]{32}\b", "IDENTITY")
        replace(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "IP")
        if self.hostnames:
            replace(r"\b(?:" + "|".join(re.escape(h) for h in self.hostnames) + r")(?:\.maas)?\b", "HOST")
        replace(r"\b[A-Za-z][A-Za-z0-9-]*\.maas\b", "HOST")
        return text, sorted(set(changes))


def unsafe_markers(text):
    """Conservative residual scan; not a guarantee of complete secret removal."""
    patterns = (
        r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----",
        r"(?<![\w])[-A-Za-z0-9+/=_]{64,}(?![\w])",
        r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
        r"\b[A-Za-z][A-Za-z0-9-]*\.maas\b",
    )
    return any(re.search(pattern, text) for pattern in patterns)
