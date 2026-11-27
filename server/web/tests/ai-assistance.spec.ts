import { expect, test, type Page } from '@playwright/test'
import type { Box, AnnotationDocument } from '../src/features/annotations/api'

const project = '1'.repeat(32), image = '2'.repeat(32), category = '3'.repeat(32), job = '4'.repeat(32), item = '5'.repeat(32)
const manual: Box = {id:'6'.repeat(32),category_id:category,kind:'bbox',x:.05,y:.1,width:.2,height:.3}
const candidate: Box = {...manual,id:'7'.repeat(32),x:.5}
const stamp = '2026-11-26T01:00:00Z'
const picture = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500" fill="#e6e9ef"/><rect x="40" y="50" width="160" height="150" fill="#789"/><rect x="400" y="50" width="160" height="150" fill="#789"/></svg>'

async function setup(page: Page) {
  const state = {document:{task:'detect',revision:1,state:'completed',objects:[manual],updated_at:stamp} as AnnotationDocument, reviewed:false, writes:0, generated:0, allowed:true, jobs:true, errors:[] as string[]}
  page.on('pageerror', e=>state.errors.push(e.message))
  await page.route('**/api/**', async route=>{
    const path = new URL(route.request().url()).pathname
    const method = route.request().method()
    if (path === `/api/projects/${project}`) return route.fulfill({json:{id:project,name:'通用零件项目',description:'',task:'detect',archived:false,image_count:1,category_count:1,created_at:stamp,updated_at:stamp}})
    if(path.endsWith('/categories')) return route.fulfill({json:[{id:category,project_id:project,name:'part_a',description:'零件 A',color:'#3468db',created_at:stamp}]})
    if(path.endsWith('/quality')) return route.fulfill({json:{total:1,states:{completed:1,empty:0,unannotated:0},categories:[],tiny_images:0}})
    if(path.endsWith('/original')||path.endsWith('/thumbnail')) return route.fulfill({body:picture,contentType:'image/svg+xml'})
    if(path.endsWith('/annotation')) {
      if(method==='PUT') state.writes++
      return route.fulfill({json:state.document})
    }
    if(path.endsWith('/images')) return route.fulfill({json:{items:[{id:image,project_id:project,filename:'sample.png',width:800,height:500,size_bytes:100,created_at:stamp,annotation_state:state.document.state}],total:1,page:1,page_size:50}})
    if(path==='/api/system/ai') return route.fulfill({json:{revision:1,enabled:true,base_url:'https://vision.example/v1',model:'vision',daily_requests:100,max_output_tokens:4096,has_key:true}})
    if(path.endsWith('/ai/policy')) {
      if(method==='PUT') state.allowed = route.request().postDataJSON().allowed
      return route.fulfill({json:{allowed:state.allowed}})
    }
    if(path.endsWith('/ai/jobs')) {
      if(method==='POST') {
        const values=route.request().postDataJSON()
        expect(values.image_ids).toEqual([image]);expect(values.category_ids).toEqual([category]);expect(values.settings_revision).toBe(1)
        state.generated++;state.jobs=true
        return route.fulfill({json:{id:job}})
      }
      return route.fulfill({json:state.jobs ? [{id:job,state:'succeeded',created_at:stamp,total:1,completed:1}] : []})
    }
    if(path.endsWith(`/ai/jobs/${job}`)) return route.fulfill({json:{id:job,state:'succeeded',model:'vision',base_url:'https://vision.example/v1',items:[{id:item,image_id:image,filename:'sample.png',width:800,height:500,revision:0,state:'succeeded',error:'',attempts:1,reviewed:state.reviewed,result:{outcome:'candidates',boxes:[candidate],note:'待核对'}}]}})
    if(path.endsWith('/review')) {
      const values=route.request().postDataJSON();expect(values.revision).toBe(state.document.revision)
      state.document={...state.document,revision:state.document.revision+1,objects:[manual,...values.boxes]};state.reviewed=true
      return route.fulfill({json:state.document})
    }
    if(path==='/api/system') return route.fulfill({json:{services:[]}})
    return route.fulfill({status:404,json:{message:`unhandled ${path}`}})
  })
  await page.goto(`/projects/${project}/annotate`)
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  return state
}

test('AI review is explicit, shows existing context, persists receipt and reloads the workbench',async({page})=>{
  const state=await setup(page)
  await page.getByRole('button',{name:'AI 样例标注',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'AI 样例辅助标注'})
  await dialog.getByRole('button',{name:'审核候选'}).click()
  await expect(dialog.getByText('生成后正式标注已变化。',{exact:false})).toBeVisible()
  await expect(dialog.locator('[data-box-id]')).toHaveCount(1)
  expect(state.writes).toBe(0);expect(state.reviewed).toBe(false)
  await page.setViewportSize({width:1920,height:1080})
  await page.screenshot({path:'var/verification/ai-candidate-review.png'})
  await dialog.getByRole('button',{name:'确认采纳 1 个候选'}).click()
  await expect(dialog.getByText('已生成 · 已审核')).toBeVisible()
  await dialog.getByRole('button',{name:'关闭',exact:true}).click()
  await expect(page.locator('.annotation-object')).toHaveCount(2)
  expect(state.document.objects[0]).toEqual(manual)
  expect(state.errors).toEqual([])
})

test('generation requires project consent and reopening restores saved tasks',async({page})=>{
  const state=await setup(page);state.allowed=false;state.jobs=false
  await page.getByRole('button',{name:'AI 样例标注',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'AI 样例辅助标注'})
  const generate=dialog.getByRole('button',{name:'为所选 1 张图片生成候选'})
  await expect(generate).toBeDisabled()
  await dialog.getByRole('checkbox').click()
  await expect(dialog.getByRole('checkbox')).toBeChecked()
  await expect(generate).toBeEnabled();await generate.click()
  await expect(dialog.getByRole('button',{name:'审核候选'})).toBeVisible()
  expect(state.generated).toBe(1);expect(state.writes).toBe(0)
  await dialog.getByRole('button',{name:'关闭',exact:true}).click()
  await page.getByRole('button',{name:'AI 样例标注',exact:true}).click()
  await expect(dialog.getByRole('button',{name:'审核候选'})).toBeVisible()
  expect(state.errors).toEqual([])
})

test('rejecting all candidates leaves existing manual objects intact',async({page})=>{
  const state=await setup(page)
  await page.getByRole('button',{name:'AI 样例标注',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'AI 样例辅助标注'})
  await dialog.getByRole('button',{name:'审核候选'}).click()
  await dialog.getByRole('button',{name:'拒绝全部候选'}).click()
  await dialog.getByRole('button',{name:'完成审核，不新增标注'}).click()
  expect(state.document.objects).toEqual([manual])
  expect(state.errors).toEqual([])
})

test('category reference upload requires a target region and persists instructions and examples',async({page})=>{
  const state=await setup(page)
  let revision=0, instructions='', uploaded=false
  const profile=()=>({revision,instructions,references:uploaded?[{id:'8'.repeat(32),kind:'example',note:'installed view'}]:[]})
  await page.route(`**/api/projects/${project}/categories/${category}/ai**`,async route=>{
    const path=new URL(route.request().url()).pathname
    if(path.endsWith('/references') && route.request().method()==='POST') {
      const body=route.request().postDataJSON()
      expect(body.region).toEqual({x:0,y:0,width:1,height:1});expect(body.image_base64.length).toBeGreaterThan(30)
      expect(body.revision).toBe(revision);uploaded=true;revision++
    } else if(route.request().method()==='PUT') {
      instructions=route.request().postDataJSON().instructions;revision++
    } else if(path.includes('/references/')) return route.fulfill({body:picture,contentType:'image/svg+xml'})
    return route.fulfill({json:profile()})
  })
  await page.goto(`/projects/${project}/categories`)
  await page.getByRole('button',{name:'AI 参考资料',exact:true}).click()
  const dialog=page.getByRole('dialog')
  await dialog.getByPlaceholder('描述外观特征、易混淆零件，以及遮挡时的标注规则').fill('只标注可见部分')
  await dialog.getByRole('button',{name:'保存说明'}).click()
  await expect.poll(()=>instructions).toBe('只标注可见部分')
  const png=await page.evaluate(()=>{const c=document.createElement('canvas');c.width=40;c.height=40;const ctx=c.getContext('2d')!;ctx.fillStyle='#8899aa';ctx.fillRect(0,0,40,40);return c.toDataURL('image/png').split(',')[1]!})
  await dialog.locator('input[type=file]').setInputFiles({name:'part.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')})
  await expect(dialog.getByRole('button',{name:'保存框选样例'})).toBeDisabled()
  await dialog.getByRole('button',{name:'整张图片就是参考零件'}).click()
  await dialog.getByPlaceholder('说明此图片的特征或容易混淆的原因').fill('installed view')
  await dialog.getByRole('button',{name:'保存框选样例'}).click()
  await expect(dialog.getByText('正向样例',{exact:true})).toBeVisible()
  expect(uploaded).toBe(true);expect(state.errors).toEqual([])
})

test('AI configuration never loads an existing key into the browser or resends a blank one',async({page})=>{
  const state=await setup(page)
  await page.route('**/api/detection/plugins/status',route=>route.fulfill({json:[]}))
  let saved=false
  await page.route('**/api/system/ai',async route=>{
    const config={revision:1,enabled:true,base_url:'https://vision.example/v1',model:'vision',daily_requests:100,max_output_tokens:4096,has_key:true}
    if(route.request().method()==='PUT') {
      const body=route.request().postDataJSON();expect(body.api_key).toBeNull();expect(body).not.toHaveProperty('has_key');saved=true
    }
    return route.fulfill({json:config})
  })
  await page.goto('/system/settings')
  await expect(page.getByPlaceholder('密钥仅保存在服务端')).toHaveValue('')
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByText('AI 配置已保存')).toBeVisible()
  expect(saved).toBe(true);expect(state.errors).toEqual([])
})

test('project AI task route survives refresh, supports review and protects unconfirmed edits', async ({ page }) => {
  const state = await setup(page)
  await page.goto(`/projects/${project}/ai-tasks?job=${job}`)
  await expect(page.getByRole('region', { name: '项目 AI 任务' })).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '审核候选' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: '当前位置' })).toContainText('通用零件项目')
  await expect(page.getByRole('navigation', { name: '项目导航' }).getByRole('link', { name: 'AI 任务' })).toHaveClass(/active/)
  await page.reload()
  await page.getByRole('button', { name: '审核候选' }).click()
  page.once('dialog', dialog => dialog.dismiss())
  await page.getByRole('link', { name: '系统设置', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/ai-tasks\\?job=${job}$`))
  await page.getByRole('button', { name: '确认采纳 1 个候选' }).click()
  await expect(page.getByText('已生成 · 已审核')).toBeVisible()
  expect(state.reviewed).toBe(true)
  await page.getByRole('link', { name: '系统设置', exact: true }).click()
  await expect(page).toHaveURL(/\/system\/settings$/)
  expect(state.errors).toEqual([])
})

test('selecting a task recovers from an invalid task URL and updates the reload address', async ({ page }) => {
  await setup(page)
  await page.goto(`/projects/${project}/ai-tasks?job=missing`)
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByRole('button', { name: '审核候选' })).toHaveCount(0)
  await page.locator('.ai-job-body .n-select').click()
  await page.getByText('1/1 · 已生成', { exact: false }).click()
  await expect(page).toHaveURL(new RegExp(`/ai-tasks\\?job=${job}$`))
  await expect(page.getByRole('button', { name: '审核候选' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: '审核候选' })).toBeVisible()
})
