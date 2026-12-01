"""The secret filter (D10, D27): secret files are recognised, secrets in text are masked, ordinary text is not."""

import subprocess
import sys

import pytest

from common.paths import PROJECT_ROOT
from hub.secret_filter import MASK, is_secret_file, redact


@pytest.mark.parametrize(
    "path",
    [".env", "app/.env.local", "config\\.env.production", "id_ed25519", "certs/server.pem", "keys/deploy.key",
     "credentials.json", "service-account-prod.json", ".git-credentials", "infra/terraform.tfstate", "vault.kdbx",
     # the audit (D46): more stores of logins, keys under other names, the names Windows opens as .env
     ".npmrc", "web/.yarnrc.yml", ".pgpass", "home/.ssh/config", ".ssh/known_hosts", "id_rsa_github",
     "keys/id_ed25519_work", "x/.gnupg/pubring.kbx", ".docker/config.json", "user\\.kube\\config", ".env.", ".env ",
     ".env::$DATA"],
)  # fmt: skip
def test_secret_files(path):
    assert is_secret_file(path)


@pytest.mark.parametrize(
    "path",
    [".env.example", "app/.env.sample", "id_ed25519.pub", "src/env.py", "README.md", "keyboard.py", "token.py",
     ".ssh/id_rsa_work.pub", "config.json", "docker/config.json", "my.kube/config", "app/config"],
)  # fmt: skip
def test_ordinary_files(path):
    assert not is_secret_file(path)


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("ANTHROPIC_API_KEY=sk-ant-api03-" + "a" * 40, "ANTHROPIC_API_KEY="),
        ("key = 'sk-proj-" + "B" * 30 + "'", "key = '"),
        ("token: ghp_" + "c" * 36, "token: "),
        ("aws AKIAABCDEFGHIJKLMNOP here", "aws "),
        ("url=postgres://admin:hunter2pass@db:5432/app", "url=postgres://admin:"),
        ('{"client_secret": "s3cr3t-value-123"}', '{"client_secret": "'),
        ("export DB_PASSWORD=correct-horse-battery", "export DB_PASSWORD="),
        ("bot 123456789:AA" + "x" * 33, "bot "),
        (
            "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
            "Bearer",
        ),
        # the audit (D46): npm, GitLab, Stripe, Tavily, and the Authorization header whatever its token looks like
        ("//registry.npmjs.org/:_authToken npm_" + "D" * 36, "//registry.npmjs.org/:_authToken "),
        ("glpat-" + "e" * 20 + " in the CI", ""),
        ("stripe sk_live_" + "F" * 24, "stripe "),
        ("rk_test_" + "g" * 24, ""),
        ("TAVILY tvly-dev-" + "h" * 24, "TAVILY "),
        ("Authorization: Bearer 9f8e7d6c5b4a3210zz", "Authorization: Bearer "),
        ('curl -H "Authorization: Basic dXNlcjpwYXNzd29yZA==" https://x', 'curl -H "Authorization: Basic '),
    ],
)
def test_secrets_are_masked(text, kept):
    masked, count = redact(text)
    assert count == 1 and MASK in masked and masked.startswith(kept)
    gone = ("sk-ant", "hunter2", "s3cr3t", "horse", "AKIA", "ghp_", "eyJzdWIi", "npm_", "glpat", "_live_", "_test_",
            "tvly", "9f8e7d", "dXNlcj")  # fmt: skip
    assert not any(part in masked for part in gone)


def test_a_private_key_block():
    block = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\nAAAA\n-----END OPENSSH PRIVATE KEY-----"
    masked, count = redact(f"key:\n{block}\nafter")
    assert masked == f"key:\n{MASK}\nafter" and count == 1


@pytest.mark.parametrize(
    "text",
    [
        "def get_token(self): return self._token",
        "password = os.environ['DB_PASSWORD']",
        "API_KEY=${API_KEY}",
        "secret: true",
        "TOKEN_LIMIT = 4096 tokens per answer",
        # lines of this repository the first version masked: names in code are not secrets
        'token_file = tokens_dir / f"{APP_CLIENT}.token"',
        'ANTHROPIC_API_KEY = "anthropic_api_key"',
        "def create_app(settings: HubSettings, secret_store: SecretStore | None = None) -> FastAPI:",
        "return anthropic.AsyncAnthropic(api_key=api_key, timeout=anthropic.Timeout(600.0))",
        '"cached_input_tokens": cache_read,',
        "see https://example.com/docs for details",
        "the Authorization header carries a Bearer token",
        "Authorization: Bearer token",
        "Привет, мир: обычный текст без секретов",
    ],
)
def test_ordinary_text_is_left_alone(text):
    masked, count = redact(text)
    assert count == 0 and masked == text


JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\nAAAA\n-----END OPENSSH PRIVATE KEY-----"
# What the filter gave before it was made to work in time proportional to the text (ВО44): the outputs of the code
# before, kept from a run of it over these texts. The cases of `test_secrets_are_masked` first, whole this time; then
# the edges of the three places that were rewritten - where a name, a scheme, a JWT and a key's block may begin.
BEFORE = [
    ("ANTHROPIC_API_KEY=sk-ant-api03-" + "a" * 40, f"ANTHROPIC_API_KEY={MASK}"),
    ("key = 'sk-proj-" + "B" * 30 + "'", f"key = '{MASK}'"),
    ("token: ghp_" + "c" * 36, f"token: {MASK}"),
    ("aws AKIAABCDEFGHIJKLMNOP here", f"aws {MASK} here"),
    ("url=postgres://admin:hunter2pass@db:5432/app", f"url=postgres://admin:{MASK}@db:5432/app"),
    ('{"client_secret": "s3cr3t-value-123"}', f'{{"client_secret": "{MASK}"}}'),
    ("export DB_PASSWORD=correct-horse-battery", f"export DB_PASSWORD={MASK}"),
    ("bot 123456789:AA" + "x" * 33, f"bot {MASK}"),
    (f"Bearer {JWT}", f"Bearer {MASK}"),
    ("//registry.npmjs.org/:_authToken npm_" + "D" * 36, f"//registry.npmjs.org/:_authToken {MASK}"),
    ("glpat-" + "e" * 20 + " in the CI", f"{MASK} in the CI"),
    ("stripe sk_live_" + "F" * 24, f"stripe {MASK}"),
    ("rk_test_" + "g" * 24, MASK),
    ("TAVILY tvly-dev-" + "h" * 24, f"TAVILY {MASK}"),
    ("Authorization: Bearer 9f8e7d6c5b4a3210zz", f"Authorization: Bearer {MASK}"),
    (
        'curl -H "Authorization: Basic dXNlcjpwYXNzd29yZA==" https://x',
        f'curl -H "Authorization: Basic {MASK}" https://x',
    ),
    # NAME=value: a name begins where its run of characters does, and is as long as the run
    ('"api_key": "abc123def456"', f'"api_key": "{MASK}"'),
    ("x.y-secret_key.z = 'v4lue-123456'", f"x.y-secret_key.z = '{MASK}'"),
    ("'password':'p4ssw0rd!x'", f"'password':'{MASK}'"),
    ("MY_TOKEN:abc123xyz", f"MY_TOKEN:{MASK}"),
    ("--password=hunter2hunter2", f"--password={MASK}"),
    ("a/b/secret=abcdef123", f"a/b/secret={MASK}"),
    ("парольpassword=abc123def", f"парольpassword={MASK}"),
    ('pwd="abc"', 'pwd="abc"'),
    ("user=admin password=abc12345 token=xyz98765", f"user=admin password={MASK} token={MASK}"),
    ('password="abc123"token=xyz98765', f'password="{MASK}"token={MASK}'),
    ("ſecret=abc123456", f"ſecret={MASK}"),
    ("A" * 300 + "_TOKEN=abc123def", "A" * 300 + f"_TOKEN={MASK}"),
    ("0123456789abcdef" * 8 + "=abc123def", "0123456789abcdef" * 8 + "=abc123def"),
    ("token" * 20 + "=abc123def", "token" * 20 + f"={MASK}"),
    ("tokentoken: 'abc123def\"", "tokentoken: 'abc123def\""),
    ("the_secret   =   abc123def # a comment", f"the_secret   =   {MASK} # a comment"),
    ("password=secret=abc123def", f"password={MASK}"),
    ('"token" "abc123def"', '"token" "abc123def"'),
    # scheme://user:password@host: a scheme begins at a letter that begins a word
    ("1.a://user:p4ss@host", f"1.a://user:{MASK}@host"),
    ("_a://user:p4ss@host", "_a://user:p4ss@host"),
    ("git+https://user:tok3n@host/x.git", f"git+https://user:{MASK}@host/x.git"),
    ("x.y.z://user:p4ssw@host", f"x.y.z://user:{MASK}@host"),
    ("http://user:password@host", "http://user:password@host"),
    ("1.2://user:p4ss@host", "1.2://user:p4ss@host"),
    ("éa://user:p4ss@host", "éa://user:p4ss@host"),
    ("a://b:c1d@e a://b:c2d@e", f"a://b:{MASK}@e a://b:{MASK}@e"),
    # the two tokens of several parts: a JWT, and a private key's block
    (f"x-{JWT}", f"x-{MASK}"),
    (f"eyJ-{JWT}", MASK),
    ("eyJ-eyJ-eyJ-sk-" + "a" * 24, f"eyJ-eyJ-eyJ-{MASK}"),
    (f"tvly-{JWT}", f"{MASK}.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"),
    (
        "x-sk-" + "a" * 20 + f"-{JWT}",
        f"x-{MASK}.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ),
    (
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0 and no third part",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0 and no third part",
    ),
    ("eyJhbGci.eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "s" * 20, "eyJhbGci.eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "s" * 20),
    (f"{JWT}.{JWT}", f"{MASK}.{MASK}"),
    (f"12345678{JWT}123456789:AA" + "x" * 33, f"12345678{JWT}123456789:AA" + "x" * 33),
    ("-----BEGIN PRIVATE KEY-----\nAAAA\nghp_" + "c" * 36, f"-----BEGIN PRIVATE KEY-----\nAAAA\n{MASK}"),
    (f"{KEY}\n{KEY}", f"{MASK}\n{MASK}"),
    (
        "-----BEGIN RSA PRIVATE KEY-----\n-----BEGIN PRIVATE KEY-----\nAAAA\n-----END EC PRIVATE KEY-----\nafter",
        f"{MASK}\nafter",
    ),
    (
        "-----END PRIVATE KEY-----\n-----BEGIN PRIVATE KEY-----\nAAAA",
        "-----END PRIVATE KEY-----\n-----BEGIN PRIVATE KEY-----\nAAAA",
    ),
    ("-----BEGIN A B C PRIVATE KEY----------END PRIVATE KEY-----", MASK),
]


@pytest.mark.parametrize(("text", "masked"), BEFORE)
def test_what_is_masked_is_what_was_masked_before(text, masked):
    assert redact(text) == (masked, masked.count(MASK))


# The child of the test below: `redact` over lines that hold a filter which tries a pattern from every position of a
# run of characters. It names a line before it begins it, and says the seconds after.
TIMED = r"""
import random, string, sys, time
from hub.secret_filter import redact

n = int(sys.argv[1])
random.seed(n)
hexes = "".join(random.choices("0123456789abcdef", k=n))
lines = {
    "hex": hexes,
    "letters, digits, _ . -": "".join(random.choices(string.ascii_letters + string.digits + "_.-", k=n)),
    "hex and =": hexes + "=",
    "hex and : x": hexes + ": x",
    "token token": "token" * (n // 5),
    "token token =abc": "token" * (n // 5) + "=abc",
    "token token and spaces": "token" * (n // 10) + " " * (n // 2),
    "a= a=": "a=" * (n // 2),
    "pwd=' pwd='": "pwd='" * (n // 5),
    "spaces": " " * n,
    "token: and spaces": "token:" + " " * n,
    "token, spaces, token": ("token" + " " * 95) * (n // 100),
    "a.a.": "a." * (n // 2),
    "a-b-": "a-b-" * (n // 4),
    "eyJ-eyJ-": "eyJ-" * (n // 4),
    "x://u: x://u:": "x://u:" * (n // 6),
    "x://u: and a run": "x://u:" + "p" * n,
    "BEGIN BEGIN": "-----BEGIN PRIVATE KEY-----" * (n // 27),
    "authorization: bearer and spaces": "authorization: bearer" + " " * n,
}
for name, line in lines.items():
    print(name, flush=True)
    start = time.perf_counter()
    redact(line)
    print(f"{name}\t{time.perf_counter() - start:.3f}", flush=True)
print("all", flush=True)
"""
TIMED_LINES = 19


@pytest.mark.parametrize("size", [16_000, 200_000])
def test_a_long_line_is_filtered_in_a_fraction_of_a_second(size):
    """The filter runs in the hub's event loop over every tool's output and every line of the log, and a pattern at
    work holds the whole process (ВО44): a line of 16 thousand hex characters cost 6 seconds and twice the line four
    times that, a line of «token» repeated - minutes at 4 thousand. So the lines are timed in a process of their own,
    which can be ended."""
    wait, limit = 30, 1.0
    child = subprocess.Popen(
        [sys.executable, "-c", TIMED, str(size)],
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            out, err = child.communicate(timeout=wait)
        except subprocess.TimeoutExpired:
            child.kill()
            out, err = child.communicate()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    said = out.splitlines()
    took = {name: float(seconds) for name, seconds in (line.split("\t") for line in said if "\t" in line)}
    assert said and said[-1] == "all", (
        f"after {wait} s the filter was still at work on a line of {size} characters, «{said[-1] if said else ''}»; "
        f"the lines before it took, in seconds: {took}; {err[-500:]}"
    )
    assert len(took) == TIMED_LINES
    assert {name: seconds for name, seconds in took.items() if seconds >= limit} == {}
