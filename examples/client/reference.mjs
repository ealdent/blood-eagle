// This content belongs to the example application, independent of the Blood service.
export const collection = [
  {
    id: 42, name: "The Wind & the Willows", author: "Kenneth Grahame", year: 1908,
    description: "Mole leaves his spring cleaning behind and discovers a river. With Rat, Badger and the irrepressible Mr. Toad, he finds a new home on its banks."
  },
  {
    id: 7, name: "The Secret Garden", author: "Frances Hodgson Burnett", year: 1911,
    description: "A robin leads Mary Lennox to a hidden door on the Yorkshire moors. Beyond it lies a garden that has been locked away for ten years."
  }
]

export function referenceBook(id) {
  if (!/^\d+$/.test(id) || BigInt(id) > 18446744073709551615n) {
    return [400, { error: "invalid_id" }]
  }
  const book = collection.find(item => item.id === Number(id))
  if (!book) return [404, { error: "book_not_found" }]
  const title = book.id === 42 ? book.name + " <River Edition>" : book.name
  return [200, { id: book.id, title }]
}
