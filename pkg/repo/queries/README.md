# Scoped SQL reads and association loading

Build a list page from typed [Blood SQL tables](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/sql/README.md#tables). An application decides which fields a client may sort or filter, supplies the access predicate and owns the returned records. The package has no HTTP, session or driver dependency. It runs within whichever `sql.Db` the caller provides.

## Page through a list

```blood
@derive(sql.Table)
@sql.Table(name: "articles")
priv struct Article {
    @sql.Table(pk: true, column: "article_id") priv id: i64,
    priv owner: i64,
    priv title: str,
    priv year: Option<i64>,
}

let articles = queries.source<Article>([
    queries.Field { name: "id", column: "article_id", kind: .Integer, sortable: true },
    queries.Field { name: "date", column: "year", kind: .Integer, sortable: true, allow: [.AtLeast] },
])?
let filters = [queries.compare("date", .AtLeast, sql.int(2000))]
let order: Vec<queries.Sort> = [queries.Sort { field: "date", direction: .Desc }]
let page = articles.read<Article>(
    sql"owner = $account_id", filters, queries.Window { take: 25, order },
    { row, field =>
        if field == "id" { sql.int(row.id) }
        else if row.year is .Some(year) { sql.int(year) }
        else { sql.null() }
    },
)?
```

Build the source once. The table derive supplies SQL identifiers, nullability and the primary key. Each [field rule](catalog.blood) maps one public name to a table column. Unknown and duplicate mappings are errors. Choose the value kind to match the stored values. Database-specific types still need application conversions. A sortable, non-null primary key is required. No other field is sortable or filterable without an explicit grant.

Every read requires an application-supplied SQL predicate. In the example, take `account_id` from a verified identity. A disjunction in this predicate is grouped before adding filters and cursor comparisons. Use `queries.unrestricted()` only if every row is visible. The access predicate belongs to the application and must use bound parameters. Never build it from user-provided SQL text. Filters restrict which comparisons can be made. The projection still decodes all columns of the declared table. Map records to public responses explicitly.

[Filters](filter.blood) are combined with AND. Supply one value for a scalar comparison, zero or more for `AnyOf`, and none for `Missing` and `Present`. An empty set matches no rows. NULL checks have their own operators to avoid ambiguous equality. All SQL values are bound. `count` and `exists` return composable `sql.Query` values under the same predicate and field policy. Counts may still examine many records.

[Ordering](page.blood) appends an ascending primary key unless the last field is already that key. Duplicate order fields and fields after the key are errors. Missing values sort last for both directions. Use `ordering` to inspect the effective sequence. Pass `page.next` as the next window's `after` when present. A cursor must contain a correctly typed value per effective order field, with NULL allowed only for nullable columns. The extractor supplies those values from the last returned record. It must use the same fields as the order. A malformed or repeated continuation fails.

`Source.page` returns a statement with a one-row lookahead. `Source.read` decodes the statement, drops the lookahead and builds the continuation. An empty result or a full page with no further rows has no continuation. Limit checks cap rows, filters, bound filter values, sort keys and individual text sizes. They cannot cap the size of the records in the database. Add indexes appropriate for the access predicate and ordering. Pages read independently may observe changes in the data. If the application needs a consistent snapshot, use an appropriate transaction and isolation level.

### Return to earlier rows

For the previous page, keep the same order, visibility predicate and filters. Pass the values of the **first displayed row** as `before`. For example, if the first article has year 2019 and ID 42, the preceding page is

```blood
let earlier = articles.read_before<Article>(
    sql"owner = $account_id", filters,
    queries.PreviousWindow {
        take: 25, order: [queries.Sort { field: "date", direction: .Desc }],
        before: [sql.int(2019), sql.int(42)],
    },
    { row, field =>
        if field == "id" { sql.int(row.id) }
        else if row.year is .Some(year) { sql.int(year) }
        else { sql.null() }
    },
)?
```

The query seeks strictly before the supplied values. It works even if the anchor row was deleted. Empty `before` starts at the end of the result set. The database reads the closest rows first by reversing every direction and moving NULLs to the front. `read_before` discards the extra row, restores display order in memory and returns `earlier.previous` only when there is another earlier page. To go forward again, take `after` from the last displayed row.

For a composable SQL statement, use `Source.page_before`. It returns a query in scan order, including the possible extra row. See the [tests](previous_tests.blood) for ties, missing values and page sizes that divide the row count exactly.

## Preload a relationship

```blood
let grouped = queries.preload<i64, Article>(
    visible_author_ids, "owner", sql"year >= ${2000i64}", { row => row.owner },
    queries.Preload { batch: 100, keys: 500, rows: 2000 },
)?
let articles = grouped.many(author.id)
```

[Preload](preload.blood) accepts an application-owned foreign key column, typed parent keys and a child visibility predicate. It validates the column against the child table, deduplicates the keys and queries each batch once. Every batch applies the same scope. Rows are ordered by child primary key. The callback must return the selected foreign key. Missing or out-of-batch keys fail the call. Ensure equality of application keys agrees with the database collation and representation.

`many` distinguishes an unknown input key from a requested key with an empty result. `one` returns an optional record and reports a cardinality error for multiple rows. `len` counts all loaded records. A batch exceeding the remaining row budget returns an error for the whole preload. No partial groups escape. Statement and row budgets apply to this call, not the rest of the transaction. [The tests](preload_tests.blood) use `sql.QueryBudget` to enforce the number of reads.

Run `blood test pkg/repo/queries` for tied keys, NULL ordering, explicit scope, parameter binding, empty sets and bounded relationship loads.

## Limit rows separately for each parent

Use [`Source.preload_top`](ranked.blood) to load the most recent two eligible records **per owner**. A plain SQL limit of two on the entire batch would let one prolific author fill it. Here `permitted_owners` contains application-approved IDs. Apply any additional row visibility predicate in place of `unrestricted()`.

```blood
let top = queries.Top {
    take: 2,
    order: [queries.Sort { field: "date", direction: .Desc }],
}
let groups = articles.preload_top<i64, Article>(
    permitted_owners, "owner", queries.unrestricted(),
    [queries.compare("date", .AtLeast, sql.int(2000))],
    top, { article => article.owner },
    queries.Preload { batch: 50, rows: 200 },
)?
```

Use the same child table for the source and the row type. The application supplies the physical foreign key column. Filters and order use the public names and permissions from the source. The size must be between one and `Limits.rows` for that source. Order defaults to the primary key. The source appends it as an ascending tie breaker if needed, with nulls last on other columns. A top-one result intentionally selects a winner. Use ordinary `preload` with `one` when multiple rows should raise a cardinality error.

Each batch is one SQL statement. The WHERE clause limits the child rows by scope, filters and batch membership. A window function ranks those rows per parent. The outer SELECT applies the per-parent cutoff and the remaining total budget, including one extra row to detect overflow. The [tests](ranked_tests.blood) check ordering, aliases, text keys, bounds and statement counts. The database may still have to sort a large set. Consider a matching index and a database deadline. Use a consistent transaction snapshot if a parent query and the child batches need to agree during concurrent writes.

## Summarize matching rows

Use [Source.report](report.blood) to compute counts or other aggregates in one database statement. The visibility predicate and filter checks are shared with `page`. A book on the second page still contributes to a report on all matching books. Inventory operations that count every matching row or check existence also have shorter forms, `Source.count` and `Source.exists`.

Choose group keys and calculations when constructing the source. These permissions are independent of sorting and filtering. Here the application permits grouping by title and finding the latest publication year. The underlying table is the one from the page example above.

```blood
@derive(sql.Row)
priv struct Summary {
    title: str,
    books: i64,
    latest: Option<i64>,
}

let reports = queries.source<Article>([
    queries.Field { name: "id", column: "article_id", kind: .Integer, sortable: true },
    queries.Field { name: "title", kind: .Text, groupable: true },
    queries.Field { name: "year", kind: .Integer, aggregates: [.Maximum] },
])?
let plan = queries.Report {
    group_by: ["title"],
    measures: [
        queries.Measure { name: "books", function: .Count },
        queries.Measure { name: "latest", field: "year", function: .Maximum },
    ],
    order: [queries.Sort { field: "books", direction: .Desc }],
    take: .Some(10),
}
let rows = reports.report(sql"owner = $account_id", [], plan)?.query_as<Summary>()?
```

The projection contains group values in declaration order, followed by one column per measure. Public group names and measure names must be SQL identifiers of at most 63 ASCII bytes and unique ignoring ASCII case. This avoids truncated or ambiguous output names. Only source columns and checked identifiers enter the SQL. Filter and limit values stay bound. Applications supply the field kind and must use a compatible SQL column.

| Measure | Input | Result |
| --- | --- | --- |
| `Count` with no field | All visible rows | `i64`, including zero |
| `Count` or `CountDistinct` with a field | Non-null values of an enabled field | `i64`, including zero |
| `Minimum` or `Maximum` | Integer, real or text | Same kind, nullable when no value contributes |
| `Sum` | Integer or real | `i64` or `f64` respectively, nullable |
| `Average` | Integer or real | `f64`, nullable |

Integer sums must fit a signed 64-bit value. A larger sum can fail in the database. Averages and real sums are approximate. Use nullable output fields for measures that may have no input. A plan without groups produces one row even for empty input. Omit ordering and `take` in that case. A plan with groups produces no rows for empty input and at most the configured row limit. Order terms name selected outputs. Missing group keys are appended in ascending order to break ties. NULLs sort last.

Supply one to sixteen measures. Each of the explicit group and order lists is bounded by `Limits.keys`. The result cap bounds the number of rows returned. The database may still scan, group or sort many records. Choose suitable indexes and database deadlines for the actual filter and group combinations. [Common Shelf](../../../examples/library/authors.blood) uses this API through its normal read queue for both JSON and HTML.
