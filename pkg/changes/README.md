# Validated changes

Cast submitted pairs through a field allowlist. Validate independently of HTTP, storage and rendering. Keep persisted or privileged fields out of the allowlist. Expose the public errors to JSON clients and give HTML controls their own messages.

```blood
let edit = changes.cast(fields, ["title", "year"])
edit.trim(["title", "year"])
edit.require(["title", "year"])
edit.length("title", 0, 160)
let year = edit.integer("year", 1, 9999) ?? 0
edit.apply<Draft>({ values => Draft { title: values.get("title") ?? "", year } })
```

The builder passed to `apply` runs only for a valid set. A failed result contains an ordered list of field names, stable codes and messages. Use `messages(field)` for inline errors. Duplicate scalar fields are rejected. For repeated form inputs, first decode the intended list or checkbox behavior at the application boundary.

Absent values skip non-required validators, so a partial update can distinguish omission from an explicit blank. Length counts Unicode scalar values. Use `validate` for custom predicates and `reject` to add application errors without embedding submitted values in a response. Run `blood test pkg/changes`.

## Edit an existing record

Use [`edit`](edit.blood) to merge a partial submission with the current editable values. The allowlist applies to both inputs. Keep the record ID, version and authorization outside the edit. The browser and API can submit different encodings to one validator.

```blood
let before = [("title", "River"), ("year", "2008")]
let patch = changes.edit(before, [("title", " River "), ("year", "")], ["title", "year"])
patch.values.trim(["title"])
assert patch.submitted("title") && !patch.changed("title")
assert patch.changed("year") && patch.original("year") == .Some("2008")
patch.values.require(["title", "year"])
assert patch.updates().is_err()
```

- Omitted fields retain the previous value. A blank overwrites the value. Decode an explicit JSON null into a blank if that is the desired form behavior.
- `change` compares normalized values to the original. `updates` returns an ordered list of validated differences or all errors. A record may be valid with no changes. A duplicate in either input is a validation error.
- `revert` restores one field while preserving the submission history and any errors. Construct a new edit for a fresh attempt.
- A trusted `put` outside the allowlist remains available to the application but can never appear in `updates`. Authorize the operation and check the expected version in storage.

## Validate a group of children

Use [`validate_many`](nested.blood) after the caller has established which rows belong to the record. For HTML forms, [`Path.read_for`](../views/nested.blood) checks a submitted permutation against server-owned IDs. JSON callers can supply their own typed rows. The validator has no dependency on either representation.

```blood
changes.validate_many<Row, Draft>(
    "books", rows, 50, { row => row.key }, { row => validate_book(row) },
)
```

Duplicate keys or too many rows fail before any row validator runs. Otherwise the callback sees each row once. Success returns every typed result in submission order. Failure returns an ordered list of issues using stable row identities such as `books[42][title]`. Empty issue sets on failure yield a general error for that row. Nested issue paths compose, so `tags[9][name]` becomes `books[42][tags][9][name]`. Validators should perform no writes. Apply the resulting commands together within an application transaction.

## Other scalar rules

Add the optional [text and integer rules](rules.blood) when the validator and a form need the same bounds. A rule checks the decoded string and an optional [HTML adapter](../views/formdata/VALIDATIONS.md) reads its metadata independently. The text unit defaults to Unicode scalar values. Choose UTF-16 explicitly for matching HTML lengths. A blank or missing optional value skips these rules. Required values must contain non-whitespace. The original individual validators retain their documented blank behavior.

[`boolean`](scalars.blood) accepts exactly `true`, `false`, `1` and `0`. It returns no value for a missing key, and adds an error for malformed input. `acceptance` requires an affirmative value. `confirm` requires matching inputs when either value is present. Also use `require` to reject empty or missing pairs. Comparison errors contain no submitted data.
