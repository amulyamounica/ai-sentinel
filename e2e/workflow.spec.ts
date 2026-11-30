import { expect, test } from '@playwright/test'

test('shows application usage and expands a failed request stack', async ({page, request}) => {
  const ingestion = await request.post('/api/ingest/http', {data:[
    {application:'Stack Trace Test', compute_flops:12000},
    {application:'Stack Trace Test', status:'error', error_type:'upstream_timeout', stack_trace:'worker.py:21 in invoke'},
  ]})
  expect(ingestion.ok()).toBeTruthy()
  await page.goto('/')
  await page.getByRole('button', {name:'Applications',exact:true}).click()
  const row = page.getByRole('row').filter({has:page.getByRole('button',{name:'Stack Trace Test',exact:true})})
  await expect(row.getByText('12,000')).toBeVisible()
  await row.getByText('1 reported reasons').click()
  await expect(row.getByText('upstream timeout · 1')).toBeVisible()
  await row.getByRole('button',{name:'Stack Trace Test',exact:true}).click()
  const failed = page.getByRole('heading',{name:'Failed requests',exact:true})
  await expect(failed).toBeVisible()
  await failed.locator('xpath=ancestor::section').getByText('Stack trace',{exact:true}).click()
  await expect(failed.locator('xpath=ancestor::section').getByText('worker.py:21 in invoke')).toBeVisible()
})

test('investigates a simulated incident and verifies recovery', async ({page}) => {
  await page.goto('/')
  await expect(page.getByRole('heading', {name:'System overview'})).toBeVisible()
  await expect(page.getByText('Live updates')).toBeVisible()
  await expect(page.getByText('Includes simulated telemetry')).toBeVisible()

  await page.getByRole('button', {name:'Ask Sentinel',exact:true}).click()
  await page.getByRole('button', {name:'What incidents are open?',exact:true}).click()
  const chat = page.getByRole('log', {name:'Chat transcript'})
  await expect(chat.getByText('Sentinel · Local')).toBeVisible()
  await chat.getByRole('button', {name:/Provider rate limits.*Research Agent/}).click()
  const dialog = page.getByRole('dialog')
  for (const action of ['Run diagnosis','Create proposal','Validate proposal','Approve remediation']) {
    await dialog.getByRole('button', {name:action,exact:true}).click()
  }
  await expect(dialog.getByText('Validation evidence')).toBeVisible()
  await expect(async () => {
    await dialog.getByRole('button', {name:'Verify recovery',exact:true}).click({timeout:3000})
    await expect(dialog.getByText('Recovery evidence')).toBeVisible({timeout:2000})
  }).toPass({timeout:25_000})
  await dialog.getByRole('button', {name:'Close'}).click()

  await page.getByRole('button', {name:'Audit log'}).click()
  await expect(page.getByRole('cell', {name:'verify',exact:true})).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('link', {name:'Export report'}).click()
  expect((await download).suggestedFilename()).toBe('sentinel-report.json')
})
