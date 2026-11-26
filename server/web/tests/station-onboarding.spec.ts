import { test, expect } from '@playwright/test'
import { spawn, type ChildProcess } from 'node:child_process'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { resolve, join } from 'node:path'

test('onboarding explains connection, checks registration and opens the registered station', async ({ page }) => {
  let registered = false
  const station = { id: 'station-A01', name: '装配工位', hostname: 'workstation', os: 'Windows', agent_version: '0.1.0', enabled: true, online: true, last_seen: Date.now() / 1000, revision: 0, applied_revision: 0, config_state: 'applied', config_error: '', sources: [], statuses: [] }
  await page.route('**/api/stations**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/connection/pairing')) return route.fulfill({ json: { code: 'test-only-pairing-code-1234567890', expires_in: 300 } })
    if (path.endsWith('/connection/setup')) return route.fulfill({ json: { platform_id: 'platform-local', platform_address: '127.0.0.1:45101', local_only: true, tls: false, token_env: 'IVISTEK_RPC_TOKEN' } })
    if (path.endsWith('/station-A01')) return registered ? route.fulfill({ json: station }) : route.fulfill({ status: 404, json: { message: '不存在' } })
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } })
  })
  await page.goto('/stations')
  await page.getByRole('button', { name: '接入工位', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '接入工位' })
  await expect(dialog).toContainText('iVistek-station.exe')
  await dialog.getByRole('button', { name: '生成配对码', exact: true }).click()
  await expect(dialog).toContainText('test-only-pairing-code-1234567890')
  await dialog.getByText('另一台工位电脑', { exact: true }).click()
  await expect(dialog).toContainText('当前平台仅监听本机')
  await expect(dialog).toContainText('45101')
  await dialog.getByRole('textbox', { name: '要检查的工位编号' }).fill('station-A01')
  await dialog.getByRole('button', { name: '检查接入状态' }).click()
  await expect(dialog.getByRole('status')).toContainText('尚未收到此工位注册')
  await expect(dialog.getByRole('button', { name: '配置此工位视频源' })).toBeDisabled()
  registered = true
  await dialog.getByRole('button', { name: '检查接入状态' }).click()
  await expect(dialog.getByRole('status')).toContainText('已在线')
  await page.screenshot({ path: 'var/verification/station-onboarding.png', fullPage: true })
  await dialog.getByRole('textbox', { name: '要检查的工位编号' }).fill('station-B02')
  await expect(dialog.getByRole('button', { name: '配置此工位视频源' })).toBeDisabled()
  await dialog.getByRole('textbox', { name: '要检查的工位编号' }).fill('station-A01')
  await dialog.getByRole('button', { name: '检查接入状态' }).click()
  await expect(dialog.getByRole('button', { name: '配置此工位视频源' })).toBeEnabled()
  await dialog.getByRole('button', { name: '配置此工位视频源' }).click()
  await expect(page.getByRole('dialog', { name: '配置工位' })).toBeVisible()
  await expect(page.getByLabel('工位名称', { exact: true })).toHaveValue('装配工位')
})

test('real local setup page validates credentials, saves a configuration and survives reload', async ({ page }) => {
  test.setTimeout(45000)
  const root = resolve('../..')
  const interpreter = resolve(root, process.platform === 'win32' ? 'station/.venv/Scripts/python.exe' : 'station/.venv/bin/python')
  const directory = await mkdtemp(join(tmpdir(), 'ivistek-setup-browser-'))
  const config = join(directory, 'station.toml')
  const dataDir = join(directory, 'data')
  const original = `[nodes.station]\nservice_id = "station-test"\ndata_dir = ${JSON.stringify(dataDir)}\n[nodes.station.endpoint]\naddress = "127.0.0.1:45184"\n[remotes.platform]\nservice_id = "platform-test"\n[remotes.platform.endpoint]\naddress = "127.0.0.1:1"\n`
  await writeFile(config, original)
  let child: ChildProcess | undefined
  try {
    child = spawn(interpreter, ['-m', 'ivistek_station.setup.web', '--config', config, '--no-browser'], { cwd: resolve(root, 'station'), windowsHide: true, env: { ...process.env, PYTHONUTF8: '1', IVISTEK_RPC_TOKEN: '' }, stdio: ['ignore', 'pipe', 'pipe'] })
    const processHandle = child
    const url = await new Promise<string>((accept, reject) => {
      let output = ''
      const timer = setTimeout(() => reject(new Error('Local setup did not start')), 12000)
      processHandle.once('error', error => { clearTimeout(timer); reject(error) })
      processHandle.once('exit', () => { clearTimeout(timer); reject(new Error('Local setup exited before readiness')) })
      processHandle.stdout?.on('data', data => {
        output += data.toString()
        const match = output.match(/http:\/\/127\.0\.0\.1:\d+\/#[\w-]+/)
        if (match) { clearTimeout(timer); accept(match[0]) }
      })
    })
    const errors: string[] = []
    page.on('pageerror', error => errors.push(error.message))
    await page.goto(url)
    await expect(page.getByLabel('工位编号', { exact: true })).toHaveValue('station-test')
    await page.getByLabel('接入凭据', { exact: true }).fill('bad-token')
    await page.getByRole('button', { name: '仅保存配置' }).click()
    await expect(page.getByRole('alert')).toContainText('32～512')
    expect(await readFile(config, 'utf8')).toBe(original)
    const secret = 'browser-test-only-credential-123456789'
    await page.getByLabel('接入凭据', { exact: true }).fill(secret)
    await page.getByRole('button', { name: '测试连接' }).click()
    await expect(page.getByRole('alert')).toContainText('无法连接平台', { timeout: 10000 })
    await page.getByRole('button', { name: '仅保存配置' }).click()
    await expect(page.getByRole('alert')).toContainText('配置已保存')
    await expect(page.getByLabel('接入凭据', { exact: true })).toHaveValue('')
    expect(await readFile(config, 'utf8')).not.toContain(secret)
    expect(await page.evaluate(() => JSON.stringify({ ...sessionStorage, ...localStorage }))).not.toContain(secret)
    await page.reload()
    await expect(page.getByLabel('接入凭据', { exact: true })).toHaveAttribute('placeholder', /已在当前设置进程中提供/)
    await page.getByLabel('使用证书连接', { exact: false }).check()
    await expect(page.getByLabel('CA 证书路径', { exact: true })).toBeVisible()
    await page.getByLabel('使用证书连接', { exact: false }).uncheck()
    await page.screenshot({ path: 'var/verification/station-local-setup.png', fullPage: true })
    expect(errors).toEqual([])
  } finally {
    if (child && child.exitCode === null) {
      const exited = new Promise<void>(accept => child!.once('exit', () => accept()))
      child.kill()
      await exited
    }
    await rm(directory, { recursive: true, force: true })
  }
})


test('native wizard uses one-time pairing, saves locally and shows the handoff', async ({ page }) => {
  test.setTimeout(45000)
  const root = resolve('../..')
  const directory = await mkdtemp(join(tmpdir(), 'ivistek-native-setup-browser-'))
  const interpreter = resolve(root, process.platform === 'win32' ? 'server/.venv/Scripts/python.exe' : 'server/.venv/bin/python')
  const script = join(directory, 'harness.py')
  await writeFile(script, `import os, socket, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1] + '/station/src')
from ivistek_runtime.native_product import default_config
from ivistek_runtime.installation.releases import write_config
from ivistek_runtime.health import serve
from ivistek_runtime.local_connection import publish
from ivistek_platform.modules.stations.pairing import Pairing
from ivistek_contracts.v1.pairing_pb2_grpc import add_StationPairingServicer_to_server
from ivistek_station.setup.native import run
root=Path(sys.argv[2])
os.environ['IVISTEK_RPC_TOKEN']='browser-native-test-credential-123456789'
platform=default_config(root/'server', 'server').nodes['platform']
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]
platform.endpoint.address=f'127.0.0.1:{port}'
station=default_config(root/'station', 'station')
station.remotes['platform'].endpoint=platform.endpoint
path=root/'station.toml'
write_config(path,station)
control=station.nodes['station'].data_dir/'.launcher'
(control/'control').mkdir(parents=True)
pairing=Pairing(platform)
print('TEST_PAIRING='+pairing.issue()['code'],flush=True)
with serve('platform',platform,lambda server:add_StationPairingServicer_to_server(pairing,server)):
    with publish(platform):
        os.environ.pop('IVISTEK_RPC_TOKEN')
        run(path,control,root,open_browser=False)
`)
  let child: ChildProcess | undefined
  try {
    child = spawn(interpreter, [script, root, directory], { windowsHide: true, env: { ...process.env, PYTHONUTF8: '1', LOCALAPPDATA: join(directory, 'account') }, stdio: ['ignore', 'pipe', 'pipe'] })
    const handle = child
    const info = await new Promise<{url: string; code: string}>((accept, reject) => {
      let output = ''
      const timer = setTimeout(() => reject(new Error('Native setup did not become ready: ' + output)), 15000)
      handle.once('error', error => { clearTimeout(timer); reject(error) })
      handle.once('exit', () => { clearTimeout(timer); reject(new Error('Setup exited before readiness: ' + output)) })
      handle.stderr?.on('data', data => { output += data.toString() })
      handle.stdout?.on('data', data => {
        output += data.toString()
        const url = output.match(/http:\/\/127\.0\.0\.1:\d+\/#[\w-]+/)
        const code = output.match(/TEST_PAIRING=([\w-]+)/)
        if (url && code) { clearTimeout(timer); accept({ url: url[0], code: code[1] }) }
      })
    })
    const errors: string[] = []
    page.on('pageerror', error => errors.push(error.message))
    await page.goto(info.url)
    await expect(page.getByRole('heading', { name: '连接你的平台' })).toBeVisible()
    await page.getByLabel('使用配对码', { exact: true }).check()
    await page.getByRole('textbox', { name: '配对码', exact: true }).fill('invalid')
    await page.getByRole('button', { name: '测试连接', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('配对码无效')
    await page.getByRole('textbox', { name: '配对码', exact: true }).fill(info.code)
    await page.getByRole('button', { name: '测试连接', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('验证通过')
    await expect(page.getByRole('textbox', { name: '配对码', exact: true })).toHaveValue('')
    await page.screenshot({ path: 'var/verification/native-station-wizard.png', fullPage: true })
    await page.getByRole('button', { name: '连接并启动', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('连接信息已保存')
    await expect(page.getByRole('button', { name: '连接并启动', exact: true })).toBeDisabled()
    expect(await readFile(join(directory, 'station.toml'), 'utf8')).not.toContain('browser-native-test-credential')
    expect(await page.evaluate(() => JSON.stringify({ ...sessionStorage, ...localStorage }))).not.toContain('browser-native-test-credential')
    expect(errors).toEqual([])
  } finally {
    if (child && child.exitCode === null) {
      const exited = new Promise<void>(accept => child!.once('exit', () => accept()))
      child.kill()
      await exited
    }
    await rm(directory, { recursive: true, force: true })
  }
})
