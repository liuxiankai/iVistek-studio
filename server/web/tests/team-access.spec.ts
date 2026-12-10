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
  const owner = await browser.newContext({ ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } })
  const guest = await browser.newContext({ ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } })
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
      await admin.getByRole('button', { name: '账号菜单' }).click()
      await admin.getByRole('menuitem', { name: '退出登录' }).click()
      await expect(admin.getByRole('heading', { name: '登录工作空间' })).toBeVisible()
      await admin.goto(origin + '/workspace')
    }
    await admin.getByLabel('邮箱').fill('owner@example.test')
    await admin.getByLabel('密码').fill(ownerPassword)
    await admin.getByRole('button', { name: '登录', exact: true }).click()
    await expect(admin.getByRole('heading', { name: '默认工作空间' })).toBeVisible()
    const auth = { Origin: origin, 'X-Workspace': 'default' }
    await admin
      .locator('.ant-layout-sider')
      .getByRole('link', { name: '设备管理' })
      .click()
    await expect(admin).toHaveURL(origin + '/inspection/devices')
    await expect(admin.getByRole('button', { name: '登记设备' })).toBeVisible()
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
    const invite = admin.getByRole('textbox', {name: '邀请链接'})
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
    await expect(page.getByRole('navigation', {name:'当前位置'})).toContainText(name)
    await expect(page.getByRole('heading', {level:2,name:'图片数据'})).toBeVisible()
    await expect(page.getByRole('link', { name: '项目设置' })).toHaveCount(0)
    await expect(page.getByRole('link', { name: '存储管理' })).toHaveCount(0)
    await page.goto(origin + '/inspection/templates')
    await expect(page.locator('.ant-layout-sider').getByRole('link',{name:'设备管理'})).toHaveCount(0)
    await expect(page.getByRole('alert')).toHaveText('当前账号没有此工作空间的现场检测权限。')
    const membership = await guest.request.get(origin + '/api/account/session')
    const memberId = (await membership.json()).user_id as string
    const assigned = await owner.request.put(
      origin + '/api/account/spaces/default/projects/' + id + '/members/' + memberId,
      {
        headers: auth,
        data: { role: 'engineer' },
      },
    )
    expect(assigned.status()).toBe(200)
    await page.reload()
    await expect(page.getByRole('heading', { name: '检测模板', exact: true })).toBeVisible()
    await page
      .locator('.ant-layout-sider')
      .getByRole('link', { name: '设备管理' })
      .click()
    await expect(page.getByRole('heading', { name: '设备管理', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: '登记设备' })).toHaveCount(0)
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
