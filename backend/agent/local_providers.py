"""Optional OpenAI-compatible providers, local by default and cloud opt-in.

Ollama remains the default. A user may register extra endpoints (llama.cpp,
LM Studio, vLLM on loopback, or an explicitly opted-in cloud API) in
~/.murmur-ai/local_endpoints.json. Loopback is the default; a remote base URL
is accepted only with ``cloud: true`` in that file, and an API key is read from
the local secret vault at call time rather than stored in the config.

Provider presets offer pre-configured base URLs for popular OpenAI-compatible
endpoints (Anthropic Claude, OpenAI ChatGPT, Google Gemini, Mistral, OpenRouter,
LLM7.io, and custom). Selecting a preset fills in the base URL; the user still
supplies their own API key and must explicitly opt in to cloud mode.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger("murmur_ai.agent.local_providers")

DEFAULT_ENDPOINTS_PATH = Path.home() / ".murmur-ai" / "local_endpoints.json"
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_SAFE_MODEL = re.compile(r"^[A-Za-z0-9._:/-]{1,120}$")
_SAFE_REF = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}

# Private/reserved IP ranges that must never be contacted even for cloud
# providers (SSRF protection). Covers RFC 1918, loopback, link-local,
# and other reserved ranges.
_PRIVATE_NETWORKS = [
    ipaddress.ip_network("0.0.0.0/8"),      # "this" network
    ipaddress.ip_network("10.0.0.0/8"),     # RFC 1918 private
    ipaddress.ip_network("100.64.0.0/10"),  # CGN
    ipaddress.ip_network("127.0.0.0/8"),    # loopback
    ipaddress.ip_network("169.254.0.0/16"), # link-local / AWS metadata
    ipaddress.ip_network("172.16.0.0/12"),  # RFC 1918 private
    ipaddress.ip_network("192.0.0.0/24"),   # IETF protocol assignments
    ipaddress.ip_network("192.0.2.0/24"),   # TEST-NET
    ipaddress.ip_network("192.88.99.0/24"), # 6to4 relay anycast
    ipaddress.ip_network("192.168.0.0/16"), # RFC 1918 private
    ipaddress.ip_network("198.18.0.0/15"),  # benchmarking
    ipaddress.ip_network("198.51.100.0/24"),# TEST-NET
    ipaddress.ip_network("203.0.113.0/24"), # TEST-NET
    ipaddress.ip_network("224.0.0.0/4"),    # multicast
    ipaddress.ip_network("240.0.0.0/4"),    # reserved
    ipaddress.ip_network("255.255.255.255/32"), # limited broadcast
    ipaddress.ip_network("::1/128"),        # IPv6 loopback
    ipaddress.ip_network("fc00::/7"),       # IPv6 unique local
    ipaddress.ip_network("fe80::/10"),      # IPv6 link-local
    ipaddress.ip_network("ff00::/8"),       # IPv6 multicast
]


def _is_private_host(hostname: str) -> bool:
    """True when the hostname resolves to a private/reserved IP address.

    Blocks SSRF attempts against loopback, link-local, RFC 1918 and
    other reserved ranges even when the caller opts in to cloud mode.
    """
    try:
        import socket
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except (socket.gaierror, OSError, ValueError):
        # Can't resolve: treat conservatively as not private (the URL
        # validation will still reject malformed hosts elsewhere).
        return False
    for _family, _type, _proto, _canon, sockaddr in infos:
        try:
            addr = ipaddress.ip_address(str(sockaddr[0]))
        except ValueError:
            continue
        if any(addr in net for net in _PRIVATE_NETWORKS):
            return True
    return False

# Preset provider templates. base_url is the OpenAI-compatible chat endpoint.
# cloud=True because these are external services; data leaves the machine.
PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "anthropic-claude": {
        "label": "Anthropic Claude",
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-3-5-sonnet-20241022",
        "cloud": True,
        "hint": "Sends prompts and files to Anthropic. Requires an Anthropic API key.",
    },
    "openai-chatgpt": {
        "label": "OpenAI ChatGPT",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o",
        "cloud": True,
        "hint": "Sends prompts and files to OpenAI. Requires an OpenAI API key.",
    },
    "google-gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-1.5-pro",
        "cloud": True,
        "hint": "Sends prompts and files to Google. Requires a Google API key.",
    },
    "mistral": {
        "label": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-large-latest",
        "cloud": True,
        "hint": "Sends prompts and files to Mistral. Requires a Mistral API key.",
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "anthropic/claude-3.5-sonnet",
        "cloud": True,
        "hint": "Routes through OpenRouter to many models. Requires an OpenRouter API key.",
    },
    "llm7io": {
        "label": "LLM7.io",
        "base_url": "https://llm7.io/v1",
        "model": "gpt-4o",
        "cloud": True,
        "hint": "Sends prompts and files to LLM7.io. Requires an API key.",
    },
    "custom": {
        "label": "Custom OpenAI-compatible",
        "base_url": "",
        "model": "",
        "cloud": False,
        "hint": "Any OpenAI-compatible endpoint. Loopback by default; remote https requires cloud opt-in.",
    },
}


def list_provider_presets() -> list[dict[str, Any]]:
    """Return preset templates for the Settings UI.

    Each entry includes name, label, base_url, model, cloud flag and hint.
    API keys are never included.
    """
    return [
        {
            "name": name,
            "label": info["label"],
            "base_url": info["base_url"],
            "model": info["model"],
            "cloud": info["cloud"],
            "hint": info["hint"],
        }
        for name, info in sorted(PROVIDER_PRESETS.items())
    ]


def register_from_preset(
    preset_name: str,
    api_key: str,
    path: Path | None = None,
) -> dict[str, Any]:
    """Register a provider from a preset with a user-supplied API key.

    The preset's base_url and model are used; the API key is stored in the
    local secret vault under ``provider:<preset_name>``.
    """
    if preset_name not in PROVIDER_PRESETS:
        return {"ok": False, "error": f"Unknown preset: {preset_name}"}
    info = PROVIDER_PRESETS[preset_name]
    return register_provider(
        name=preset_name,
        base_url=str(info["base_url"]),
        model=str(info["model"]),
        cloud=bool(info["cloud"]),
        api_key=api_key,
        path=path,
    )


def is_local_url(url: str) -> bool:
    """True only for credential-free http(s) URLs on loopback."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if parsed.username or parsed.password:
        return False
    return (parsed.hostname or "").lower() in _LOOPBACK


def is_allowed_url(url: str, cloud: bool = False) -> bool:
    """Loopback for local providers; https remote URLs only when cloud is on.

    Cloud URLs are additionally checked against private/reserved IP ranges
    to block server-side request forgery (SSRF).
    """
    if not cloud:
        return is_local_url(url)
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return False
    hostname = parsed.hostname or ""
    if not hostname or hostname.lower() in _LOOPBACK:
        return False
    if _is_private_host(hostname):
        return False
    return True


@dataclass(frozen=True)
class LocalEndpoint:
    name: str
    base_url: str
    model: str
    cloud: bool = False
    api_key_ref: str = ""

    def __post_init__(self) -> None:
        if not _SAFE_NAME.match(self.name):
            raise ValueError(f"Unsafe provider name: {self.name!r}")
        if not _SAFE_MODEL.match(self.model):
            raise ValueError(f"Unsafe model name: {self.model!r}")
        if not is_allowed_url(self.base_url, self.cloud):
            raise ValueError(
                "Local providers must use credential-free loopback http(s); "
                "cloud providers must use an https URL without embedded credentials"
            )
        if self.api_key_ref and not _SAFE_REF.match(self.api_key_ref):
            raise ValueError("Unsafe API key reference")

    def chat(
        self,
        messages: list[dict[str, str]],
        tools: list[dict] | None = None,
        client: Any = None,
    ) -> dict[str, Any]:
        import httpx

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools

        headers: dict[str, str] = {}
        if self.cloud and self.api_key_ref:
            from security.secret_vault import get_secret

            key = get_secret(self.api_key_ref)
            if key:
                headers["Authorization"] = f"Bearer {key}"

        client = client or httpx.Client(
            timeout=float(os.getenv("MURMUR_REQUEST_TIMEOUT", "120")),
            headers=headers,
        )
        response = client.post(self.base_url.rstrip("/") + "/chat/completions", json=payload)
        response.raise_for_status()
        return self.parse_response(response.json())

    @staticmethod
    def parse_response(data: dict[str, Any]) -> dict[str, Any]:
        """Map an OpenAI-style reply into the shape Brain._chat expects."""
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        calls: list[dict] = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            arguments = function.get("arguments", "{}")
            if not isinstance(arguments, str):
                arguments = json.dumps(arguments)
            calls.append({"function": {"name": function.get("name", ""), "arguments": arguments}})
        return {
            "message": {"content": message.get("content") or "", "tool_calls": calls},
            "error": data.get("error"),
        }


def _read_entries(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read provider config %s: %s", path, exc)
        return []
    raw = data.get("endpoints", []) if isinstance(data, dict) else []
    return raw if isinstance(raw, list) else []


def _write_entries(path: Path, entries: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"endpoints": entries}, indent=2), encoding="utf-8")


def load_endpoints(path: Path | None = None) -> dict[str, LocalEndpoint]:
    """Read and validate registered providers; unsafe entries are skipped."""
    endpoints: dict[str, LocalEndpoint] = {}
    for entry in _read_entries(Path(path) if path else DEFAULT_ENDPOINTS_PATH):
        if not isinstance(entry, dict):
            continue
        try:
            endpoint = LocalEndpoint(
                name=str(entry.get("name", "")),
                base_url=str(entry.get("base_url", "")),
                model=str(entry.get("model", "")),
                cloud=bool(entry.get("cloud", False)),
                api_key_ref=str(entry.get("api_key_ref", "") or ""),
            )
        except ValueError as exc:
            logger.warning("Skipping unsafe provider: %s", exc)
            continue
        endpoints[endpoint.name] = endpoint
    return endpoints


def list_providers(path: Path | None = None) -> list[dict[str, Any]]:
    """Sanitized provider list for Settings; never includes an API key."""
    from security.secret_vault import secret_state

    result = []
    for entry in _read_entries(Path(path) if path else DEFAULT_ENDPOINTS_PATH):
        if not isinstance(entry, dict):
            continue
        ref = str(entry.get("api_key_ref", "") or "")
        result.append({
            "name": str(entry.get("name", "")),
            "base_url": str(entry.get("base_url", "")),
            "model": str(entry.get("model", "")),
            "cloud": bool(entry.get("cloud", False)),
            "api_key_ref": ref,
            "key_configured": bool(ref) and secret_state(ref) == "configured",
        })
    return result


def register_provider(
    name: str,
    base_url: str,
    model: str,
    cloud: bool = False,
    api_key: str = "",
    path: Path | None = None,
) -> dict[str, Any]:
    """Validate and save a provider. Cloud use is explicit; keys go to the vault."""
    endpoint = LocalEndpoint(
        name=name, base_url=base_url, model=model, cloud=cloud,
        api_key_ref=f"provider:{name}" if cloud and api_key else "",
    )
    target = Path(path) if path else DEFAULT_ENDPOINTS_PATH
    entries = [e for e in _read_entries(target) if isinstance(e, dict) and e.get("name") != name]
    entries.append({
        "name": endpoint.name,
        "base_url": endpoint.base_url,
        "model": endpoint.model,
        "cloud": endpoint.cloud,
        "api_key_ref": endpoint.api_key_ref,
    })
    _write_entries(target, entries)
    if cloud and api_key:
        from security.secret_vault import set_secret

        set_secret(f"provider:{name}", api_key)
    return {
        "name": endpoint.name,
        "base_url": endpoint.base_url,
        "model": endpoint.model,
        "cloud": endpoint.cloud,
        "api_key_ref": endpoint.api_key_ref,
        "key_configured": bool(endpoint.api_key_ref),
    }


def remove_provider(name: str, path: Path | None = None) -> bool:
    target = Path(path) if path else DEFAULT_ENDPOINTS_PATH
    entries = [
        e for e in _read_entries(target)
        if not (isinstance(e, dict) and e.get("name") == name)
    ]
    _write_entries(target, entries)
    return True
