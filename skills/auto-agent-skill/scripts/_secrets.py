"""Shared by the scripts, not run on its own: what counts as a credential, and the clean environment.

CREDENTIALS is the one list of credential patterns. static_check.py (SEC-001),
build_prompt.py and memory.py all import it, so a line one of them refuses is
refused by all three. A password inside a URL does not count when it is
entirely one placeholder (`${...}`, `$NAME`, `{...}`, `{{...}}`, `%s`,
`%(name)s`, `<...>`).

clean_env() builds the allowlisted environment of `run_logged.py --clean-env`
and of oracle.py: PATH, HOME, the user and locale variables, CI, and the
toolchain locations below, and two Maestro settings. Nothing else of the
caller's environment is passed unless named with --pass-env, and a name that
looks like a credential or a shared target (any MAESTRO_CLOUD_* name among
them) is refused unless the caller also allows it. The clean environment
always holds MAESTRO_CLI_NO_ANALYTICS=1, whatever the caller set or passed,
so a Maestro run sends no analytics.
"""
import os
import re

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
    names = sorted(set(passed))
    for name in names:
        if name in source:
            env[name] = source[name]
    env.update(FORCED)
    return env, names
