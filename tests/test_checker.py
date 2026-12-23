"""Unit tests with fixture mint accounts. Run: python3 -m unittest discover tests"""

import base64
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from solana_mint_checker import (  # noqa: E402
    TOKEN_2022_PROGRAM,
    TOKEN_PROGRAM,
    b58decode,
    b58encode,
    check,
    parse_mint,
)

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
AUTHORITY = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"  # arbitrary pubkey fixture


def build_mint(mint_authority=None, freeze_authority=None,
               supply=1_000_000_000, decimals=6, initialized=True) -> bytes:
    data = bytearray(82)
    if mint_authority:
        struct.pack_into("<I", data, 0, 1)
        data[4:36] = b58decode(mint_authority)
    struct.pack_into("<Q", data, 36, supply)
    data[44] = decimals
    data[45] = 1 if initialized else 0
    if freeze_authority:
        struct.pack_into("<I", data, 46, 1)
        data[50:82] = b58decode(freeze_authority)
    return bytes(data)


def fake_call(data: bytes | None, owner: str = TOKEN_PROGRAM):
    def call(method, params):
        assert method == "getAccountInfo"
        if data is None:
            return {"value": None}
        return {"value": {
            "owner": owner,
            "data": [base64.b64encode(data).decode(), "base64"],
            "lamports": 1461600,
        }}
    return call


class Base58Test(unittest.TestCase):
    def test_roundtrip(self):
        raw = b58decode(USDC_MINT)
        self.assertEqual(len(raw), 32)
        self.assertEqual(b58encode(raw), USDC_MINT)

    def test_leading_ones(self):
        self.assertEqual(b58encode(b"\x00" * 32), "1" * 32)
        self.assertEqual(b58decode("1" * 32), b"\x00" * 32)


class ParseMintTest(unittest.TestCase):
    def test_renounced_authorities(self):
        parsed = parse_mint(build_mint())
        self.assertIsNone(parsed["mint_authority"])
        self.assertIsNone(parsed["freeze_authority"])
        self.assertEqual(parsed["decimals"], 6)
        self.assertEqual(parsed["supply"], 1000.0)

    def test_active_authorities(self):
        parsed = parse_mint(build_mint(AUTHORITY, AUTHORITY))
        self.assertEqual(parsed["mint_authority"], AUTHORITY)
        self.assertEqual(parsed["freeze_authority"], AUTHORITY)


class CheckTest(unittest.TestCase):
    def test_fully_renounced_is_aman(self):
        report = check(USDC_MINT, call=fake_call(build_mint()))
        self.assertEqual(report["verdict"], "AMAN")
        self.assertEqual(report["risk_score"], 0)

    def test_both_authorities_active_is_jangan(self):
        report = check(USDC_MINT, call=fake_call(build_mint(AUTHORITY, AUTHORITY)))
        self.assertEqual(report["verdict"], "JANGAN")

    def test_mint_authority_only_is_hati_hati(self):
        report = check(USDC_MINT, call=fake_call(build_mint(AUTHORITY, None)))
        self.assertEqual(report["verdict"], "HATI-HATI")

    def test_token_2022_flagged(self):
        report = check(USDC_MINT,
                       call=fake_call(build_mint(), owner=TOKEN_2022_PROGRAM))
        self.assertTrue(report["token_2022"])
        self.assertEqual(report["verdict"], "HATI-HATI")

    def test_missing_account(self):
        report = check(USDC_MINT, call=fake_call(None))
        self.assertEqual(report["verdict"], "TIDAK DITEMUKAN")

    def test_wrong_owner(self):
        report = check(USDC_MINT,
                       call=fake_call(build_mint(), owner="11111111111111111111111111111111"))
        self.assertEqual(report["verdict"], "BUKAN MINT TOKEN")

    def test_bad_address(self):
        with self.assertRaises(ValueError):
            check("not base58!!", call=fake_call(None))


if __name__ == "__main__":
    unittest.main()
