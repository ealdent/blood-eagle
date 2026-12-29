// Independent arithmetic and framing model. Run with Node, no packages.
// Counts mesh tail copies and retained buffer capacity in bytes.
// All lengths include headers. No network or process timing is involved.
const header = 34, budget = 64, KiB = 1024

function check(ok, what) {
  if (!ok) throw new Error(what)
}

// Frame ends give the old copy volume and the minimum needed when each
// partial frame moves once before the following read. Independently
// simulate a cursor on actual bytes carrying a length and an ordinal.
function compare(lengths, readSizes) {
  let size = 0
  const ends = lengths.map(length => (size += length))
  const source = new Uint8Array(size), data = new DataView(source.buffer)
  let off = 0
  for (const [i, length] of lengths.entries()) {
    data.setUint32(off, length)
    data.setUint32(off + 4, i)
    off += length
    source[off - 1] = i & 255
  }
  const buffer = new Uint8Array(size), view = new DataView(buffer.buffer)
  let end = 0, complete = 0, seen = 0, used = 0
  let before = 0, after = 0, minimum = 0
  for (const count of readSizes) {
    buffer.set(source.subarray(end, end + count), used)
    used += count
    end += count
    const first = complete
    while (complete < ends.length && ends[complete] <= end) {
      complete++
      if ((complete - first) % budget === 0) before += end - ends[complete - 1]
    }
    if (complete > first) {
      const partial = end - ends[complete - 1]
      if ((complete - first) % budget !== 0) before += partial
      minimum += partial
    }
    let cursor = 0
    while (true) {
      let n = 0
      while (n < budget && used - cursor >= header) {
        const length = view.getUint32(cursor)
        if (length > used - cursor) break
        check(length === lengths[seen] && view.getUint32(cursor + 4) === seen, "frame order")
        cursor += length
        check(buffer[cursor - 1] === (seen & 255), "frame content")
        seen++
        n++
      }
      if (n === budget && used - cursor >= header) continue
      if (cursor > 0) {
        used -= cursor
        if (used) buffer.copyWithin(0, cursor, cursor + used)
        after += used
      }
      break
    }
    check(seen === complete && after === minimum && after <= before, "read boundary")
  }
  check(end === size && seen === lengths.length && used === 0, "unconsumed data")
  return {frames: seen, bytes: size, before, after}
}

// Blood 0.0.25 Bytes grows an empty block to at least 64 bytes. Later
// growth doubles until the request fits. A send starts with a header.
// A receive appends up to 64 KiB per read. One burst is a 192 KiB frame.
function grow(cap, want) {
  if (cap === 0) return Math.max(64, want)
  while (cap < want) cap *= 2
  return cap
}

function capacity(links, bursts, smallDrains, heartbeat, reclaim) {
  let tx = 0, rx = 0, cold = 0
  for (let i = 0; i < bursts; i++) {
    if (tx < 192 * KiB || rx < 192 * KiB) cold++
    tx = grow(grow(tx, header), 192 * KiB)
    for (let n = 1; n <= 3; n++) rx = grow(rx, n * 64 * KiB)
    if (reclaim && (smallDrains >= 8 || heartbeat)) tx = rx = 0
  }
  return {bytes: links * (tx + rx), burstsNeedingGrowthPerLink: cold}
}

let seed = 9827
function draw(n) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
  return seed % n
}

for (let i = 0; i < 1024; i++) {
  const lengths = Array.from({length: 63 + draw(750)}, () => header + draw(220))
  const chunks = []
  let left = lengths.reduce((a, b) => a + b)
  while (left) {
    const size = Math.min(left, 1 + draw(64 * KiB))
    chunks.push(size)
    left -= size
  }
  compare(lengths, chunks)
}
const burst = Array(1536).fill(42)
const full = compare(burst, [64512])
const split = compare([...burst, 42], [64553, 1])
check(full.before === 741888 && full.after === 0 && split.after === 41, "copy volumes")
const retention = []
for (const [smallDrains, heartbeat] of [[0, true], [7, false], [8, false]]) {
  const before = capacity(16, 10, smallDrains, heartbeat, false)
  const after = capacity(16, 10, smallDrains, heartbeat, true)
  retention.push({smallDrains, heartbeat, before, after})
}
console.log(JSON.stringify({randomCases: 1024, full, split, links: 16, bursts: 10, retention}, null, 2))
