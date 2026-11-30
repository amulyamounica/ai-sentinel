import { expect, test } from 'vitest'
import { currency, ms, pct } from './format'

test('distinguishes missing measurements from a reported zero', () => {
  expect(pct(null)).toBe('—')
  expect(pct(0)).toBe('0.0%')
  expect(ms(null)).toBe('—')
  expect(ms(0)).toBe('0 ms')
  expect(currency(null)).toBe('—')
  expect(currency(0)).toBe('$0.00')
})

test('preserves the precision needed for low-cost requests', () => {
  expect(currency(.0012)).toBe('$0.0012')
  expect(pct(.927)).toBe('92.7%')
})
