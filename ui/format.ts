export const integer = (value:number) => Intl.NumberFormat().format(value)
export const currency = (value:number|null) => value === null ? '—' :
  Intl.NumberFormat('en-US', {
    style:'currency', currency:'USD', maximumFractionDigits:value < 1 ? 4 : 2,
  }).format(value)
export const pct = (value:number|null) => value === null ? '—' : (value * 100).toFixed(1) + '%'
export const ms = (value:number|null) => value === null ? '—' : integer(Math.round(value)) + ' ms'
