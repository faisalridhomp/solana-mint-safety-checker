#!/usr/bin/env python3
"""Solana mint safety checker.

Fetches a mint account over a public Solana JSON-RPC endpoint, parses the
SPL Token mint layout directly, and answers the two questions that decide
most rug risk:

- Can someone still mint new supply?   (mint authority)
- Can someone freeze your tokens?      (freeze authority)

Stdlib only. No API key, no wallet, read-only RPC calls.

Authority checks are necessary, not sufficient: liquidity, holder
concentration, metadata mutability and Token-2022 extensions also matter
and are out of scope here.
"""

from __future__ import annotations

import argparse
import base64
import json
import struct
import sys
import urllib.request

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
MINT_ACCOUNT_SIZE = 82

_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(raw: bytes) -> str:
    if not raw:
        return ""
    zeros = len(raw) - len(raw.lstrip(b"\x00"))
    number = int.from_bytes(raw, "big")
    encoded = ""
    while number:
        number, rem = divmod(number, 58)
        encoded = _B58_ALPHABET[rem] + encoded
    return "1" * zeros + encoded


def b58decode(text: str) -> bytes:
    number = 0
    for char in text:
        if char not in _B58_ALPHABET:
            raise ValueError(f"invalid base58 character: {char!r}")
        number = number * 58 + _B58_ALPHABET.index(char)
    zeros = len(text) - len(text.lstrip("1"))
    body = number.to_bytes((number.bit_length() + 7) // 8, "big") if number else b""
    return b"\x00" * zeros + body


def parse_mint(data: bytes) -> dict:
    """Parse the 82-byte SPL Token mint account layout.

    Layout: mint_authority COption<Pubkey> (4 + 32), supply u64,
    decimals u8, is_initialized bool, freeze_authority COption<Pubkey> (4 + 32).
    """
    if len(data) < MINT_ACCOUNT_SIZE:
        raise ValueError(
            f"account data too short for a mint ({len(data)} bytes, need 82)"
        )
    mint_auth_tag = struct.unpack_from("<I", data, 0)[0]
    mint_authority = b58encode(data[4:36]) if mint_auth_tag == 1 else None
    supply = struct.unpack_from("<Q", data, 36)[0]
    decimals = data[44]
    is_initialized = data[45] != 0
    freeze_auth_tag = struct.unpack_from("<I", data, 46)[0]
    freeze_authority = b58encode(data[50:82]) if freeze_auth_tag == 1 else None
    return {
        "mint_authority": mint_authority,
        "freeze_authority": freeze_authority,
        "supply_raw": supply,
        "decimals": decimals,
        "supply": supply / (10 ** decimals) if decimals else float(supply),
        "is_initialized": is_initialized,
    }


def rpc_call(rpc_url: str, method: str, params: list, timeout: float = 20.0):
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    ).encode()
    request = urllib.request.Request(
        rpc_url, data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "solana-mint-checker/1.0"},
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler(urllib.request.getproxies())
    )
    with opener.open(request, timeout=timeout) as response:
        body = json.loads(response.read().decode())
    if "error" in body:
        raise RuntimeError(f"RPC error on {method}: {body['error']}")
    return body["result"]


def check(mint: str, rpc_url: str = DEFAULT_RPC, call=None) -> dict:
    """Check one mint address. `call(method, params)` is injectable for tests."""
    if call is None:
        def call(method, params):  # noqa: E731
            return rpc_call(rpc_url, method, params)

    mint = mint.strip()
    raw_key = b58decode(mint)
    if len(raw_key) != 32:
        raise ValueError(f"not a Solana address (decoded {len(raw_key)} bytes)")

    result = call("getAccountInfo", [mint, {"encoding": "base64"}])
    value = (result or {}).get("value")
    report: dict = {
        "mint": mint,
        "rpc": rpc_url,
        "exists": value is not None,
        "verdict": "",
        "reasons": [],
    }
    if value is None:
        report["verdict"] = "TIDAK DITEMUKAN"
        report["reasons"].append("mint account does not exist on this cluster")
        return report

    owner = value.get("owner")
    report["owner_program"] = owner
    data = base64.b64decode(value["data"][0])
    if owner not in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM):
        report["verdict"] = "BUKAN MINT TOKEN"
        report["reasons"].append(f"account is owned by {owner}, not the token program")
        return report

    parsed = parse_mint(data)
    report.update(parsed)
    report["token_2022"] = owner == TOKEN_2022_PROGRAM

    score = 0
    if parsed["mint_authority"]:
        score += 2
        report["reasons"].append(
            f"mint authority still active ({parsed['mint_authority']}): "
            "supply can be inflated at any time"
        )
    else:
        report["reasons"].append("mint authority renounced: supply is fixed")
    if parsed["freeze_authority"]:
        score += 2
        report["reasons"].append(
            f"freeze authority still active ({parsed['freeze_authority']}): "
            "your tokens can be frozen"
        )
    else:
        report["reasons"].append("freeze authority renounced: tokens cannot be frozen")
    if report["token_2022"]:
        score += 1
        report["reasons"].append(
            "Token-2022 mint: check extensions (transfer fee/hook) separately"
        )
    if not parsed["is_initialized"]:
        score += 2
        report["reasons"].append("mint account is not initialized")

    report["risk_score"] = score
    if score >= 4:
        report["verdict"] = "JANGAN"
    elif score >= 1:
        report["verdict"] = "HATI-HATI"
    else:
        report["verdict"] = "AMAN"
    return report


def format_report(report: dict) -> str:
    lines = [f"Mint      : {report['mint']}"]
    if report.get("exists") and "supply" in report:
        lines += [
            f"Supply    : {report['supply']:,.6f} (decimals {report['decimals']})",
            f"Mint auth : {report['mint_authority'] or 'renounced (fixed supply)'}",
            f"Freeze auth: {report['freeze_authority'] or 'renounced (cannot freeze)'}",
            f"Program   : {'Token-2022' if report.get('token_2022') else 'SPL Token'}",
            f"Risk score: {report['risk_score']}",
        ]
    lines.append(f"Verdict   : {report['verdict']}")
    for reason in report["reasons"]:
        lines.append(f"  - {reason}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check a Solana mint's mint/freeze authorities."
    )
    parser.add_argument("mint", help="mint address (base58)")
    parser.add_argument("--rpc", default=DEFAULT_RPC,
                        help=f"Solana JSON-RPC endpoint (default {DEFAULT_RPC})")
    parser.add_argument("--json", action="store_true", help="output JSON")
    args = parser.parse_args(argv)
    try:
        report = check(args.mint, args.rpc)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2) if args.json else format_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
