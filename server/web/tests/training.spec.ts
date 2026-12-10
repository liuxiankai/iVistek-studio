import { controlLabel } from './fixtures/control-label'
import { expect, test } from '@playwright/test'

const projectId = '11111111111111111111111111111111'
const datasetId = '22222222222222222222222222222222'
const taskId = '33333333333333333333333333333333'
const project = {
  id: projectId,
  name: '阀体检测',
  description: '',
  task: 'detect',
  archived: false,
  image_count: 1000,
  category_count: 2,
  created_at: '2026-11-04T01:00:00Z',
  updated_at: '2026-11-04T01:00:00Z',
}
const version = { id: datasetId, name: 'V1 首批数据', report: { total: 1000 } }

for (const operation of ['parameters', 'weights'] as const) {
  test(`review iteration carries its source and independently applies ${operation}`, async ({
    page,
  }) => {
    const runId = '4'.repeat(32),
      oldDataset = '5'.repeat(32),
      modelName = '外观检测基线'
    const revised = {
      ...version,
      name: 'V2 弹垫复核',
      source_validation_id: runId,
      report: { total: 250, splits: { train: 200, val: 40, test: 10 }, categories: [] },
    }
    const options = {
      preset: 'yolo26m.pt',
      base_model_id: null,
      name: modelName,
      dataset_id: oldDataset,
      epochs: 45,
      image_size: 960,
      batch: 3,
      device: 'cpu',
      seed: 17,
      workers: 0,
      amp: false,
      image_cache: 'off',
    }
    const prior = {
      id: taskId,
      name: modelName,
      project_id: projectId,
      dataset_id: oldDataset,
      state: 'succeeded',
      options,
    }
    let sent: Record<string, unknown> | undefined
    await page.route('**/api/**', (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
      if (path.endsWith('/training/environment'))
        return route.fulfill({ json: { installed: true, reachable: true } })
      if (path.endsWith('/datasets')) return route.fulfill({ json: { items: [revised], total: 1 } })
      if (path.endsWith(`/validations/${runId}`))
        return route.fulfill({
          json: {
            id: runId,
            model_id: taskId,
            name: 'V1 漏检复核',
            context: { model_name: modelName },
          },
        })
      if (path.endsWith(`/training/${taskId}`)) return route.fulfill({ json: prior })
      if (path.endsWith('/training') && route.request().method() === 'POST') {
        sent = route.request().postDataJSON()
        return route.fulfill({ status: 409, json: { message: '已记录测试请求' } })
      }
      return route.fulfill({ json: { items: [], total: 0 } })
    })
    await page.goto(`/projects/${projectId}/training?dataset=${datasetId}`)
    const dialog = page.getByRole('dialog', { name: '创建训练任务' }),
      summary = dialog.getByRole('complementary', { name: '本次训练摘要' })
    await expect(dialog.getByLabel('参考项目模型', { exact: true }).locator('xpath=ancestor::*[contains(concat(" ",@class," ")," ant-select ")][1]')).toContainText(new RegExp(modelName))
    await expect(summary).toContainText(revised.name)
    await dialog.getByLabel('任务名称').fill('弹垫复核 · 第二轮')
    await dialog
      .getByRole('button', { name: operation === 'parameters' ? '沿用训练参数' : '使用该权重微调' })
      .click()
    if (operation === 'parameters') {
      await expect(summary).toContainText('YOLO26n')
      await expect(summary).toContainText('45 轮 / 960 px')
      await expect(summary).toContainText('训练参数与参考模型一致')
      await page.screenshot({ path: 'var/verification/training-iteration-setup.png' })
    } else {
      await expect(summary).toContainText(modelName)
      await expect(summary).toContainText('100 轮 / 640 px')
    }
    await dialog.getByRole('button', { name: '开始训练' }).click()
    await expect.poll(() => sent).toBeTruthy()
    expect(sent).toMatchObject({
      dataset_id: datasetId,
      name: '弹垫复核 · 第二轮',
      ...(operation === 'weights'
        ? {
            base_model_id: taskId,
            preset: '',
            epochs: 100,
            image_size: 640,
            device: 'auto',
            batch: 8,
          }
        : {
            base_model_id: null,
            preset: 'yolo26n.pt',
            epochs: 45,
            image_size: 960,
            batch: 3,
            device: 'cpu',
            seed: 17,
            workers: 0,
            amp: false,
            image_cache: 'off',
          }),
    })
  })
}



test('missing training engine keeps submission disabled and allows recheck', async ({ page }) => {
  let installed = false
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/training/environment'))
      return route.fulfill({
        json: { installed, reachable: true, engine_version: '', message: '尚未安装训练引擎' },
      })
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    return route.fulfill({
      json: {
        items: path.endsWith('/datasets') ? [version] : [],
        total: 0,
        page: 1,
        page_size: 20,
      },
    })
  })
  await page.goto(`/projects/${projectId}/training?dataset=${datasetId}`)
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: '任务名称' }).fill('环境检查')
  await expect(dialog).toContainText('尚未安装训练引擎')
  await expect(dialog.getByRole('button', { name: '开始训练' })).toBeDisabled()
  installed = true
  await dialog.getByRole('button', { name: '重新检查' }).click()
  await expect(dialog.getByRole('button', { name: '开始训练' })).toBeEnabled()
})

test('training identifies uncovered classes and resets acknowledgement when changing dataset', async ({
  page,
}) => {
  const secondId = '44444444444444444444444444444444'
  const report = {
    total: 30,
    splits: { train: 20, val: 10, test: 0 },
    categories: [
      { id: 'a', name: 'part_a', description: '待补充零件', train: 0, val: 3 },
      { id: 'b', name: 'part_b', description: '稀少零件', train: 2, val: 0 },
    ],
  }
  let submitted = 0
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/training/environment'))
      return route.fulfill({ json: { installed: true, reachable: true } })
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/datasets'))
      return route.fulfill({
        json: {
          items: [
            { ...version, report },
            { ...version, id: secondId, name: 'V2 补充样本', report },
          ],
          total: 2,
          page: 1,
          page_size: 20,
        },
      })
    if (path.endsWith('/training') && route.request().method() === 'POST') submitted++
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } })
  })
  await page.goto(`/projects/${projectId}/training?dataset=${datasetId}`)
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: '任务名称', exact: true }).fill('数据覆盖检查')
  await expect(dialog).toContainText('部分类别没有训练样本')
  await expect(dialog).toContainText('part_a · 待补充零件')
  await expect(dialog).toContainText('part_b（2 个）')
  await expect(dialog).toContainText('整体分数不能代表这些类别的效果')
  const submit = dialog.getByRole('button', { name: '开始训练' })
  await expect(submit).toBeDisabled()
  await controlLabel(dialog.getByRole('checkbox', { name: '本次暂不要求识别这些类别，继续训练' })).check()
  await expect(submit).toBeEnabled()
  await dialog.getByRole('combobox').first().click()
  await page.getByRole('option',{name:'V2 补充样本 · 30 张图片',exact:true}).click()
  await expect(submit).toBeDisabled()
  await expect(dialog.getByRole('checkbox')).not.toBeChecked()
  expect(submitted).toBe(0)
})


