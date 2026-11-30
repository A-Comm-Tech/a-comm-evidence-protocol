#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""AEP conformance vector generator and checker.

Usage:
    python3 vectors/tools/gen_vectors.py check  <vector-dir>   # re-verify a published vector set
    python3 vectors/tools/gen_vectors.py build-v1.0.3           # regenerate vectors/v1.0.3/b-chain.json

`check` recomputes, from each vector's `hash_input` alone, the canonical bytes
(RFC 8785 JCS + NFC, member names sorted by UTF-16 code unit, spec section 4.1),
the SHA-256 `current_hash`, every `previous_hash` link and every Ed25519
`server_signature` (over the raw 32 digest bytes, spec section 4.3), and fails
loudly on any byte difference. Run it against vectors/v1.0.3-rc.2 before
`build-v1.0.3` to confirm the generator reproduces the published vectors.

`build-v1.0.3` derives vectors/v1.0.3/b-chain.json from the rc.2 vector (b)
hash inputs with the corrections agreed on issues #96 and #97:
  * the empty GENERIC delegation artifact is removed (section 3.9.2), so the
    chain has 7 artifacts and every later previous_hash moves;
  * the authorization artifact gains payload-level captured_at and
    idempotency_key (section 3.6 already requires both);
  * every artifact's hashed metadata carries chain_id and session_id_hash next
    to merchant_id and spec_version (section 2.7, COMMENT-ROUND I3; required
    for spec_version 1.0.3 or later);
  * the policy artifact is marked auto_generated: true and carries no
    risk_score (section 3.4);
  * spec_version becomes "aep-1.0.3".

Vector (a) is not rebuilt: it declares aep-1.0.3-rc.2, which is earlier than
1.0.3, so it stays byte-identical to rc.2.

Only the Python standard library and `cryptography` are required.
The Ed25519 seed in keys.json is a published TEST key. Never use it elsewhere.
"""

import base64
import copy
import hashlib
import hmac
import json
import os
import sys
import unicodedata

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

HERE = os.path.dirname(os.path.abspath(__file__))
VECTORS = os.path.dirname(HERE)

# ---------------------------------------------------------------- canonical JSON


def _utf16_key(s):
    """Sort key: the member name as a sequence of UTF-16 code units (RFC 8785 3.2.3)."""
    return s.encode("utf-16-be")


def _string(s):
    s = unicodedata.normalize("NFC", s)
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 0x20:
            out.append("\\u%04x" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def canonicalize(value):
    """RFC 8785 serialization with the AEP 4.1 NFC rule on names and string values.

    Numbers must be integers (AEP 4.1 integer constraint); floats are rejected.
    """
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        raise ValueError("AEP hash input numbers MUST be integers (4.1): %r" % value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, list):
        return "[" + ",".join(canonicalize(v) for v in value) + "]"
    if isinstance(value, dict):
        items = {}
        for k, v in value.items():
            nk = unicodedata.normalize("NFC", k)
            if nk in items:
                raise ValueError("duplicate member name after NFC: %r" % nk)
            items[nk] = v
        keys = sorted(items, key=_utf16_key)
        return "{" + ",".join(_string(k) + ":" + canonicalize(items[k]) for k in keys) + "}"
    raise TypeError("unsupported JSON type: %r" % type(value))


def digest(canonical):
    return hashlib.sha256(canonical.encode("utf-8")).digest()


def hash_str(raw):
    return "sha256:" + raw.hex()


# ---------------------------------------------------------------- keys


def load_keys(path):
    k = json.load(open(path, encoding="utf-8"))
    seed = base64.b64decode(k["seed_base64"])
    sk = Ed25519PrivateKey.from_private_bytes(seed)
    pk_raw = sk.public_key().public_bytes_raw()
    if base64.b64encode(pk_raw).decode() != k["public_key_base64"]:
        raise SystemExit("keys.json: public key does not match seed")
    return sk, Ed25519PublicKey.from_public_bytes(pk_raw), k["public_key_base64"]


# ---------------------------------------------------------------- check


class Fail(Exception):
    pass


def _expect(cond, msg):
    if not cond:
        raise Fail(msg)


def check_artifact(art, pk, expected_prev):
    hi = art["hash_input"]
    canon = canonicalize(hi)
    _expect(canon == art["canonical_json"], "seq %s canonical_json differs" % art["sequence_number"])
    raw = digest(canon)
    _expect(hash_str(raw) == art["current_hash"], "seq %s current_hash differs" % art["sequence_number"])
    _expect(hi["previous_hash"] == expected_prev, "seq %s previous_hash link broken" % art["sequence_number"])
    pk.verify(base64.b64decode(art["server_signature"]), raw)  # raises on failure
    return art["current_hash"]


def check_dir(d):
    sk, pk, pk_b64 = load_keys(os.path.join(d, "keys.json"))
    # (a)
    a = json.load(open(os.path.join(d, "a-genesis.json"), encoding="utf-8"))
    canon = canonicalize(a["hash_input"])
    _expect(canon == a["canonical_json"], "(a) canonical_json differs")
    _expect(len(canon.encode("utf-8")) == a["canonical_utf8_length_bytes"], "(a) byte length differs")
    _expect(hash_str(digest(canon)) == a["expected_sha256"], "(a) expected_sha256 differs")
    print("(a) ok  %s" % a["expected_sha256"])
    # (b)
    b = json.load(open(os.path.join(d, "b-chain.json"), encoding="utf-8"))
    _expect(b["ed25519_public_key_base64"] == pk_b64, "(b) public key differs from keys.json")
    prev = None
    for i, art in enumerate(b["artifacts"], start=1):
        _expect(art["sequence_number"] == i, "(b) sequence_number gap at %d" % i)
        _expect(art["artifact_type"] == art["hash_input"]["artifact_type"], "(b) artifact_type mismatch")
        # deterministic Ed25519: re-signing must reproduce the published bytes
        resig = base64.b64encode(sk.sign(digest(art["canonical_json"]))).decode()
        _expect(resig == art["server_signature"], "(b) seq %d signature not reproducible" % i)
        prev = check_artifact(art, pk, prev)
    auth = [x for x in b["artifacts"] if x["artifact_type"] == "authorization"]
    _expect(len(auth) == 1 and auth[0]["current_hash"] == b["sealed_bundle_hash"], "(b) sealed_bundle_hash is not the authorization current_hash")
    print("(b) ok  %d artifacts, seal %s" % (len(b["artifacts"]), b["sealed_bundle_hash"]))
    # (h)
    h = json.load(open(os.path.join(d, "h-canonicalization.json"), encoding="utf-8"))
    for case in h["cases"]:
        for inp in case["inputs"]:
            c = canonicalize(inp)
            _expect(c == case["expected_canonical"], "(h) %s canonical differs" % case["name"])
            _expect(hash_str(digest(c)) == case["expected_sha256"], "(h) %s hash differs" % case["name"])
    print("(h) ok  %d cases" % len(h["cases"]))
    return b


# ---------------------------------------------------------------- build v1.0.3

SPEC_VERSION = "aep-1.0.3"
CHAIN_ID = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
# session_id_hash per spec 2.7 derivation, with a published TEST salt and token.
SESSION_SALT = b"aep-vector-test-salt"
SESSION_TOKEN = "vec-session-001"
AUTH_IDEMPOTENCY_KEY = "vec-authorization-001"


def session_id_hash():
    return "sha256:" + hmac.new(SESSION_SALT, SESSION_TOKEN.encode("utf-8"), hashlib.sha256).hexdigest()


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def build_v103():
    src = os.path.join(VECTORS, "v1.0.3-rc.2")
    out = os.path.join(VECTORS, "v1.0.3")
    rc2 = check_dir(src)  # refuse to build unless the generator reproduces rc.2
    sk, pk, pk_b64 = load_keys(os.path.join(out, "keys.json"))
    sid = session_id_hash()

    inputs = []
    for art in rc2["artifacts"]:
        hi = copy.deepcopy(art["hash_input"])
        if hi["artifact_type"] == "delegation":
            # #96: protocol GENERIC with every sub-wrapper null MUST be omitted (3.9.2)
            pm = hi["payload"]["protocol_metadata"]
            assert pm["protocol"] == "GENERIC"
            assert all(v is None for k, v in pm.items() if k not in ("protocol", "protocol_version", "captured_at"))
            continue
        if hi["artifact_type"] == "policy":
            # 3.4: an engine-less policy artifact is marked auto_generated and carries no risk_score
            pl = hi["payload"]
            assert "auto_generated" not in pl
            hi["payload"] = {}
            for k, v in pl.items():
                if k == "risk_score":
                    hi["payload"]["auto_generated"] = True
                    continue
                hi["payload"][k] = v
            assert hi["payload"].get("auto_generated") is True
        if hi["artifact_type"] == "authorization":
            # #97: 3.6 requires payload-level captured_at and idempotency_key
            hi["payload"]["captured_at"] = hi["payload"]["authorized_at"]
            hi["payload"]["idempotency_key"] = AUTH_IDEMPOTENCY_KEY
        # #97 / I3: chain-level fields inside hashed metadata on every artifact
        hi["metadata"] = {
            "merchant_id": hi["metadata"]["merchant_id"],
            "spec_version": SPEC_VERSION,
            "chain_id": CHAIN_ID,
            "session_id_hash": sid,
        }
        inputs.append(hi)

    artifacts = []
    prev = None
    for i, hi in enumerate(inputs, start=1):
        hi["previous_hash"] = prev
        canon = canonicalize(hi)
        raw = digest(canon)
        cur = hash_str(raw)
        artifacts.append({
            "sequence_number": i,
            "artifact_type": hi["artifact_type"],
            "hash_input": hi,
            "canonical_json": canon,
            "current_hash": cur,
            "server_signature": base64.b64encode(sk.sign(raw)).decode(),
        })
        prev = cur

    # 2.7 presence check on every record, and captured_at monotonic in sequence_number order
    last = ""
    for a in artifacts:
        hi = a["hash_input"]
        for f in ("artifact_type", "actor_type", "previous_hash"):
            assert f in hi
        for f in ("captured_at", "idempotency_key"):
            assert f in hi["payload"], (a["sequence_number"], f)
        for f in ("chain_id", "merchant_id", "session_id_hash", "spec_version"):
            assert f in hi["metadata"], (a["sequence_number"], f)
        assert hi["payload"]["captured_at"] >= last
        last = hi["payload"]["captured_at"]

    seal = [a for a in artifacts if a["artifact_type"] == "authorization"][0]["current_hash"]
    b = {
        "description": (
            "Vector (b): full 7-artifact ai_referral_agent_session chain (protocol GENERIC, no delegation "
            "artifact per 3.9.2). Each artifact shows its hash input (previous_hash included), canonical bytes, "
            "current_hash, and Ed25519 server_signature over the RAW 32 digest bytes (4.3). The seal is the "
            "authorization artifact current_hash (2.5). Every record carries the 2.7 fields: chain_id, merchant_id, "
            "session_id_hash and spec_version in hashed metadata, and captured_at and idempotency_key at the top "
            "level of payload. session_id_hash is HMAC-SHA256 (2.7) of the test token 'vec-session-001' under the "
            "test salt 'aep-vector-test-salt'. expected_verification gives the section 5 result a verifier must produce."
        ),
        "spec_version": SPEC_VERSION,
        "transaction_type": "ai_referral_agent_session",
        "ed25519_public_key_base64": pk_b64,
        "sealed_bundle_hash": seal,
        "expected_verification": {
            "valid": True,
            "hash_chain_intact": True,
            "signatures_valid": True,
            "chain_complete": True,
            "artifacts_verified": len(artifacts),
        },
        "artifacts": artifacts,
    }
    path = os.path.join(out, "b-chain.json")
    write_json(path, b)
    print("wrote %s (%d artifacts, seal %s)" % (path, len(artifacts), seal))
    add_non_bmp_case(os.path.join(out, "h-canonicalization.json"))
    check_dir(out)


NON_BMP_CASE_NAME = "key-order-non-bmp-utf16"


def add_non_bmp_case(path):
    """I17: a member name outside the BMP sorts by its leading surrogate (D800-DBFF),
    below U+E000..U+FFFF. Code-point order gives the opposite result."""
    h = json.load(open(path, encoding="utf-8"))
    h["cases"] = [c for c in h["cases"] if c["name"] != NON_BMP_CASE_NAME]
    inp = {"": 1, "\U0001f600": 2}
    canon = canonicalize(inp)
    assert canon.index("\U0001f600") < canon.index("")
    h["cases"].append({
        "name": NON_BMP_CASE_NAME,
        "description": (
            "Member names outside the BMP sort by UTF-16 code unit (RFC 8785): U+1F600 is encoded as the "
            "surrogate pair D83D DE00, and D83D sorts below U+E000. Sorting by code point gives the opposite "
            "order and a different hash (4.1)."
        ),
        "inputs": [inp],
        "expected_canonical": canon,
        "expected_sha256": hash_str(digest(canon)),
        "all_inputs_must_match": False,
    })
    write_json(path, h)
    print("wrote %s (%d cases)" % (path, len(h["cases"])))


def main(argv):
    if len(argv) >= 2 and argv[1] == "check":
        d = argv[2] if len(argv) > 2 else os.path.join(VECTORS, "v1.0.3")
        try:
            check_dir(d)
        except Fail as e:
            raise SystemExit("FAIL: %s" % e)
        return
    if len(argv) >= 2 and argv[1] == "build-v1.0.3":
        build_v103()
        return
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
