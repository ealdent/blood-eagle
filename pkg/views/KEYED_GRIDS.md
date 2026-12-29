# Keep table row IDs stable

The [Phoenix table component](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/components/core_components.ex.eex#L335-L401)
lets an application choose the body ID, map each row to an item,
identify rows and include actions. A native HTML table can use those
same choices with or without a client script.

Keep using [`views.grid`](README.md#declaring-components) if positions
are enough. Use `Grid.keyed` for records whose identity matters after
a sort, filter or refresh. The example below prepares its table once
at startup. The function that reads the book decides what belongs on
each row. Its request handler can pass the prepared table to several
workers and build a different list of rows per response.

## Prepare a table

```blood
@derive(Copy)
enum Column { Order, Title, Open }

struct Book { title: str, link: html.Url }

fn catalog() -> views.KeyedGrid<Column> fails { html.Error, views.SlotError } {
    let spec = views.Grid<Column> {
        caption: "Reading queue",
        columns: [
            views.column<Column>("order", "No.", .Order),
            views.column<Column>("title", "Title", .Title, true),
            views.column<Column>("open", "Actions", .Open),
        ],
        empty: html.strict"<em>Queue empty</em>"?,
    }
    spec.keyed("waiting")?
}
```

The body becomes `<tbody id="waiting">`. When no books are present,
the empty row has ID `waiting-empty`. Keep the body ID plus `-empty`
reserved when choosing row keys and any other IDs. Supply optional body
attributes through a second argument of type `views.Globals`.
The table's own `rest` still belongs to `<table>`. A column's
`rest` belongs to its heading.

## Render a response

```blood
fn book(id: u64, title: str) -> views.Slot<Book> fails { html.Error } {
    views.Slot<Book> {
        key: "book-$id",
        props: Book { title: title.clone(), link: html.Url.parse_local("/books/$id")? },
    }
}

fn page(books: views.KeyedGrid<Column>, rows: [views.Slot<Book>])
    -> html.Html fails { html.Error, views.SlotError } {
    books.render(rows, { row, column, i =>
        match column {
            .Order => html.strict"${i + 1}"?,
            .Title => html.strict"${row.props.title}"?,
            .Open => html.strict"<a href=\"${row.props.link}\">Read ${row.props.title}</a>"?,
        }
    })?
}
```

Each slot key becomes the exact ID of its `tr`. Derive it from a
stable public identifier. The first cell counts from one and changes
when a book moves. The row ID and link stay with the same book.

The action is a normal column. The application chooses the heading and
can place it at either end, combine several links or omit the column
when no actions are available. A real link works with the keyboard and
with JavaScript disabled. For a write, [use a separate form with a
token](README.md#link-to-an-action-without-a-script). A row ID is
public and does not grant access to the record.

The [delivery example](../../tests/testkit/price_grid.blood) uses a
native GET form in each action cell. Run
`python3 tests/testkit/compare.py --browser` to see a price sort move
rows while keeping their IDs and to open one quote with its insurance
choice intact. The [listener fixture](../testkit/endpoint/README.md)
describes the two-worker setup.

## Validate input

```blood
test "a row keeps its identity and a duplicate fails before a response is built" {
    let books = catalog()?
    let a = book(6, "A & B")?
    let b = book(8, "Other")?
    let first = page(books, [a.clone(), b.clone()])?
    let moved = page(books, [b.clone(), a.clone()])?
    assert first.as_str().contains(r#"<tr id="book-6"><td data-col="order">1</td>"#)
    assert moved.as_str().contains(r#"<tr id="book-6"><td data-col="order">2</td>"#)
    assert moved.as_str().contains(r#"<a href="/books/6">Read A &amp; B</a>"#)
    let rejected = try { let _ = page(books, [a.clone(), move a])?; false }
        catch { views.SlotError.DuplicateKey { key } => key == "book-6", _ => ? }
    assert rejected
}
```

Use 1–128 ASCII letters, digits, underscores or hyphens for structural
IDs and row keys. Preparation checks column slots, table and heading
IDs, and the body ID. Rendering checks every row key and all forwarded
row attributes before it calls the first cell. A row's `rest` cannot
replace its ID. Duplicate structural IDs or collisions with a row key
fail with `SlotError.DuplicateKey`. A cell failure discards the response
fragment and leaves the prepared table ready for reuse.

Application fragments still own their internal IDs. Keep these separate
from the table, surrounding page and every other table instance.
A row's `rest` can carry `aria-*`, `data-*` and
[explicitly enabled prefixes](README.md#forwarding-attributes). Adding
client attributes only changes the HTML. A script, stream or event
handler remains an application choice.

## Measure a shipment table

Run `python3 tests/testkit/allocations.py HEAD --grids` from the checkout.
The [standalone Git consumer](../../tests/testkit/bench/grids.blood)
uses only views and Blood’s HTML library. It also compiles the example
and runs the validation test above.

| Operation | Heap allocations | Bytes |
| --- | ---: | ---: |
| Ordinary grid with three columns | 443 | 74,872 |
| Prepared grid with row IDs | 140 | 30,008 |
| Prepared grid with no rows | 3 | 560 |
| Duplicate key in the last row | 7 | 10,960 |

The first two cases start with the same 32 typed records and links,
then call the same cell renderer for a title, a price and an action.
The ordinary grid prepares its columns each time. The keyed grid
prepares them at startup and additionally checks and writes a body ID
and a unique ID per row. A duplicate key stops the render before the
first cell. These are warm heap counts from five samples
on x86-64 Linux with Blood 0.0.25. They exclude sorting, HTTP, database
access and the cost of assembling records.
