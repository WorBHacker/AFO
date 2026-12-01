"""Secrets stay out of what models see (D10, D27): secret files are not read for them at all, and secrets inside
any other text - files, search results, terminal output, process command lines - are masked.

Two layers, because each misses what the other catches:
- by file: `.env` (but not `.env.example`), private keys, credential stores, what lies in `.ssh` and `.gnupg`, the
  logins of Docker and kubectl; their content never reaches a model;
- by content: private key blocks, well-known token formats (Anthropic, OpenAI, GitHub, AWS, Google, Slack,
  Telegram, JWT, Hugging Face, npm, GitLab, Stripe, Tavily, the hub's own `lct_`), `Authorization:` headers,
  passwords in connection strings, and `NAME=value` where the name says it is a secret. The name stays, so the model
  still knows the setting exists; the value becomes [REDACTED]. And by value (`mask_exactly`): the hub's client
  tokens made before they had their prefix (D46) - a command that prints a token file shows the mask, not the
  token - and the keys, tokens and passwords the hub keeps in the Credential Manager (22.1, hub/secrets.py).

The window shows a person their own files as they are; this filter is for the model-facing paths (context, tools)
and for the logs.
"""

from __future__ import annotations

import fnmatch
import re
import threading

MASK = "[REDACTED]"

SECRET_FILES = (
    ".env", ".env.*", "*.env", ".envrc", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "*.ppk", "credentials", "credentials.json", "credentials.yml",
    "credentials.yaml", "secrets.json", "secrets.yml", "secrets.yaml", "secret.json", "token.json", ".netrc",
    "_netrc", ".pypirc", ".git-credentials", "service-account*.json", "*.tfstate", "*.tfstate.backup", ".npmrc",
    ".yarnrc.yml", ".pgpass", ".htpasswd", "*.keytab",
)  # fmt: skip
SECRET_FOLDERS = {".ssh", ".gnupg"}  # every file in them but a public key
SECRET_PATHS = (".docker/config.json", ".kube/config")  # the folder makes these names secret
NOT_SECRET = (".env.example", ".env.sample", ".env.template", ".env.dist", "*.pub")

_KEY_BEGIN = r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"
_KEY_END = r"-----END (?:[A-Z]+ )*PRIVATE KEY-----"
_KEY = rf"{_KEY_BEGIN}[\s\S]*?{_KEY_END}"  # a private key's block
_JWT = r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"  # a JWT
_TOKENS = [
    _KEY,
    r"\bsk-ant-[A-Za-z0-9_\-]{20,}",
    r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{20,}",
    r"\bgh[pousr]_[A-Za-z0-9]{30,}",
    r"\bgithub_pat_[A-Za-z0-9_]{40,}",
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    r"\bAIza[0-9A-Za-z_\-]{35}",
    r"\bxox[abposr]-[A-Za-z0-9\-]{10,}",
    r"\b\d{8,10}:AA[A-Za-z0-9_\-]{33}\b",  # a Telegram bot token
    _JWT,
    r"\bhf_[A-Za-z0-9]{30,}",
    r"\bnpm_[A-Za-z0-9]{36}\b",
    r"\bglpat-[A-Za-z0-9_\-]{20,}",  # GitLab
    r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}",  # Stripe
    r"\btvly-[A-Za-z0-9\-]{20,}",  # Tavily
    r"\blct_[A-Za-z0-9_\-]{40,}",  # the hub's own client tokens (D31, D46)
]
TOKEN = re.compile("|".join(f"(?:{t})" for t in _TOKENS))
# The filter works in the hub's event loop, over every tool's output and every line of the log, and `re` lets nothing
# else run meanwhile: a pattern that is tried from every position of a long run of characters, each try reading the
# run to its end, held the whole hub - 6 seconds on a line of 16 thousand hex characters, four times that on a line
# twice as long (ВО44).
# So each pattern below reads a run once. `TOKEN` has two tokens of several parts that did not: a key's block (a
# BEGIN line with no END after it was read to the text's end, and so was the next BEGIN) and a JWT (the same from
# every `eyJ` of one run). `_OPENING` is `TOKEN` with only the beginning of these two; `_tokens` finishes them.
_OPENINGS = {_KEY: rf"(?P<key>{_KEY_BEGIN})", _JWT: r"(?P<jwt>\beyJ)"}
_OPENING = re.compile("|".join(f"(?:{_OPENINGS.get(t, t)})" for t in _TOKENS))
_KEY_CLOSING = re.compile(_KEY_END)
_JWT_WHOLE = re.compile(_JWT)
_JWT_RUN = re.compile(r"[A-Za-z0-9_\-]*")
# Authorization: Bearer <token> (a header in a log, a curl command, a request written down) - the scheme stays
AUTHORIZATION = re.compile(
    r"(?P<head>\b(?:proxy-)?authorization[\"']?\s*[:=]\s*[\"']?(?:bearer|basic|token|bot)\s+)"
    r"(?P<value>[A-Za-z0-9._~+/=\-]{8,})",
    re.I,
)
# NAME=value, NAME: value, "name": "value" where the name says it is a secret. A name is a whole run of its
# characters: it is tried once, where the run begins (a later place in the run would end the same way), a look ahead
# says whether the run has a secret's word, and the run is taken at once (`++` gives nothing back)
ASSIGNMENT = re.compile(
    r"""(?ix)
    (?P<name>["']?(?<![A-Za-z0-9_.\-])
        (?=[A-Za-z0-9_.\-]*?(?:secret|token|passw(?:or)?d|passwd|pwd|api[_\-]?key|apikey|private[_\-]?key|
            access[_\-]?key|auth[_\-]?key|client[_\-]?secret|credentials?))
        [A-Za-z0-9_.\-]++["']?)
    (?P<sep>\s*(?:=|:)\s*)
    (?P<quote>["']?)(?P<value>[^\s"'#,;}{()\[\]<>`]{6,})(?P=quote)
    """
)
# scheme://user:password@host. The scheme is read the same way, once for a run of its characters: the head begins
# with the run, and the look ahead asks for what a scheme begins with - a letter that begins a word
URL_PASSWORD = re.compile(
    r"(?P<head>(?<![a-z0-9+.\-])(?=[a-z0-9+.\-]*?\b[a-z])[a-z0-9+.\-]++://[^:/\s@]+:)(?P<value>[^@\s/]{3,})(?P<tail>@)",
    re.I,
)
CODE_NAME = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
WORD = re.compile(r"[A-Za-z_]+")
NOT_A_VALUE = {"true", "false", "null", "none", "required", "optional", "string", "example", "changeme", "xxxxxx"}
EXACT_MIN = 16  # a shorter value would mask ordinary words; a kept key is known to be a secret, from 8 on (22.1)
_exact: re.Pattern[str] | None = None  # the values `mask_exactly` was given, longest first
_exact_values: set[str] = set()
_exact_lock = threading.Lock()


def is_secret_file(path: str) -> bool:
    """Whether a file (a path inside a project, any separator) is one whose content a model never gets. Windows
    opens `.env.`, `.env ` and `.env::$DATA` as `.env`: so are they taken."""
    parts = path.replace("\\", "/").lower().split("/")
    names = {parts[-1], parts[-1].rstrip(". "), parts[-1].split(":", 1)[0].rstrip(". ")} - {""}
    if any(fnmatch.fnmatch(name, pattern) for name in names for pattern in NOT_SECRET):
        return False
    folder = parts[-2] if len(parts) > 1 else ""
    if SECRET_FOLDERS & set(parts[:-1]) or any(f"{folder}/{name}" in SECRET_PATHS for name in names):
        return True
    return any(fnmatch.fnmatch(name, pattern) for name in names for pattern in SECRET_FILES)


def mask_exactly(value: str, shortest: int = EXACT_MIN) -> None:
    """A secret the hub holds whose look no pattern above knows - a client token of the hub made before tokens had
    their prefix (D46, step 13.12), a key it keeps (22.1): from now on it is masked wherever it shows up. A value the
    patterns catch, or one shorter than `shortest`, is left to them."""
    global _exact
    value = value.strip()
    if len(value) < shortest or TOKEN.fullmatch(value):
        return
    with _exact_lock:
        if value not in _exact_values:
            _exact_values.add(value)
            _exact = re.compile("|".join(re.escape(v) for v in sorted(_exact_values, key=len, reverse=True)))


def _tokens(text: str) -> tuple[str, int]:
    """`text` with the tokens of `TOKEN` masked, and how many: what `TOKEN.sub` gives, in time proportional to the
    text. A key's block and a JWT are found by their beginning and finished here, and what one failure says about
    the beginnings after it is remembered: no END line further on - no later BEGIN has one either; a JWT that did
    not come out of a run of its characters - none comes out of a later `eyJ` of that run, whose first part ends
    where this one's did."""
    parts: list[str] = []
    count = copied = at = 0  # the text is copied up to `copied`; the search goes on from `at`
    no_key_end = False
    no_jwt_before = 0
    while (found := _OPENING.search(text, at)) is not None:
        end = found.end()
        if found.lastgroup == "key":
            closing = None if no_key_end else _KEY_CLOSING.search(text, end)
            if closing is None:
                no_key_end = True
                at = found.start() + 1
                continue
            end = closing.end()
        elif found.lastgroup == "jwt":
            whole = None
            if found.start() >= no_jwt_before:
                whole = _JWT_WHOLE.match(text, found.start())
                if whole is None:
                    no_jwt_before = _JWT_RUN.match(text, found.start()).end()
            if whole is None:
                at = found.start() + 1
                continue
            end = whole.end()
        parts += (text[copied : found.start()], MASK)
        count += 1
        copied = at = end
    parts.append(text[copied:])
    return "".join(parts), count


def redact(text: str) -> tuple[str, int]:
    """The text with its secrets masked, and how many were masked."""
    count = 0

    def token(_match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return MASK

    def assignment(match: re.Match[str]) -> str:
        nonlocal count
        value = match.group("value")
        if (
            value.lower() in NOT_A_VALUE
            or value == MASK
            or value.startswith(("${", "$(", "%", "<"))
            or any(c in value for c in "([")  # code: a call or an index, e.g. os.environ['DB_PASSWORD']
            or CODE_NAME.fullmatch(value)  # code: self._token, settings.api_key
            or WORD.fullmatch(value)  # a name in code (api_key=api_key, secret: SecretStore): secrets have digits
        ):
            return match.group(0)  # a placeholder or a reference to somewhere else, not a secret
        count += 1
        quote = match.group("quote")
        return f"{match.group('name')}{match.group('sep')}{quote}{MASK}{quote}"

    def url(match: re.Match[str]) -> str:
        nonlocal count
        if WORD.fullmatch(match.group("value")):
            return match.group(0)  # user:password@ - a placeholder, not a password
        count += 1
        return f"{match.group('head')}{MASK}{match.group('tail')}"

    def header(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{match.group('head')}{MASK}"

    if _exact is not None:
        text = _exact.sub(token, text)
    text, tokens = _tokens(text)
    count += tokens
    text = AUTHORIZATION.sub(header, text)
    text = URL_PASSWORD.sub(url, text)
    text = ASSIGNMENT.sub(assignment, text)
    return text, count


def clean(text: str) -> str:
    return redact(text)[0]
