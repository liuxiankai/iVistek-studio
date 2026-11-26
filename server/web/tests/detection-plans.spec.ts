import { expect, test, type Page } from '@playwright/test'
import type { Application, ApplicationInput, Session, SessionContext } from '../src/features/detection/api'
import { detectionPlugin } from './fixtures/scene-plugins'

async function choose(page: Page, label: string, value: string) {
  const field = page.getByLabel(label, { exact: true }).filter({ visible: true })
  await field.scrollIntoViewIfNeeded()
  await field.locator('.n-base-suffix').click()
  await page.locator('.n-base-select-option:visible').filter({ hasText: value }).click()
  await expect(field).toContainText(value)
  const dialog = page.getByRole('dialog')
  if (await dialog.count()) await dialog.locator('.n-card-header').click()
  else await page.getByRole('heading', { name: '检测应用', exact: true }).click()
  await expect(page.locator('.n-base-select-menu:visible')).toHaveCount(0)
}

test('configure independent plans, reject overlapping routes, edit, preview and start the selected plan safely', async ({ page }) => {
  test.setTimeout(60000)
  let app: Application | undefined, run: Session | undefined
  const starts: Record<string, unknown>[] = [], writes: ApplicationInput[] = [], errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  function context(index: number): SessionContext {
    const { plans, ...common } = app!.config
    const { id, name, ...plan } = plans[index]!
    return { ...common, ...plan, plan_id: id, plan_name: name, product_id: 'SERIAL-42' }
  }
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname, method = route.request().method()
    if (path === '/api/projects') return route.fulfill({ json: { items: [{ id: 'project-a', name: '外观项目' }, { id: 'project-b', name: '细节项目' }], total: 2 } })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: path.includes('/project-a/') ? [{ id: 'model-a', name: '模型 A', image_size: 960 }] : [{ id: 'model-b', name: '模型 B', image_size: 736 }], total: 1 } })
    if (path.endsWith('/plugins')) return route.fulfill({ json: [detectionPlugin] })
    if (path === '/api/stations' || path === '/api/stations/station') {
      const station = { id: 'station', name: '检测工位', online: true, sources: [{ id: 'source', name: '视频文件', enabled: true }, { id: 'detail-source', name: '细节摄像头', enabled: true }] }
      return route.fulfill({ json: path.endsWith('/station') ? station : { items: [station], total: 1 } })
    }
    if (path.endsWith('/resolve')) {
      const values = route.request().postDataJSON()
      if (values.inspection_item === 'appearance' && values.attributes.family === 'B') return route.fulfill({ json: context(1) })
      return route.fulfill({ status: 422, json: { message: '没有匹配的检测方案' } })
    }
    if (path.endsWith('/sessions')) {
      if (method === 'POST') {
        const values = route.request().postDataJSON(); starts.push(values)
        if (starts.length === 1) return route.fulfill({ status: 503, json: { message: '请重试' } })
        run = { id: 'session', app_id: app!.id, app_revision: app!.revision, station_id: 'station', source_id: 'source', station_revision: 1,
          state: 'waiting', error: '', processed: 0, expires_at: 0, created_at: '2026-11-06T04:00:00Z', updated_at: '2026-11-06T04:00:00Z', context: context(1), last_result: {} }
        return route.fulfill({ json: run })
      }
      return route.fulfill({ json: { items: run ? [run] : [], total: run ? 1 : 0 } })
    }
    if (path.endsWith('/latest')) return route.fulfill({ json: null })
    if (path.endsWith('/stop')) { run!.state = 'stopped'; return route.fulfill({ json: run }) }
    if (path === '/api/detection/apps' || path === '/api/detection/apps/app') {
      if (method === 'POST' || method === 'PUT') {
        const values: ApplicationInput = route.request().postDataJSON(); writes.push(values)
        app = { id: 'app', name: values.name, revision: (app?.revision ?? 0) + 1, created_at: '', updated_at: '',
          config: { ...values, station_name: '检测工位',
            plans: values.plans.map(plan => ({ ...plan, project_name: plan.project_id === 'project-a' ? '外观项目' : '细节项目', source_name: plan.source_id === 'source' ? '视频文件' : '细节摄像头', model_name: plan.model_id === 'model-a' ? '模型 A' : '模型 B', model_sha256: '',
              plugin_name: detectionPlugin.name, plugin_version: detectionPlugin.version, plugin_contract: detectionPlugin, task: 'detect', categories: [] })) } }
        return route.fulfill({ json: app })
      }
      return route.fulfill({ json: { items: app ? [app] : [], total: app ? 1 : 0 } })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await page.getByRole('button', { name: '创建第一个应用' }).click()
  await page.getByRole('textbox', { name: '应用名称', exact: true }).fill('多方案检测')
  await choose(page, '模型所属项目', '外观项目')
  await choose(page, '执行工位', '检测工位')
  await choose(page, '视频源', '视频文件')
  const visibleBox = (name: string) => page.getByRole('textbox', { name, exact: true }).filter({ visible: true })
  await visibleBox('方案名称').fill('标准检查')
  await visibleBox('检测项编号').fill('appearance')
  await choose(page, '模型版本', '模型 A')
  await expect(page.getByLabel('推理尺寸', { exact: true }).filter({ visible: true })).toContainText('640')
  await page.getByRole('button', { name: '使用训练尺寸' }).filter({ visible: true }).click()
  await expect(page.getByLabel('推理尺寸', { exact: true }).filter({ visible: true })).toContainText('960')
  await page.getByRole('button', { name: '添加业务属性' }).filter({ visible: true }).click()
  await visibleBox('属性 1 名称').fill('family')
  await visibleBox('属性 1 值').fill('A')
  await page.getByRole('button', { name: '添加方案', exact: true }).click()
  await visibleBox('方案名称').fill('精细检查')
  await visibleBox('检测项编号').fill('appearance')
  await choose(page, '模型所属项目', '细节项目')
  await choose(page, '视频源', '细节摄像头')
  await choose(page, '模型版本', '模型 B')
  await page.getByRole('button', { name: '使用训练尺寸' }).filter({ visible: true }).click()
  await expect(page.getByLabel('推理尺寸', { exact: true }).filter({ visible: true })).toContainText('736')
  await choose(page, '模型所属项目', '外观项目')
  await expect(page.getByLabel('模型版本', { exact: true }).filter({ visible: true })).not.toContainText('模型 B')
  await choose(page, '模型所属项目', '细节项目')
  await choose(page, '模型版本', '模型 B')
  await expect(page.getByText(/匹配条件重叠。/)).toBeVisible()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await page.getByRole('button', { name: '添加业务属性' }).filter({ visible: true }).click()
  await visibleBox('属性 1 名称').fill('family')
  await visibleBox('属性 1 值').fill('B')
  await page.getByRole('button', { name: '标准检查', exact: true }).click()
  await expect(visibleBox('属性 1 值')).toHaveValue('A')
  await page.getByRole('button', { name: '保存应用' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(writes[0]!.plans.map(plan => plan.model_id)).toEqual(['model-a', 'model-b'])
  expect(writes[0]!.plans.map(plan => plan.project_id)).toEqual(['project-a', 'project-b'])
  expect(writes[0]!.plans.map(plan => plan.source_id)).toEqual(['source', 'detail-source'])
  expect(writes[0]!.plans.map(plan => plan.image_size)).toEqual([960, 736])
  expect(writes[0]).not.toHaveProperty('project_id')
  expect(writes[0]).not.toHaveProperty('source_id')
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await page.getByRole('button', { name: '精细检查', exact: true }).click()
  await expect(visibleBox('属性 1 值')).toHaveValue('B')
  await page.getByRole('button', { name: '添加方案', exact: true }).click()
  await page.getByRole('button', { name: '删除当前方案' }).filter({ visible: true }).click()
  await page.getByRole('button', { name: '确认', exact: true }).click()
  await page.getByRole('button', { name: '保存应用' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(writes[1]!.plans).toEqual(writes[0]!.plans)
  expect(writes[1]!.plans[0]).not.toHaveProperty('plugin_contract')
  await page.getByRole('button', { name: '验证方案匹配', exact: true }).click()
  await page.getByRole('textbox', { name: '匹配检测项编号' }).fill('appearance')
  await page.getByRole('button', { name: '添加业务属性' }).click()
  await visibleBox('属性 1 名称').fill('family')
  await visibleBox('属性 1 值').fill('B')
  await page.getByRole('button', { name: '验证匹配', exact: true }).click()
  await expect(page.getByText(/匹配方案：精细检查/)).toBeVisible()
  await expect(page.getByText(/匹配方案：精细检查/)).toContainText('项目：细节项目')
  await expect(page.getByText(/匹配方案：精细检查/)).toContainText('视频源：细节摄像头')
  await visibleBox('属性 1 值').fill('unknown')
  await expect(page.getByText(/匹配方案：精细检查/)).toHaveCount(0)
  await page.getByRole('button', { name: '验证匹配', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('没有匹配')
  await page.getByRole('button', { name: '关闭', exact: true }).last().click()
  await choose(page, '启动方案', '精细检查')
  await page.getByRole('textbox', { name: '检测产品编号' }).fill('SERIAL-42')
  await page.getByRole('button', { name: '启动检测' }).click()
  await expect(page.getByRole('alert')).toContainText('请重试')
  await page.getByRole('button', { name: '启动检测' }).click()
  await expect(page.getByRole('button', { name: '停止检测' })).toBeVisible()
  expect(starts[0]).toEqual(starts[1])
  expect(starts[1]!.plan_id).toBe(app!.config.plans[1]!.id)
  await expect(page.locator('.session-history')).toContainText('精细检查')
  await page.getByRole('button', { name: '停止检测' }).click()
  await expect(page.getByRole('button', { name: '启动检测' })).toBeEnabled()
  await page.screenshot({ path: 'var/verification/detection-plans.png', fullPage: true })
  expect(errors).toEqual([])
})
