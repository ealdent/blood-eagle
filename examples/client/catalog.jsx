import React from "react"
import { createRoot } from "react-dom/client"
import { Cover } from "./cover.jsx"
import "./catalog.css"

const id = new URLSearchParams(location.search).get("id") || "42"
const root = createRoot(document.getElementById("app"))

function Header() {
  return <header>
    <a className="brand" href="/">
      <svg width="36" height="36" viewBox="0 0 36 36" fill="currentColor" aria-hidden="true">
        <path d="M17 32Q12 26 2 26V9Q8 9 11 11v10q5 4 6 11m2 0q5-6 15-6V9q-6 0-9 2v10q-5 4-6 11"/>
        <path d="M18 27Q16 22 13 20V4l5 3 5-3v16q-3 2-5 7"/>
      </svg>
      Folio
    </a>
    <span>Library catalog</span>
    <form method="get">
      <input aria-label="Book ID" name="id" placeholder="Find by book ID" required />
      <button aria-label="Find book">
        <svg width="20" height="20" viewBox="0 0 20 20" stroke="currentColor" strokeWidth="1.8" fill="none">
          <circle cx="8.5" cy="8.5" r="6"/><path d="m13 13 5 5"/>
        </svg>
      </button>
    </form>
  </header>
}

function Record({ book, details }) {
  const [title, edition] = book.title.split(" <")
  return <article>
    <div className="stage"><Cover book={details} /></div>
    <div className="details">
      <div className="label">Book № {book.id}</div>
      <h1>{title}{edition && <> <em>&lt;{edition}</em></>}</h1>
      <p className="credit">{details.author} <span>·</span> {details.year}</p>
      <p className="summary">{details.description}</p>
      <a className="action" href={`/books/${book.id}`}>Choose edition <span>→</span></a>
    </div>
  </article>
}

function Shelf({ books, current }) {
  return <nav aria-label="Collection">
    <h2>In this collection</h2>
    {books.map(book =>
      <a key={book.id} href={`/?id=${book.id}`} aria-current={book.id === current ? "page" : undefined}>
        <Cover book={book} />
        <div><small>Book № {book.id}</small>{book.name}</div>
      </a>
    )}
  </nav>
}

const errors = {
  invalid_id: ["Invalid book ID", "Enter a whole number, such as 42."],
  book_not_found: ["Book not found", "Try another ID or choose a book below."],
  unavailable: ["Catalog unavailable", "Please try again in a moment."]
}

function Catalog({ result, books }) {
  const [message, help] = errors[result.error] ?? errors.unavailable
  const details = books.find(book => book.id === result.id)
  return <>
    <Header />
    <main>
      {details ? <Record book={result} details={details} /> :
        <section role="alert"><h1>{message}</h1><p>{help}</p></section>}
      {books.length > 0 && <Shelf books={books} current={result.id} />}
    </main>
  </>
}

async function load() {
  const books = await fetch("/api/collection").then(r => r.json()).catch(() => [])
  const result = await fetch(`/api/books/${encodeURIComponent(id)}`)
    .then(r => r.json()).catch(() => ({ error: "unavailable" }))
  root.render(<Catalog result={result} books={books} />)
}

root.render(<Header />)
load()
