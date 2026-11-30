import { defineConfig } from '@playwright/test'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

const database = join(mkdtempSync(join(tmpdir(), 'sentinel-e2e-')), 'telemetry.db')
const python = resolve(process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')
const url = 'http://127.0.0.1:8765'

export default defineConfig({
  testDir: './e2e',
  timeout: 75_000,
  expect: { timeout: 20_000 },
  use: { baseURL: url, channel: process.env.SENTINEL_BROWSER || 'chrome' },
  webServer: {
    command: '"' + python + '" -m uvicorn sentinel.app:app --host 127.0.0.1 --port 8765',
    url: url + '/api/drivers',
    env: { SENTINEL_DATABASE_URL: 'sqlite:///' + database.replaceAll('\\', '/'), SENTINEL_RATE: '25' },
    timeout: 30_000,
  },
})
