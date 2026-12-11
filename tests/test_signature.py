from orca_direct_webhook.signature import sign, verify

SECRET = b"It's a Secret to Everybody"
BODY = b"Hello, World!"


def test_github_documented_example():
    # Example from GitHub's "Validating webhook deliveries" documentation.
    expected = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"
    assert sign(SECRET, BODY) == expected
    assert verify(SECRET, BODY, expected)


def test_rejects_wrong_missing_and_malformed():
    good = sign(SECRET, BODY)
    assert not verify(SECRET, BODY + b" ", good)
    assert not verify(b"other", BODY, good)
    assert not verify(SECRET, BODY, None)
    assert not verify(SECRET, BODY, "")
    assert not verify(SECRET, BODY, good.replace("sha256=", "sha1="))
    assert not verify(SECRET, BODY, "sha256=zzé")
    assert not verify(b"", BODY, sign(b"", BODY))
