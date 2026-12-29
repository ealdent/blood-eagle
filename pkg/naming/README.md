# Naming conventions

This package converts identifiers without reflection. It follows the useful transformations in [Phoenix.Naming](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/naming.ex). It requires no services.

| Call | Result |
| --- | --- |
| `naming.resource_name("Folio.BookController", "Controller")` | `book` |
| `naming.unsuffix("AuthorView", "View")` | `Author` |
| `naming.underscore("Folio.V2.HTTPBook")` | `folio/v2/http_book` |
| `naming.camelize("folio/reading_list")` | `Folio.ReadingList` |
| `naming.camelize("reading_list", true)` | `readingList` |
| `naming.humanize("library_card_id")` | `Library card` |

Use identifier conversions for ASCII Blood identifiers. Other Unicode scalars pass through unchanged. Acronyms lose their capitalization when underscored, so a round trip can change a name. Humanization uses Blood's Unicode case mapping. Validate any generated identifier and escape displayed text for the destination. Neither operation chooses a plural or translates a label.

Run `blood test pkg/naming` for the boundary cases.
