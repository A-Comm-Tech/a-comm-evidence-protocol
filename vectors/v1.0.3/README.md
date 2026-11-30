<!-- SPDX-License-Identifier: Apache-2.0 -->
# AEP v1.0.3 conformance vectors

Machine-verifiable vectors per spec §6.3. **Vector (a) is the conformance
gate:** an implementation that does not reproduce its `expected_sha256`
byte-for-byte is non-conformant, regardless of source-code review.

| Class | File | Status |
|---|---|---|
| (a) genesis canonical bytes + SHA-256 | `a-genesis.json` | **Published** (unchanged from rc.2, see below) |
| (b) full 7-artifact chain, every `previous_hash` + Ed25519 signatures + `expected_verification` | `b-chain.json` | **Published** (regenerated once for v1.0.3) |
| (h) JCS canonicalization (NFC, UTF-16 key order incl. a non-BMP member name, integers, verbatim strings) | `h-canonicalization.json` | **Published** (rc.2 cases unchanged, one case added) |
| deterministic Ed25519 test keypair | `keys.json` | **Published** (unchanged from rc.2) |
| (c) to (g), (i) to (m) | none yet | Follow in v1.0.4 |

## What changed from `v1.0.3-rc.2/`

`vectors/v1.0.3-rc.2/` is kept unchanged for reference.

- **(b)** is regenerated once for v1.0.3, with the corrections agreed on
  issues #96 and #97 and the §3.4 policy marker:
  - The empty `GENERIC` delegation artifact (every sub-wrapper `null`) is
    removed, since §3.9.2 requires it to be omitted. The chain now has 7
    artifacts, so every `previous_hash` from the policy artifact onward and
    `sealed_bundle_hash` change.
  - The authorization artifact carries payload-level `captured_at` and
    `idempotency_key`, which §3.6 already requires.
  - Every artifact's hashed `metadata` carries the four §2.7 chain-level
    fields: `chain_id`, `merchant_id`, `session_id_hash`, `spec_version`
    (`aep-1.0.3`). `session_id_hash` is derived per §2.7 from a published
    test token and test salt (stated in the file). §2.7 requires these
    fields for chains at `spec_version` 1.0.3 or later.
  - The policy artifact carries `auto_generated: true` and no `risk_score`,
    as §3.4 specifies for a policy artifact generated without an engine
    evaluation.
  - The file carries an `expected_verification` block with the §5 result a
    verifier must produce (`chain_complete: true`, 7 artifacts verified).
- **(h)** gains the `key-order-non-bmp-utf16` case (COMMENT-ROUND I17): a
  member name outside the BMP, which sorts differently by UTF-16 code unit
  than by code point. The five rc.2 cases are unchanged.
- **(a)** is unchanged from rc.2 (byte-identical). It declares
  `spec_version` `aep-1.0.3-rc.2`, which is earlier than 1.0.3, so the §2.7
  requirement for chain-level fields in hashed `metadata` does not apply to
  it and it stays valid. Its `metadata.spec_version` is inside the hash
  input, so changing it, or adding `chain_id` and `session_id_hash`, would
  change `expected_sha256`. (a) therefore tests canonical bytes and hashing
  only; it is not a §2.7 presence-check vector, and its genesis is not the
  genesis of (b).
- **keys.json** is unchanged from rc.2.
- Classes (c) to (g) and (i) to (m) follow in v1.0.4.

## §2.7 presence check

(b) declares `spec_version` `aep-1.0.3`, so the §2.7 requirements for
1.0.3 or later apply. Every record in (b) passes the §2.7 presence check: `sequence_number` on the
record; `artifact_type`, `actor_type` and `previous_hash` in the hash input;
`captured_at` and `idempotency_key` at the top level of `payload`, with
`captured_at` non-decreasing in `sequence_number` order; the four chain-level
fields in hashed `metadata`; `current_hash` on the record.

## Conventions these vectors pin (byte-level)

- RFC 8785 (JCS) serialization with **NFC normalization of member names and
  string values** (an AEP §4.1 addition beyond stock JCS).
- Member names sort by **UTF-16 code unit** at every nesting level.
- Hash-input `timestamp` is RFC 3339 UTC `Z`, **whole-second precision**.
- Money is **integer minor units** (JSON numbers, never strings).
- `previous_hash` is **inside** the hash input; genesis carries `null`.
- Ed25519 `server_signature` signs the **raw 32 digest bytes**, never the
  `sha256:`+hex string. The test seed in `keys.json` is published so every
  signature is reproducible; it must never be used outside test vectors.

## Regeneration

```
python3 vectors/tools/gen_vectors.py check vectors/v1.0.3-rc.2   # generator reproduces rc.2 (a), (b), (h)
python3 vectors/tools/gen_vectors.py build-v1.0.3                # writes v1.0.3 b-chain.json and the (h) non-BMP case
python3 vectors/tools/gen_vectors.py check vectors/v1.0.3
```

The generator needs Python 3 and the `cryptography` package. `build-v1.0.3`
refuses to write anything unless it first reproduces every rc.2 canonical
byte string, hash, link and signature.
