# Purpose-bound tokens

Use signed links for readable values and encrypted tokens for private application state. These are Blood Eagle formats. They cannot decode Phoenix tokens. **Use test data only.** Blood's maintainers [warn against production use of the crypto library](https://github.com/anomalyco/blood/blob/v0.0.25/std/crypto/README.md).

```blood
let link = token.sign<u64>(secret, "preview-book", book_id, now)?
let policy = token.Policy { max_age_secs: 600 }
let id = token.verify<u64>(secret, "preview-book", link, later, policy)?
```

Use Unix seconds from a trusted clock for `now` and `later`. Supply at least 32 random bytes from a secret store and choose a distinct purpose per use. Signed tokens are visible to the holder. For confidentiality use `encrypt` with `std.sys.Random` and read with `decrypt`. Values must implement `std.Json`. The default maximum age is one day. The exact expiration time is rejected. Future timestamps require an explicit allowed skew. There is no one-use guarantee. For revocation, check application state after validation.

The implementation uses Blood's library key derivation, HMAC-SHA-256 for signatures, constant-time tag comparison and ChaCha20-Poly1305 with a fresh random nonce for encrypted tokens. It authenticates the purpose and issuance time together with the payload. Tokens are limited to 64 KiB. The caller owns the root secret and its lifetime. Avoid logging tokens, plaintext and key material.
