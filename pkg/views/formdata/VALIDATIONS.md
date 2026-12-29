# Share a field rule between the server and the browser

An application that adjusts a print run from 20 to 50 copies should
only have to change the limit once. Give the integer rule to both
the validator and the field renderer. The page still chooses the path,
the control and what happens when validation fails.

[Phoenix 1.8.19’s installer](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_single/mix.exs.eex#L45-L53)
allows [Phoenix.HTML.Form.input_validations](https://github.com/phoenixframework/phoenix_html/blob/v4.4.0/lib/phoenix_html/form.ex#L229-L236)
to get metadata from an implementation such as
[Phoenix Ecto](https://github.com/phoenixframework/phoenix_ecto/blob/v4.7.0/lib/phoenix_ecto/html.ex#L144-L225).
Blood Eagle passes the rule explicitly. No reflection or extra state in a
changeset is needed. Existing `bind`, `issues`, `length` and `integer`
calls keep their current behavior.

## From one declaration to an input

The following examples use `changes`, `formdata`, `views` and `html`.
All four packages can be used without capabilities. Install the first
three at the same Git revision as shown in the
[package guide](README.md#install-and-verify).

```blood
fn copies(raw: str) -> html.Html
    fails { changes.RuleError, formdata.HintError, views.Error, html.Error } {
    let rule = changes.IntegerRule { required: true, min: 1, max: 50 }
    let values = changes.cast([("runs", raw.clone())], ["runs"])
    let count = rule.validate(mut values, "runs")?
    let field = formdata.bind(views.Field {
        path: views.Path.root("job")?.child("runs")?, label: "Print runs",
    }, values, "runs")
    let control = formdata.integer_validations(move field, rule)?.input(.Number)?
    if !values.valid() { return control }
    let .Some(n) = count else { return control }
    html.strict"$control<output>$n copies</output>"?
}

test "the field and the server agree on the upper limit" {
    let accepted = copies("50")?
    assert accepted.as_str().contains(r#"max="50""#)
    assert accepted.as_str().contains(r#"step="1""#)
    assert accepted.as_str().contains("<output>50 copies</output>")
    let refused = copies("51")?
    assert refused.as_str().contains(r#"aria-invalid="true""#)
    assert !refused.as_str().contains("<output>")
}
```

The application chooses the public key `runs` from one decoded source
and the form path `job[runs]`. Validation records issues on that key.
`bind` supplies the displayed value and matching messages.
`integer_validations` adds `min`, `max`, `step="1"` and, when the
rule requires it, `required`. The field renders the control and its
associated errors. The handler must check the whole changeset before
using a typed value. Even a valid number can come from a duplicate key.

## Count the same text

```blood
test "a multiline label keeps submitted text while measuring the browser's length" {
    let rule = changes.TextRule { required: true, min: 2, max: .Some(5), unit: .Utf16Lines }
    let values = changes.cast([("note", "A\r\nB📦")], ["note"])
    rule.validate(mut values, "note")?
    assert values.valid() && values.get("note") == .Some("A\r\nB📦")
    let field = formdata.bind(views.Field {
        path: views.Path.root("note")?, label: "Handling mark",
    }, values)
    let node = formdata.text_validations(move field, rule)?.textarea(2)?
    assert node.as_str().contains(r#"minlength="2""#)
    assert node.as_str().contains(r#"maxlength="5""#)
}
```

Choose the units deliberately.

| Server unit | What it measures | Matching control |
| --- | --- | --- |
| `.Scalars` (default) | Unicode scalar values, as in `Changeset.length` | Keep bounds on the server |
| `.Utf16` | UTF-16 code units, including two for 📦 | Single-line text input |
| `.Utf16Lines` | UTF-16 code units with a CRLF pair counted once | Ordinary textarea with soft wrapping |

The [HTML maximum length](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/maxlength)
and [minimum length](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/minlength)
use UTF-16. A [textarea](https://html.spec.whatwg.org/multipage/form-elements.html#the-textarea-element)
treats a line break as one character for this check. A browser can submit
a carriage return and line feed together. The second example counts five
units and preserves both original bytes. If a control inserts additional
hard wraps or the application trims input first, validate the resulting
value on the server. These counts say nothing about the visual width
of a word.

## Choose which checks to publish

- A required rule rejects missing, empty and whitespace-only values.
  Native presence checks can accept whitespace. Optional rules accept
  absence and an exact blank. They preserve the difference in the
  changeset, including on a partial update.
- A reversed interval or a required text rule that allows only empty
  input fails with `changes.RuleError.InvalidRange`
  before checking an input or projecting any attributes. Call
  `rule.check()?` when loading application settings.
- `Hints { required: false }` leaves the field’s existing required state
  alone. The default can add required but never clears it. Use
  `Hints { bounds: false }` to leave all length attributes or all three
  number attributes to the application. Both switches are independent.
  Disabling a browser hint has no effect on the server validator.
- Projection reuses an identical attribute and rejects a conflicting
  value, duplicate or boolean spelling with `AttributeConflict`. Field
  renderers still apply the [ordinary attribute policy](../README.md#forwarding-attributes).
- Applying scalar length limits to HTML returns `ScalarLength`. The
  adapter also refuses lengths above 2,147,483,647 and integer bounds
  beyond the browser’s [safe integer range](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Number/MAX_SAFE_INTEGER).
  Use `formdata.Hints { bounds: false }` when the server alone can
  express a constraint.
- A number input can accept exponent notation, even though Blood’s
  [decimal parser](https://github.com/anomalyco/blood/blob/v0.0.25/std/parse.blood#L581-L619)
  rejects it. A browser can also discard malformed text in a numeric
  control. Use a text input when a rejected token should remain editable.
  Check and authorize every write on the server. Request clients can
  omit all browser checks.

## Try it over HTTP

The [Postage label preview](../../../tests/testkit/tag.blood) passes each
rule to both server validation and form rendering. The
[listener and browser check](../../testkit/endpoint/README.md#preview-a-public-label)
uses a real GET with a multiline value, including a parcel symbol, and
shows how to recover an invalid number without losing the submitted text.

## Measure validation and rendering

Run `python3 tests/testkit/allocations.py HEAD --rules` from the checkout.
The [standalone consumer](../../../tests/testkit/bench/rules.blood) loads
three capability-free packages from Git. It verifies both examples above.

| Operation | Heap allocations | Bytes |
| --- | ---: | ---: |
| Check a multiline label and a number | 1 | 64 |
| Check required fields, length, custom predicate and copies | 1 | 64 |
| Add number hints to a field | 1 | 200 |
| Render the required number control alone | 7 | 1,224 |
| Add bounds and render the control | 17 | 2,808 |
| Render the prepared field with bounds | 16 | 2,608 |

The validation case reuses an already cast, valid changeset for a
multiline label with an emoji and three copies. It excludes request
parsing, casting and error presentation. The required fields case uses
the original changeset validators on a 45-byte note and three copies.
Controls use a short label,
path and value. Preparing attributes on a reusable field keeps their
construction out of the render loop. The full rendering cost includes
attribute validation and HTML escaping. These are warm heap counts
from five samples on x86-64 Linux with Blood 0.0.25.
