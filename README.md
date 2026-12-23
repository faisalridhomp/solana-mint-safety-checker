# solana-mint-safety-checker

Check a Solana token mint's two rug-critical authorities in one command.
No API key, no wallet, no dependencies (Python 3.10+ stdlib only).

- **Mint authority** still active? Supply can be inflated at any time.
- **Freeze authority** still active? Your tokens can be frozen.

The mint account layout is parsed directly from raw account data fetched
over a public JSON-RPC endpoint, including Token-2022 detection.

## Usage

```bash
python3 solana_mint_checker.py So11111111111111111111111111111111111111112
python3 solana_mint_checker.py <mint> --rpc https://api.devnet.solana.com
python3 solana_mint_checker.py <mint> --json
```

## Example output (wrapped SOL, live)

```text
Mint      : So11111111111111111111111111111111111111112
Supply    : 0.000000 (decimals 9)
Mint auth : renounced (fixed supply)
Freeze auth: renounced (cannot freeze)
Program   : SPL Token
Risk score: 0
Verdict   : AMAN
  - mint authority renounced: supply is fixed
  - freeze authority renounced: tokens cannot be frozen
```

Verdicts: `AMAN`, `HATI-HATI`, `JANGAN`, plus `TIDAK DITEMUKAN` /
`BUKAN MINT TOKEN` for bad input.

Note: a verdict is about authorities, not trust. USDC scores `JANGAN`
because Circle keeps mint/freeze authority by design; for an unknown
memecoin the same result means walk away.

## How it works

1. `getAccountInfo` (base64) on the mint address.
2. Verify the account is owned by the SPL Token or Token-2022 program.
3. Parse the 82-byte mint layout: mint authority COption, supply,
   decimals, initialized flag, freeze authority COption.
4. Score and explain in plain language.

## Honest limitations

- Authorities are necessary to check, not sufficient. Liquidity depth,
  holder concentration, mutable metadata and LP lock/burn status are out
  of scope.
- Token-2022 extensions (transfer fees, transfer hooks, permanent
  delegate) are flagged but not decoded.
- `AMAN` means the two authorities are renounced, nothing more.

## Tests

```bash
python3 -m unittest discover tests
```

11 unit tests with fixture mint accounts: renounced/active authorities,
Token-2022, missing account, wrong owner, base58 round-trips.

## License

MIT
