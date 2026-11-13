#!/usr/bin/env python3
"""Request an OceanGraph email code or save an issued token to local .env."""
from pathlib import Path
import argparse
import getpass
import os
import re
import shlex
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--email", required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--send-code", action="store_true")
    action.add_argument("--get-token", action="store_true")
    parser.add_argument("--name", default="OceanGraph user")
    parser.add_argument("--organization", default="")
    parser.add_argument("--use-case", default="Ocean research and forecasting")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT / "OceanGraph/oceangraph/src"))
    from oceangraph.client import OceanGraphClient
    from oceangraph.config import load_config
    client = OceanGraphClient(load_config(env={"OCEANGRAPH_API_BASE_URL": args.base_url,
        "OCEANGRAPH_NETWORK_POLICY": os.environ.get("OCEANGRAPH_NETWORK_POLICY", "online")}))
    if args.send_code:
        result = client.post_json("/api/auth/send-code", {"email": args.email})
    else:
        if args.env_file.is_symlink():
            parser.error("Local configuration must not be a symlink.")
        code = getpass.getpass("Email verification code (hidden): ").strip()
        result = client.post_json("/api/auth/token", {"name": args.name, "email": args.email,
            "organization": args.organization, "useCase": args.use_case, "emailCode": code})
    if result.status_code >= 400:
        parser.exit(2, "API request failed with HTTP " + str(result.status_code) + ".\n")
    if args.send_code:
        print("Verification code requested; check your email.")
        return 0
    token = result.data.get("token") if isinstance(result.data, dict) else None
    if not isinstance(token, str) or not token or any(c in token for c in "\r\n\x00"):
        parser.exit(2, "API response did not contain a valid token.\n")
    text = args.env_file.read_text() if args.env_file.exists() else ""
    for key, value in {"OCEANGRAPH_API_BASE_URL": args.base_url, "OCEANGRAPH_API_KEY": token}.items():
        line = key + "=" + shlex.quote(value)
        pattern = r"(?m)^\s*(?:export\s+)?" + key + r"\s*=.*$"
        text = re.sub(pattern, lambda _: line, text) if re.search(pattern, text) else text.rstrip() + "\n" + line + "\n"
    args.env_file.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".oceangraph-env-", dir=args.env_file.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
        os.replace(temporary, args.env_file)
    finally:
        Path(temporary).unlink(missing_ok=True)
    print("API address and token saved to local configuration; token hidden.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
