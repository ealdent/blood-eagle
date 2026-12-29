import React from "react"

// Shared artwork for the full-size book and the collection thumbnails.
function River() {
  return <>
    <circle cx="134" cy="59" r="24" fill="currentColor" />
    <path d="M5 97Q45 50 91 80T195 59V97Z" fill="#326050" />
    <path d="M5 97Q45 50 91 80T195 59M5 97Q39 69 80 88T195 74M3 97H197M62 105h67m19 0h28m-79 9h57m-72 10h47m-26 10h43m-94-19h27m-59-7h17m119 11h24"/>
    <path d="M-2 109C37 95 10 26 50 7C11 23 18 71-2 55ZM10 104C24 84 68 93 84 103Z" fill="currentColor"/>
    {Array.from({length: 11}, (_, i) =>
      <path key={i} d={`M24 42Q${50+i*6} ${-18+i} ${38+i*6} ${55+Math.sin(i)*12-i*2}`}/>
    )}
    <path d="M147 29q6-5 10 2q4-7 10-5m-7 17q5-5 9 1q4-5 10-6" strokeWidth="2"/>
  </>
}

function Garden() {
  return <>
    {[false, true].map(flip =>
      <g key={String(flip)} transform={flip ? "translate(200 0) scale(-1 1)" : ""}>
        <path d="M89 138Q23 98 58 23M65 114Q38 106 17 60"/>
        {[0, 1, 2, 3, 4].map(i =>
          <path key={i} fill="currentColor" transform={`translate(${46+(i-2)**2*2} ${105-i*17})`}
            d="M2 0Q15-3 22-21Q3-15 2 0M0-5Q-16-10-20-28Q1-20 0-5"/>)}
      </g>
    )}
    <g strokeWidth="5"><circle cx="100" cy="46" r="17"/><path d="M100 63v55m0-4h15v-9h-15"/></g>
  </>
}

export function Cover({ book }) {
  const river = book.id === 42
  return <div className={river ? "cover" : "cover garden"} aria-hidden="true">
    <div className="jacket">
      <span>{book.name}</span>
      <svg viewBox="0 0 200 146" stroke="currentColor" fill="none" strokeWidth="1.5" strokeLinecap="round">
        {river ? <River /> : <Garden />}
      </svg>
      <small>{book.author}</small>
    </div>
  </div>
}
