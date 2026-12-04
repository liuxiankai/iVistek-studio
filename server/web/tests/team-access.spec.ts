import { expect, test } from '@playwright/test'
import { randomUUID } from 'node:crypto'

test('invited project member can open their project and loses direct access on removal', async ({
  browser,
}) => {
  const origin = process.env.IVISTEK_TEAM_TEST_ORIGIN
  const ownerPassword = process.env.IVISTEK_TEAM_TEST_PASSWORD
  test.skip(!origin || !ownerPassword, 'Requires an isolated team server with a fixture owner')
  if (!origin || !ownerPassword || new URL(origin).hostname !== '127.0.0.1') {
    throw new Error('Team browser tests require an isolated loopback server')
  }
  const owner = await browser.newContext({ ignoreHTTPSErrors: true })
  const guest = await browser.newContext({ ignoreHTTPSErrors: true })
  try {
    const admin = await owner.newPage()
    const page = await guest.newPage()
    await admin.goto(origin + '/workspace')
    if (process.env.IVISTEK_TEAM_TEST_FRESH) {
      await expect(admin.getByRole('heading', { name: '创建首个所有者账号' })).toBeVisible()
      await admin.getByLabel('邮箱').fill('owner@example.test')
      await admin.getByLabel('密码', { exact: true }).fill(ownerPassword)
      await admin.getByLabel('确认密码').fill(ownerPassword)
      await admin.getByRole('button', { name: '创建账号并进入工作空间' }).click()
      await expect(admin.getByRole('heading', { name: '默认工作空间' })).toBeVisible()
      await expect(admin.getByRole('link', { name: '存储管理' })).toBeVisible()
      await admin.getByRole('button', { name: '退出登录' }).click()
      await expect(admin.getByRole('heading', { name: '登录工作空间' })).toBeVisible()
      await admin.goto(origin + '/workspace')
    }
    await admin.getByLabel('邮箱').fill('owner@example.test')
    await admin.getByLabel('密码').fill(ownerPassword)
    await admin.getByRole('button', { name: '登录', exact: true }).click()
    await expect(admin.getByRole('heading', { name: '默认工作空间' })).toBeVisible()
    const auth = { Origin: origin, 'X-Workspace': 'default' }
    const name = '验收项目 ' + randomUUID().slice(0, 8)
    const project = await owner.request.post(origin + '/api/projects', {
      headers: auth,
      data: { name },
    })
    expect(project.status()).toBe(201)
    const id = (await project.json()).id as string
    await admin.goto(origin + '/projects/' + id + '/settings')
    const email = randomUUID() + '@example.test'
    await admin.getByPlaceholder('受邀邮箱').fill(email)
    await admin.getByRole('button', { name: '生成邀请链接' }).click()
    const invite = admin.locator('input[readonly]')
    await expect(invite).toHaveValue(/#invite=/)
    await page.goto(await invite.inputValue())
    await expect(page.getByRole('heading', { name: '接受团队邀请' })).toBeVisible()
    await page.getByLabel('邮箱').fill(email)
    await page.getByLabel('密码').fill(randomUUID())
    await page.getByRole('button', { name: '接受邀请并进入' }).click()
    await expect(page.getByText(name, { exact: true }).first()).toBeVisible()
    const direct = origin + '/api/projects/' + id
    expect((await guest.request.get(direct)).status()).toBe(200)
    await page.goto(origin + '/projects/' + id + '/images')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(name)
    await expect(page.getByRole('link', { name: '项目设置' })).toHaveCount(0)
    await expect(page.getByRole('link', { name: '存储管理' })).toHaveCount(0)
    await admin.goto(origin + '/workspace')
    admin.once('dialog', async (dialog) => {
      await dialog.accept()
    })
    await admin
      .getByRole('row')
      .filter({ hasText: email })
      .getByRole('button', { name: '移除' })
      .click()
    await expect(admin.getByRole('cell', { name: email, exact: true })).toHaveCount(0)
    expect((await guest.request.get(direct)).status()).toBe(403)
  } finally {
    await guest.close()
    await owner.close()
  }
})
