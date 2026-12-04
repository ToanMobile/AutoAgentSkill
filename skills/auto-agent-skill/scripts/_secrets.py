"""Shared by the scripts, not run on its own: what counts as a credential, and the clean environment.

CREDENTIALS is the one list of credential patterns. static_check.py (SEC-001),
build_prompt.py and memory.py all import it, so a line one of them refuses is
refused by all three. A password inside a URL does not count when it is
entirely one placeholder (`${...}`, `$NAME`, `{...}`, `{{...}}`, `%s`,
`%(name)s`, `<...>`).

sec_002(path, text) is the one SEC-002 rule: a name holding password, passwd,
secret, token or api_key given a value (static_check.py's SEC-002 and
build_prompt.py import it; its text is in static_check.py's help);
sec_002_values(path, text) gives the values it matched. is_placeholder(value)
is True for a value that is entirely a fixture placeholder (`test`,
`fake-token`, `xxxx`, `***`, `<token>`, `${TOKEN}`): the one exception
static_check.py makes for SEC-002 in a test file.

clean_env() builds the allowlisted environment of `run_logged.py --clean-env`
and of oracle.py: PATH, HOME, the user and locale variables, CI, and the
toolchain locations below, and two Maestro settings. Nothing else of the
caller's environment is passed unless named with --pass-env, and a name that
looks like a credential or a shared target (any MAESTRO_CLOUD_* name among
them) is refused unless the caller also allows it. The clean environment
always holds MAESTRO_CLI_NO_ANALYTICS=1, whatever the caller set or passed,
so a Maestro run sends no analytics.

pii_hits(text) -> [(line number, kind)] is the scan an evidence bundle passes
before it is pushed where others can read it (handover.md, Evidence bundle):
`email`, `phone` (E.164 and common national forms), `credential` (the list
above) and `sec-002`; placeholders (example.com, no-reply senders, 555 and
sequential numbers) are not hits, and the matched text is never returned.

private_home() builds the private HOME of `run_logged.py --clean-env`: links
to the toolchain and cache paths of HOME_LINKS, a filtered copy of
.gradle/gradle.properties, a minimal .gitconfig, and none of HOME_CREDENTIALS.
"""
import fcntl
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile

PLACEHOLDER = r"(?:\$\{[^}\s]*\}|\$[A-Za-z_][A-Za-z0-9_]*|\{\{[^}\s]*\}\}|\{[^{}\s]*\}|%s|%\([A-Za-z_][A-Za-z0-9_]*\)s|<[^<>\s]*>)"
URL_PASSWORD = r"[a-z][a-z0-9+.-]*://[^/\s:@]+:(?!" + PLACEHOLDER + r"@)[^/\s@]+@"

CREDENTIALS = [
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bsk-(ant-|proj-)?(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{20,}",
    r"\bglpat-[A-Za-z0-9_-]{16,}",
    URL_PASSWORD,
    r"\bxox[a-z]-[A-Za-z0-9-]{10,}",
    r"\bAIza[0-9A-Za-z_-]{30,}",
    r"\b[sr]k_live_[0-9A-Za-z]{16,}",
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
    r"\"private_key_id\"\s*:\s*\"[^\"\s]+\"",
    r"\"type\"\s*:\s*\"service_account\"",
    r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}",
]
_ANY = re.compile("|".join(f"(?:{p})" for p in CREDENTIALS))


def has_credential(text):
    """True when the text holds anything on the credential list."""
    return bool(_ANY.search(text))


# ---- SEC-002: a secret-like name given a value ------------------------------------------------
# A name that contains password/passwd/secret/token/api_key (snake, kebab, dotted or camel
# case, quoted or not) given a quoted string of 4 or more characters that holds
# at most one space: a sentence ("Forgot your password?") is UI copy, not a value,
# and a value that is entirely one placeholder (`${DB_PASSWORD}`, `<token>`) is not one either.
SECRET_WORD = r"(?:password|passwd|secret|token|api[_-]?key)"
SEC_002 = re.compile(
    r"(?i)(?<![\w.-])(?P<key>[\w.-]*?" + SECRET_WORD + r"[\w.-]*)[\"']?"
    r"\s*(?:=>|:|=)\s*(?:\"(?=[^\"]{4,}\")(?P<dq>[^\"\s]+(?:\s[^\"\s]+)?)\"|'(?=[^']{4,}')(?P<sq>[^'\s]+(?:\s[^'\s]+)?)')"
)
# The same name given an unquoted value, in a config file (CONFIG_FILES): `password=...`, `password: ...`.
SEC_002_BARE = re.compile(
    r"(?i)^\s*(?:export\s+)?(?P<key>[\w.-]*?" + SECRET_WORD + r"[\w.-]*)[ \t]*[:=][ \t]*"
    r"(?P<val>[^\s'\"#;!&*|>\[{][^\n]*?)[ \t]*(?:[ \t][#;].*)?$"
)
CONFIG_FILES = (".properties", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env")
BARE_NOT_VALUE = {"true", "false", "yes", "no", "on", "off", "null", "none", "nil", "~"}
# A value that is only a template reference, whose name is `[A-Za-z_][\w.-]*` (spaces allowed only just inside
# `{{ }}` and `${{ }}`): `${DB_PASSWORD}`, `$DB_PW`, `{{ secrets.TOKEN }}`, `${{ secrets.TOKEN }}`, `{name}`, `%s`,
# `%(name)s`, `<token>`. A bracket around anything else (`<prod-db-pass-Zq81!x>`, `${a b}`) is not a reference.
TEMPLATE_NAME = r"[A-Za-z_][\w.-]*"
TEMPLATE_REF = (r"(?:\$\{" + TEMPLATE_NAME + r"\}|\$[A-Za-z_][A-Za-z0-9_]*|\$?\{\{[ \t]*" + TEMPLATE_NAME
                + r"[ \t]*\}\}|\{" + TEMPLATE_NAME + r"\}|%s|%\([A-Za-z_][A-Za-z0-9_]*\)s|<" + TEMPLATE_NAME + r">)")
SEC_002_PLACEHOLDER = re.compile(TEMPLATE_REF)
# A name whose last word is one of these names a label, a setting or a location, not a secret
# (`password_label`, `passwordHint`, `token_type`, `api_key_header`, `SECRET_SCREEN_TITLE`).
NOT_SECRET_LAST = {"label", "labels", "hint", "title", "type", "header", "name", "field", "url", "uri", "path",
                   "file", "placeholder", "prompt", "text", "message", "msg", "caption", "description", "desc",
                   "env", "var", "regex", "pattern", "policy", "enabled", "required", "length", "mode"}
# Whole words that only start like a secret word.
NOT_SECRET_WORDS = {"tokenizer", "tokenizers", "tokenize", "tokenized", "tokenization", "secretary", "secretaries"}


def secret_name(key):
    """False for a name that only labels or locates a secret, or only starts like a secret word."""
    words = [w.lower() for w in re.split(r"[_.\-\s]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key)) if w]
    if not words or words[-1] in NOT_SECRET_LAST:
        return False
    return re.search(SECRET_WORD, "_".join(w for w in words if w not in NOT_SECRET_WORDS), re.I) is not None


def sec_002_values(path, text):
    """The values the line gives a secret-like name, each not a placeholder: the SEC-002 hits, [] for none.

    `path` decides only whether the unquoted form counts (a config file); give "" for text of no file."""
    def value(v):
        return not SEC_002_PLACEHOLDER.fullmatch(v)
    hits = [v for m in SEC_002.finditer(text) if secret_name(m.group("key"))
            for v in [m.group("dq") or m.group("sq")] if value(v)]
    name = (path or "").rsplit("/", 1)[-1].lower()
    if not hits and name and (name.endswith(CONFIG_FILES) or name.startswith(".env")):
        m = SEC_002_BARE.match(text)
        if m and secret_name(m.group("key")):
            v = m.group("val").rstrip(",")
            if len(v) >= 4 and v.lower() not in BARE_NOT_VALUE and value(v):
                hits.append(v)
    return hits


def sec_002(path, text):
    """True when the line gives a secret-like name a value that is not a placeholder (sec_002_values)."""
    return bool(sec_002_values(path, text))


# ---- fixture placeholders ---------------------------------------------------------------------
# A test file's value that is entirely a fixture placeholder shows no real secret (static_check.py's SEC-002 in
# a test file): a mask (`xxx…`, `***`), a template (`<…>`, `${…}`, PLACEHOLDER), or words that are each one of
# FIXTURE_WORDS (at most 4 digits after it), a secret word (the same) or 1 to 4 digits, with at least one of FIXTURE_WORDS
# (`test`, `fake-token`, `dummy_password_123`, `changeme`). Anything else (`hunter2`, `my-test-abc9f`) is not.
FIXTURE_WORDS = ("example", "dummy", "test", "fake", "changeme")
FIXTURE_MASK = re.compile(r"(?:[xX]{3,}|\*{3,}|" + TEMPLATE_REF + r")(?:[-_.:/ ](?:[xX]{3,}|\*{3,}))*")
FIXTURE_TOKEN = re.compile(r"(?i)(" + "|".join(FIXTURE_WORDS) + r")\d{0,4}|(?:password|passwd|pass|pwd|pw|secret"
                           r"|token|api|key|apikey)\d{0,4}|\d{1,4}")


def is_placeholder(value):
    """True when the value (quotes around it ignored) is entirely a fixture placeholder (FIXTURE_WORDS above)."""
    v = str(value or "").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    if not v:
        return False
    if FIXTURE_MASK.fullmatch(v) or SEC_002_PLACEHOLDER.fullmatch(v):
        return True
    words = [w for w in re.split(r"[-_.:/ ]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", v)) if w]
    found = [FIXTURE_TOKEN.fullmatch(w) for w in words]
    return bool(words) and all(found) and any(f.group(1) for f in found)


# ---- personal data: the scan before evidence leaves the machine (handover.md, Evidence bundle; B9) --------------
# An e-mail address, or a phone number in E.164 (`+84 90 123 4567`, `+14155552671`) or a common national form
# (`(415) 555-2671`, `415-555-2671`, `0912 345 678`, `020 7946 0958`, `0912345678`). Not hits: a placeholder
# address (example.com/.net/.org, a `.example`, `.test`, `.invalid`, `.localhost` domain, `localhost`), a no-reply
# sender (`noreply@…`, `no-reply@…`, `…@users.noreply.github.com`), an SSH remote user (`git@host`), an image
# density suffix (`icon@2x.png`); a fictional number (a `555` exchange or area code, `0123456789`, `1234567…`, one
# digit repeated). Dates (`2026-12-04`), versions, hashes and IPs have no phone shape and are not read as one.
EMAIL = re.compile(r"(?<![\w.%+-])([A-Za-z0-9._%+-]{1,64})@((?:[A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,24})(?![\w-])")
EMAIL_DOMAIN_OK = re.compile(r"(?i)(?:^|\.)(?:example\.(?:com|net|org)|[^.]+\.(?:example|test|invalid|localhost)"
                             r"|localhost|users\.noreply\.github\.com)$")
EMAIL_USER_OK = re.compile(r"(?i)^(?:no-?reply|do-?not-?reply|git)$")
PHONE = re.compile(
    r"(?<![\w.+/#-])(?:"
    r"\+[1-9](?:[ .-]?\(?\d\)?){6,14}"                       # E.164, written with or without separators
    r"|\([2-9]\d{2}\)[ .-]?\d{3}[ .-]\d{4}"                 # North American: (415) 555-2671, (415)555-2671
    r"|[2-9]\d{2}[ .-]\d{3}[ .-]\d{4}"                       # 415-555-2671
    r"|00[1-9](?:[ .-]?\d){7,14}"                           # international with 00: 0084 90 123 4567
    r"|0\d{1,4}[ .-]\d{3,4}[ .-]\d{3,4}"                     # national with a trunk 0: 0912 345 678, 020 7946 0958
    r"|0\d{3,4}[ .-]\d{6,7}"                                # national, two groups: 07911 123456
    r"|0[1-9]\d{8,9}"                                        # national, no separators: 0912345678
    r")(?![\w.:/-]?\d)(?![\w@])")
# Ten digits with no separator (4158675309) only right after a phone word: a bare 10-digit number is too often an id.
PHONE_WORD = re.compile(r"(?i)\b(?:tel|telephone|phone|mobile|cell|call|fax|sms|whatsapp)\b[\s\"'=:#.-]{0,4}"
                        r"\+?1?[ .-]?([2-9]\d{2}[2-9]\d{6})(?![\w.:/-]?\d)")


def fictional_phone(match):
    """True for a number that is a placeholder: a 555 group (exchange or area code), sequential or repeated digits."""
    text = match if isinstance(match, str) else match.group(0)
    digits = re.sub(r"\D", "", text)
    groups = re.findall(r"\d+", text)
    national = digits[1:] if text.lstrip().startswith("+1") else digits
    return bool("555" in groups or national[3:6] == "555" or national[:3] == "555" or len(set(digits)) == 1
            or (digits.lstrip("0") and "12345678901234567890".startswith(digits.lstrip("0"))))


def pii_hits(text):
    """[(line number, kind)] of the personal data and secrets in `text`, in line order, at most one entry per kind
    and line: `email`, `phone`, `credential` (CREDENTIALS, the gate's SEC-001) or `sec-002` (sec_002, a secret-like
    name given a value). The matched text is never returned, so a caller cannot print it by mistake."""
    hits = []
    for number, line in enumerate(str(text).splitlines(), 1):
        kinds = []
        for found in EMAIL.finditer(line):
            user, domain = found.group(1), found.group(2)
            if EMAIL_DOMAIN_OK.search(domain) or EMAIL_USER_OK.match(user) or re.match(r"\d+(?:\.\d+)?x\.", domain):
                continue
            kinds.append("email")
            break
        if any(not fictional_phone(found) for found in PHONE.finditer(line)) or \
                any(not fictional_phone(found.group(1)) for found in PHONE_WORD.finditer(line)):
            kinds.append("phone")
        if has_credential(line):
            kinds.append("credential")
        if sec_002("", line):
            kinds.append("sec-002")
        hits += [(number, kind) for kind in kinds]
    return hits


# ---- the clean environment ---------------------------------------------------------------------
# The clean environment: these names, every LC_* name, and nothing else unless passed by name.
CLEAN_NAMES = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "TERM", "TMPDIR", "TZ", "CI",
    "CARGO_HOME", "RUSTUP_HOME", "GOPATH", "GOROOT", "GOCACHE", "GOMODCACHE",
    "JAVA_HOME", "GRADLE_USER_HOME", "ANDROID_HOME", "ANDROID_SDK_ROOT", "ANDROID_NDK_HOME",
    "NVM_DIR", "PNPM_HOME", "PYENV_ROOT", "VIRTUAL_ENV", "npm_config_cache",
    "DEVELOPER_DIR", "SDKROOT", "DOTNET_ROOT", "FLUTTER_ROOT", "PUB_CACHE", "GEM_HOME", "GEM_PATH",
    "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
    "MAESTRO_CLI_NO_ANALYTICS", "MAESTRO_DRIVER_STARTUP_TIMEOUT",
)
# Always set in the clean environment, after everything else.
FORCED = {"MAESTRO_CLI_NO_ANALYTICS": "1"}
# A --pass-env name that contains one of these (any case) looks like a credential or a shared target.
CREDENTIAL_NAME = re.compile(
    r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|PRIVATE|COOKIE|KUBECONFIG|AWS_|GOOGLE_|GCP_|AZURE_"
    r"|GITHUB_|GH_|DATABASE_URL|_DSN|_URL|_URI|CONNECTION|MAESTRO_CLOUD",
    re.I,
)
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def clean_env(passed=(), allow_credential=False, source=None):
    """Return (environment, sorted names passed); raise ValueError for a bad or credential-like name."""
    source = os.environ if source is None else source
    for name in passed:
        if not ENV_NAME.fullmatch(name):
            raise ValueError(f"--pass-env {name!r} is not a variable name")
        if CREDENTIAL_NAME.search(name) and not allow_credential:
            raise ValueError(f"--pass-env {name} looks like a credential or a shared target; it is passed only "
                             "with --allow-credential-env, and only after a `decision:` line says why")
    env = {k: v for k, v in source.items() if k in CLEAN_NAMES or k.startswith("LC_")}
    env.update(git_lockdown(source))
    names = sorted(set(passed))
    for name in names:
        if name in source:
            env[name] = source[name]
    env.update(FORCED)
    return env, names


def git_lockdown(source):
    """The variables a private HOME set that switch git's credential helpers off, when source runs in one
    (oracle.py under `run_logged.py --clean-env`): only GIT_TERMINAL_PROMPT=0 and `credential.helper` pairs
    with an empty value pass, so nothing else of a GIT_CONFIG_* list reaches a clean environment."""
    home = source.get("HOME") or ""
    try:
        inside = os.path.dirname(os.path.realpath(home)) == os.path.realpath(
            os.path.join(tempfile.gettempdir(), f"aas-home-{os.getuid()}"))
    except (OSError, ValueError):
        inside = False
    given = str(source.get("GIT_CONFIG_COUNT", ""))
    if not inside or not given.isdigit():
        return {}
    pairs = {}
    for i in range(int(given)):
        if source.get(f"GIT_CONFIG_KEY_{i}", "").lower() != "credential.helper" or source.get(
                f"GIT_CONFIG_VALUE_{i}", None) != "":
            return {}
        pairs.update({f"GIT_CONFIG_KEY_{i}": "credential.helper", f"GIT_CONFIG_VALUE_{i}": ""})
    return {"GIT_CONFIG_COUNT": given, "GIT_TERMINAL_PROMPT": "0", **pairs} if pairs else {}


# ---- the private HOME ----------------------------------------------------------------------------
# Linked from the real HOME into the private one, when they exist: toolchains and caches, no credentials.
HOME_LINKS = (
    ".gradle/caches", ".gradle/wrapper", ".gradle/jdks", ".gradle/native", ".m2/repository", ".m2/wrapper",
    ".ivy2/cache",
    ".cargo/registry", ".cargo/git", ".cargo/bin", ".rustup", "go/pkg/mod",
    ".cache/go-build", ".cache/pip", ".cache/pypoetry", ".cache/yarn", ".cache/pnpm", ".cache/bazel",
    ".cache/ms-playwright", ".cache/uv", ".cache/node/corepack",
    ".npm/_cacache", ".pnpm-store", ".yarn/berry/cache", ".pub-cache",
    ".cocoapods", ".konan", ".android", ".maestro", ".nvm", ".volta", ".asdf", ".tool-versions", ".pyenv",
    ".sdkman", ".rbenv", ".nodenv", ".bun", ".local/share/mise", ".local/share/uv", ".local/bin", ".local/lib",
    "Library/Developer", "Library/Caches", "Library/Android/sdk", "Library/Python",
)
# Never linked or copied, and removed from the private HOME when a command left one there. A --home-allow
# path that is, holds or lies inside one of these needs --allow-credential-env (a big decision).
HOME_CREDENTIALS = (
    ".npmrc", ".netrc", ".aws", ".ssh", ".docker", ".config/gh", ".git-credentials", ".pypirc", ".gem/credentials",
    ".kube",
    ".gitconfig", ".config/git", ".m2/settings.xml", ".m2/settings-security.xml", ".gradle/gradle.properties",
    ".gradle/init.d", ".gradle/init.gradle", ".gradle/init.gradle.kts", ".cargo/credentials",
    ".cargo/credentials.toml", ".cargo/config", ".cargo/config.toml", ".ivy2/.credentials", ".sbt",
    ".pub-cache/credentials.json", ".config/dart", ".gnupg", ".password-store", ".azure", ".config/gcloud", ".oci",
    ".terraform.d", ".terraformrc", ".vault-token", ".yarnrc", ".yarnrc.yml", ".config/pip", ".pip",
    ".config/pnpm", ".composer", ".config/composer", ".config/hub", ".config/glab-cli", ".config/op",
    ".config/mise", ".bundle", ".huggingface", ".claude", ".claude.json", ".gemini", ".grok", ".codex",
    "Library/Keychains", "Library/Application Support", "Library/Cookies",
)
# Kept from gradle.properties only when the key matches none of these (a stricter list than the decision's).
GRADLE_SECRET_KEY = re.compile(r"(?i)(pass|secret|token|cred|auth|apikey|api_key|signing|key|private)")
# Copied from the real git configuration into the private .gitconfig: who commits, and line-ending settings.
GIT_KEYS = re.compile(r"(?i)^(user\.(name|email)|init\.defaultbranch|core\.(autocrlf|eol|longpaths|precomposeunicode)"
                      r"|filter\.lfs\.(clean|smudge|process|required))$")
# A variable that names a directory of one subtree of the private HOME: built from the variable's directory.
HOME_VARS = {"GRADLE_USER_HOME": ".gradle", "CARGO_HOME": ".cargo", "PUB_CACHE": ".pub-cache",
             "XDG_CONFIG_HOME": ".config", "XDG_DATA_HOME": ".local/share"}
REL_PATH = re.compile(r"[A-Za-z0-9._@+-][A-Za-z0-9._@+ -]*(?:/[A-Za-z0-9._@+-][A-Za-z0-9._@+ -]*)*")


def norm_rel(rel):
    """A relative path below HOME, normalised; ValueError for an absolute path, `..`, `~` or an odd character."""
    rel = rel.strip().strip("/")
    if not rel or rel.startswith("~") or os.path.isabs(rel) or not REL_PATH.fullmatch(rel) \
            or any(part in (".", "..") for part in rel.split("/")):
        raise ValueError(f"--home-allow {rel!r} must be a path relative to HOME: no `/` at the start, no `..`, no `~`")
    return rel


def related(a, b):
    """True when a and b are the same path or one lies inside the other."""
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def credential_path(rel):
    """The credential paths of HOME_CREDENTIALS that rel is, holds or lies inside."""
    return [c for c in HOME_CREDENTIALS if related(rel, c)]


def gradle_properties(text):
    """gradle.properties without the logical lines whose key looks secret or whose value holds a credential."""
    out, logical = [], []

    def keep(joined):
        first = joined.lstrip()
        if not first or first[0] in "#!":
            return True
        key = re.split(r"(?<!\\)[=:\s]", first, maxsplit=1)[0]
        return not (GRADLE_SECRET_KEY.search(key) or has_credential(joined) or sec_002("gradle.properties", joined))

    for line in text.splitlines():
        logical.append(line)
        body = line.rstrip("\r")
        if (len(body) - len(body.rstrip("\\"))) % 2 == 1:
            continue                                    # the value goes on in the next line
        joined, logical = "\n".join(logical), []
        if keep(joined):
            out.append(joined)
    if logical and keep("\n".join(logical)):            # a last line that ends in a backslash
        out.append("\n".join(logical))
    return "\n".join(out) + ("\n" if out else "")


def git_value(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


def gitconfig(real_home, source_env):
    """The text of the private .gitconfig: the GIT_KEYS of the real global configuration, nothing else."""
    env = {k: v for k, v in source_env.items() if not k.startswith("GIT_")}
    env["HOME"] = real_home
    try:
        done = subprocess.run(["git", "config", "--global", "-z", "--get-regexp", GIT_KEYS.pattern[4:]],
                              capture_output=True, env=env, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    sections = {}
    for item in done.stdout.decode("utf-8", "replace").split("\0"):
        key, _, value = item.partition("\n")
        if not GIT_KEYS.match(key) or has_credential(value):
            continue
        head, _, name = key.rpartition(".")
        section, _, sub = head.partition(".")
        title = f'[{section} "{sub}"]' if sub else f"[{section}]"
        sections.setdefault(title, []).append(f"\t{name} = {git_value(value)}")
    return "".join(title + "\n" + "\n".join(lines) + "\n" for title, lines in sections.items())


def _private(home, rel):
    """True when no directory on the way from home to home/rel is a link: a write there stays in home."""
    path = home
    for part in rel.split("/")[:-1]:
        path = os.path.join(path, part)
        if os.path.islink(path):
            return False
    return True


def _remove(path):
    """Remove a file, a link or a directory tree at path, never following a link."""
    if os.path.islink(path) or not os.path.isdir(path):
        os.unlink(path)
    else:
        shutil.rmtree(path)


def _write_if_changed(home, rel, text):
    if not _private(home, rel):
        return
    path = os.path.join(home, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        if not os.path.islink(path) and open(path, encoding="utf-8").read() == text:
            return
    except (OSError, UnicodeDecodeError):
        pass
    if os.path.lexists(path):
        _remove(path)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _link(home, rel, src, credential_ok):
    """Make home/rel show src: a link, or, when src holds a credential path, a directory of links without it."""
    if not _private(home, rel):
        return                                          # a wider link above already shows it
    dst = os.path.join(home, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    inside = [] if credential_ok else [c for c in HOME_CREDENTIALS if c.startswith(rel + "/")]
    if not inside or not os.path.isdir(src):
        if os.path.islink(dst):
            if os.readlink(dst) == src:
                return
            os.unlink(dst)
        elif os.path.lexists(dst):
            return                                      # private state a command made there: left alone
        os.symlink(src, dst)
        return
    if os.path.islink(dst):
        os.unlink(dst)
    os.makedirs(dst, exist_ok=True)
    for entry in sorted(os.listdir(src)):
        if f"{rel}/{entry}" not in inside:
            _link(home, f"{rel}/{entry}", os.path.join(src, entry), False)


def _private_root():
    """The per-user directory that holds private HOMEs: <tmp>/aas-home-<uid>, mode 0700, owned by this user."""
    root = os.path.join(tempfile.gettempdir(), f"aas-home-{os.getuid()}")
    try:
        os.mkdir(root, 0o700)
    except FileExistsError:
        pass
    info = os.lstat(root)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() \
            or info.st_mode & 0o077:
        raise OSError(f"{root} is not a private directory of this user")
    return root


def private_home(env, allow=(), allow_credential=False):
    """Build (or bring up to date) the private HOME for the clean environment env; return (changes to env, record).

    The directory is stable for one real HOME, the same subtree sources and the same allowed paths, so a
    build cache, a daemon registry or a lock file under it is found again by the next run. A ValueError is a
    bad --home-allow; an OSError means the directory could not be built."""
    real = os.path.realpath(env.get("HOME") or os.path.expanduser("~"))
    extra, credential = [], []
    for raw in allow:
        rel = norm_rel(raw)
        hits = credential_path(rel)
        if hits and not allow_credential:
            raise ValueError(f"--home-allow {rel} is or holds a credential path ({', '.join(hits)}); it is linked "
                             "only with --allow-credential-env, and only after a big `decision:` line says why")
        if hits:
            credential.append(rel)
        if rel not in extra:
            extra.append(rel)
    sources = {}
    for name, rel in HOME_VARS.items():
        value = env.get(name)
        if value and os.path.isabs(value) and os.path.realpath(value) != os.path.join(real, rel):
            sources[rel] = os.path.realpath(value)
    key = hashlib.sha256("\0".join([real, repr(sorted(sources.items())), repr(sorted(extra)),
                                    repr(sorted(credential))]).encode()).hexdigest()[:16]
    home = os.path.join(_private_root(), key)

    def source_of(rel):
        for top, src in sources.items():
            if rel == top or rel.startswith(top + "/"):
                return os.path.join(src, rel[len(top):].lstrip("/")) if rel != top else src
        return os.path.join(real, rel)

    missing = []
    os.makedirs(home, mode=0o700, exist_ok=True)
    with open(os.path.join(home, ".aas-home.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            for rel in set(HOME_CREDENTIALS) - {".gitconfig", ".gradle/gradle.properties"}:   # rewritten below
                path = os.path.join(home, rel)
                if os.path.lexists(path) and _private(home, rel) and not any(related(rel, c) for c in credential):
                    _remove(path)
            links = [r for r in HOME_LINKS if not any(r == e or r.startswith(e + "/") for e in extra)]
            for rel in links + extra:
                src = source_of(rel)
                if not os.path.lexists(src):
                    if os.path.islink(os.path.join(home, rel)) and _private(home, rel):
                        os.unlink(os.path.join(home, rel))
                    if rel in extra:
                        missing.append(rel)
                    continue
                _link(home, rel, src, rel in credential)
            props = ".gradle/gradle.properties"
            if not any(related(props, c) for c in credential):
                src = source_of(props)
                if os.path.isfile(src):
                    with open(src, encoding="utf-8", errors="replace") as handle:
                        _write_if_changed(home, props, gradle_properties(handle.read()))
                elif os.path.lexists(os.path.join(home, props)) and _private(home, props):
                    _remove(os.path.join(home, props))
            os.makedirs(os.path.join(home, ".gradle"), exist_ok=True)
            if not any(related(".gitconfig", c) for c in credential):
                text = gitconfig(real, env)
                if text:
                    _write_if_changed(home, ".gitconfig", text)
                elif os.path.lexists(os.path.join(home, ".gitconfig")):
                    _remove(os.path.join(home, ".gitconfig"))
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    changes = {"HOME": home, "GRADLE_USER_HOME": os.path.join(home, ".gradle")}
    for name, rel in HOME_VARS.items():
        if name in env and name != "GRADLE_USER_HOME":
            changes[name] = os.path.join(home, rel)
    if not any(related(c, ".gitconfig") or related(c, ".config/git") for c in credential):
        # No credential helper of the system or the user configuration answers for the command.
        given = str(env.get("GIT_CONFIG_COUNT", ""))
        count = int(given) if given.isdigit() else 0
        changes.update({"GIT_CONFIG_COUNT": str(count + 1), f"GIT_CONFIG_KEY_{count}": "credential.helper",
                        f"GIT_CONFIG_VALUE_{count}": "", "GIT_TERMINAL_PROMPT": "0"})
    record = {"mode": "private", "path": home, "allowed": extra, "credential": credential, "missing": missing}
    return changes, record
