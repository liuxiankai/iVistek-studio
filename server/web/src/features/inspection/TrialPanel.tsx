import { Collapse, Tag, Upload } from 'antd'
import { Select, Slider, InputNumber } from 'antd'
import { Card, Typography, Flex } from 'antd'
import { Camera, FileImage, ImagePlus, Play, Square, SquareDashed } from 'lucide-react'
import { ActionButton } from '../../components/controls'
import { HttpError, message, request } from '../../lib/http'
import { observable } from 'mobx'
import { trialPlayback } from './trialPlayback'
import {
  afterPaint,
  derive,
  observe,
  onDispose,
  shallowState,
  state,
  view,
} from '../../lib/viewModel'
import TrialResults, { trialModels } from './TrialResults'
import './trial.css'
import RegionOverlay from './RegionOverlay'
import { cameraSample } from './cameraSample'
import {
  type Definition,
  type Device,
  type Model,
  modes,
  type Rect,
  referenceThresholdError,
  regionNames,
  type Regions,
  type Result,
} from './types'

type Props = {
  base: string
  models: Model[]
  definition: Definition
  device?: Device
  camera: string
  regions: Regions
  fps: number
} & {
  onRegions?: (...args: [Regions]) => void
  onBusy?: (...args: [boolean]) => void
  onResult?: (...args: [Result | undefined]) => void
}
export default view<Props>((props) => {
  const names = derive(() => regionNames(props.definition))
  const selectedRegion = state('')
  observe(
    names,
    (list) => {
      if (!list.includes(selectedRegion.value))
        selectedRegion.value = list.find((n) => !props.regions[n]) || list[0] || ''
    },
    { immediate: true },
  )
  const canvas = state<HTMLCanvasElement>()
  const player = state<HTMLVideoElement>()
  let activePlayback: ReturnType<typeof trialPlayback> | undefined
  let media: HTMLImageElement | HTMLVideoElement | undefined
  let url = '',
    controller: AbortController | undefined,
    generation = 0,
    mediaEpoch = 0
  const sourceName = state(''),
    loaded = state(false),
    aspect = state(1.5),
    duration = state(0),
    position = state(0)
  const error = state(''),
    busy = state(false),
    loading = state(false),
    sampling = state(2)
  observe(
    () => props.fps,
    (v) => (sampling.value = v),
    { immediate: true },
  )
  const records = shallowState(
    observable.array<{ at: number; result: Result }>([], { deep: false }),
  )
  const interrupted = shallowState<{ id: string; image: Blob } | undefined>(undefined)
  const selected = state(0),
    final = state<Result>(),
    current = derive(() => records.value[selected.value]?.result)
  const displayed = derive(() =>
    final.value || busy.value || records.value[selected.value]?.at === position.value
      ? current.value
      : undefined,
  )
  const boxes = derive(() => displayed.value?.boxes || [])
  const references = derive(
    () => props.definition.workflow?.nodes.filter((n) => n.kind === 'reference') ?? [],
  )
  const referenceOnly = derive(
    () =>
      !!props.definition.reference_check ||
      (props.definition.mode === 'single' &&
        references.value.length === 1 &&
        !props.definition.workflow?.nodes.some((n) => n.kind === 'count' || n.kind === 'kit')),
  )
  const models = derive(() => trialModels(props.definition, props.models))
  const seen = shallowState(new Map<string, Map<string, number>>())
  const stopped = state(false),
    expanded = state(false)
  const matches = derive(
    () =>
      displayed.value?.items?.flatMap((i) =>
        i.match_region &&
        i.frame === current.value?.frame &&
        (!i.node_id || references.value.some((n) => n.id === i.node_id))
          ? [{ region: i.match_region, passed: i.passed, name: i.name }]
          : [],
      ) ?? [],
  )
  observe(current, (r) => props.onResult?.(r))
  const readyToRun = derive(() => {
    const check = props.definition.reference_check
    return (
      loaded.value &&
      !loading.value &&
      sampling.value >= 0.1 &&
      sampling.value <= 30 &&
      (!check || (!!check.sample && !referenceThresholdError(check)))
    )
  })
  const targetRegions = derive(() => {
    const sample = props.definition.reference_check?.sample
    return sample
      ? { 基准区域: sample.region }
      : {
          ...Object.fromEntries(regionsDrawn.value),
          ...Object.fromEntries(
            references.value.flatMap((n, i) =>
              n.sample ? [[n.name + ' · ' + (i + 1), n.sample.region]] : [],
            ),
          ),
        }
  })
  const regionsDrawn = derive(() =>
    Object.entries(props.regions).filter(([name]) => names.value.includes(name)),
  )
  function resetTrial() {
    interrupted.value = undefined
    error.value = ''
    seen.value = new Map()
    stopped.value = false
    expanded.value = false
    final.value = undefined
    records.value.clear()
    selected.value = 0
  }
  observe(
    () => [props.definition, props.regions, props.camera, sampling.value],
    () => {
      if (busy.value) stop()
      resetTrial()
    },
    { deep: true },
  )
  observe(
    () => props.camera,
    () => {
      clearMedia()
      sourceName.value = ''
    },
  )
  function clearMedia() {
    mediaEpoch++
    loading.value = false
    loaded.value = false
    duration.value = 0
    position.value = 0
    if (media instanceof HTMLVideoElement) {
      media.pause()
      media.removeAttribute('src')
      media.load()
    }
    media = undefined
    if (url) {
      URL.revokeObjectURL(url)
      url = ''
    }
  }
  function draw() {
    if (!canvas.value || !media) return
    const w = media instanceof HTMLVideoElement ? media.videoWidth : media.naturalWidth
    const h = media instanceof HTMLVideoElement ? media.videoHeight : media.naturalHeight
    const scale = Math.min(1, 1920 / Math.max(w, h))
    const width = Math.max(1, Math.round(w * scale)),
      height = Math.max(1, Math.round(h * scale))
    if (canvas.value.width !== width) canvas.value.width = width
    if (canvas.value.height !== height) canvas.value.height = height
    aspect.value = w / h
    canvas.value.getContext('2d')?.drawImage(media, 0, 0, canvas.value.width, canvas.value.height)
  }
  function once(element: HTMLMediaElement, event: string, setup: () => void) {
    return new Promise<void>((resolve, reject) => {
      const cleanup = () => {
        element.removeEventListener(event, ok)
        element.removeEventListener('error', bad)
        clearTimeout(timer)
      }
      const ok = () => {
          cleanup()
          resolve()
        },
        bad = () => {
          cleanup()
          reject(new Error('无法读取视频画面'))
        }
      const timer = setTimeout(bad, 12000)
      element.addEventListener(event, ok)
      element.addEventListener('error', bad)
      setup()
    })
  }
  async function source(file: Blob, name: string) {
    clearMedia()
    resetTrial()
    error.value = ''
    loading.value = true
    const epoch = mediaEpoch
    url = URL.createObjectURL(file)
    try {
      if (file.type.startsWith('video/')) {
        const v = document.createElement('video')
        v.preload = 'auto'
        v.muted = true
        v.playsInline = true
        media = v
        await once(v, 'loadeddata', () => {
          v.src = url
        })
        if (epoch !== mediaEpoch) return
        if (!Number.isFinite(v.duration) || v.duration <= 0) throw Error('无法获取录像时长')
        duration.value = v.duration
      } else {
        const img = new Image()
        media = img
        img.src = url
        await img.decode()
      }
      if (epoch !== mediaEpoch) return
      loaded.value = true
      sourceName.value = name
      await afterPaint()
      draw()
    } catch (e) {
      if (epoch === mediaEpoch) {
        error.value = message(e)
        clearMedia()
        loading.value = false
      }
    } finally {
      if (epoch === mediaEpoch) loading.value = false
    }
  }
  async function snapshot() {
    if (!props.device || !props.camera) return
    const epoch = mediaEpoch
    loading.value = true
    error.value = ''
    try {
      const image = await cameraSample(props.base, props.device.id, props.camera)
      if (epoch === mediaEpoch) await source(image, '相机实拍图')
    } catch (e) {
      if (epoch === mediaEpoch) error.value = message(e)
    } finally {
      if (epoch === mediaEpoch) loading.value = false
    }
  }
  async function seek(at: number, preview = true) {
    if (media instanceof HTMLVideoElement && Math.abs(media.currentTime - at) > 0.00005) {
      const v = media
      await once(v, 'seeked', () => {
        v.currentTime = at
      })
    }
    if (preview) {
      position.value = at
      if (player.value) player.value.currentTime = at
    }
    draw()
  }
  async function show(index: number) {
    const record = records.value[index]
    if (!record || busy.value) return
    try {
      await seek(record.at)
      selected.value = index
    } catch (e) {
      error.value = message(e)
    }
  }
  function setRegion(rect: Rect) {
    if (!selectedRegion.value || busy.value) return
    props.onRegions?.({ ...props.regions, [selectedRegion.value]: rect })
    selectedRegion.value =
      names.value.find((n) => n !== selectedRegion.value && !props.regions[n]) ||
      selectedRegion.value
  }
  function stop() {
    stopped.value = busy.value
    generation++
    controller?.abort()
    activePlayback?.stop()
    busy.value = false
    props.onBusy?.(false)
  }
  async function run() {
    if (!canvas.value || !media || busy.value) return
    const token = ++generation
    busy.value = true
    props.onBusy?.(true)
    error.value = ''
    const resume = interrupted.value
    if (!resume) resetTrial()
    interrupted.value = undefined
    const abort = new AbortController()
    controller = abort
    let playback: ReturnType<typeof trialPlayback> | undefined
    let stage = '创建试运行'
    try {
      const trial = resume
        ? { request_id: resume.id }
        : await request<Result>(props.base + '/previews', {
            method: 'POST',
            signal: abort.signal,
            body: JSON.stringify({
              definition: props.definition,
              regions: Object.fromEntries(regionsDrawn.value),
              device_id: props.device?.id || '',
            }),
          })
      const continuous = props.definition.mode === 'continuous'
      const total =
        continuous && duration.value ? Math.max(1, Math.ceil(duration.value * sampling.value)) : 1
      if (continuous && player.value) {
        position.value = records.value.length / sampling.value
        playback = trialPlayback(
          player.value,
          sampling.value,
          total,
          (index) => {
            selected.value = index
            position.value = records.value[index].at
          },
          records.value.length,
        )
        activePlayback = playback
      }
      const first = records.value.length
      for (let i = first; i < total; i++) {
        if (token !== generation) return
        const at = continuous && duration.value ? i / sampling.value : position.value
        stage = '第 ' + (i + 1) + ' 帧'
        await seek(at, !playback)
        const blob =
          i === first && resume
            ? resume.image
            : await new Promise<Blob | null>((resolve) =>
                canvas.value?.toBlob(resolve, 'image/jpeg', 0.86),
              )
        if (!blob || blob.size > 1900 * 1024) throw Error('样图过大，请缩小后再试运行')
        const path = props.base + '/previews/' + trial.request_id + '/frames/' + (i + 1)
        const last = continuous && i === total - 1
        const send = () =>
          request<Result>(path + (last ? '?last_frame=true' : ''), {
            method: 'POST',
            body: blob,
            signal: abort.signal,
            timeoutMs: 65000,
          })
        let result: Result
        for (let attempt = 0; ; attempt++) {
          abort.signal.throwIfAborted()
          try {
            result = await send()
            break
          } catch (e) {
            if (
              abort.signal.aborted ||
              (e instanceof HttpError && e.status < 500 && ![408, 429].includes(e.status))
            )
              throw e
            if (attempt === 2) {
              if (continuous && duration.value)
                interrupted.value = { id: trial.request_id, image: blob }
              throw e
            }
            // Identical bytes and sequence replay an already committed frame safely.
            await new Promise((resolve) => setTimeout(resolve, 400 * (attempt + 1)))
          }
        }
        if (token !== generation) return
        if (result.state === 'failed') {
          final.value = result
          return
        }
        function remember(key: string, category: string) {
          let classes = seen.value.get(key)
          if (!classes) {
            classes = new Map()
            seen.value.set(key, classes)
          }
          if (!classes.has(category)) classes.set(category, result.frame)
        }
        for (const box of result.boxes ?? []) remember(box.model_id, box.category)
        for (const item of result.items ?? []) {
          if (
            item.node_id &&
            props.definition.workflow?.nodes.some((n) => n.id === item.node_id && n.kind === 'kit')
          )
            for (const observation of item.observations)
              if (observation.passed) remember('kit:' + item.node_id, observation.reason)
        }
        records.value.push({ at, result })
        if (playback) playback.push(i + 1)
        else selected.value = i
      }
      const latest = records.value.at(-1)?.result
      stage = '结束判定'
      const result =
        continuous && latest?.state === 'open'
          ? await request<Result>(props.base + '/previews/' + trial.request_id + '/finish', {
              method: 'POST',
              signal: abort.signal,
            })
          : latest
      if (playback) {
        await playback.drain(abort.signal)
        if (token !== generation) return
        selected.value = total - 1
        position.value = duration.value
      }
      if (token === generation) final.value = result
    } catch (e) {
      if (token === generation)
        error.value =
          stage + '：' + message(e) + (e instanceof HttpError ? '（HTTP ' + e.status + '）' : '')
    } finally {
      playback?.stop()
      if (activePlayback === playback) activePlayback = undefined
      if (token === generation) {
        busy.value = false
        props.onBusy?.(false)
      }
    }
  }
  onDispose(() => {
    stop()
    clearMedia()
  })
  const bindings = {
    referenceOnly,
    loaded,
    sourceName,
    busy,
    loading,
    readyToRun,
    error,
    models,
    seen,
    stopped,
    expanded,
    aspect,
    canvas,
    player,
    targetRegions,
    boxes,
    selectedRegion,
    matches,
    names,
    duration,
    position,
    records,
    interrupted,
    sampling,
    final,
  }
  return () => {
    const referenceOnly = bindings.referenceOnly.value
    const loaded = bindings.loaded.value
    const sourceName = bindings.sourceName.value
    const busy = bindings.busy.value
    const loading = bindings.loading.value

    const readyToRun = bindings.readyToRun.value
    const error = bindings.error.value

    const aspect = bindings.aspect.value

    const targetRegions = bindings.targetRegions.value
    const boxes = bindings.boxes.value
    const selectedRegion = bindings.selectedRegion.value
    const matches = bindings.matches.value
    const names = bindings.names.value
    const duration = bindings.duration.value
    const position = bindings.position.value
    const records = bindings.records.value

    const sampling = bindings.sampling.value
    const final = bindings.final.value

    const { device, camera, regions, definition } = props
    const response = final ?? records.at(-1)?.result
    return (
      <>
        <Flex vertical gap={12}>
          <Flex align="center" justify="space-between" wrap gap="small">
            <Flex align="center" gap={8} wrap>
              <Typography.Title level={4} style={{ margin: 0 }}>
                {definition.name}
              </Typography.Title>
              <Tag>{modes[definition.mode]}</Tag>
            </Flex>
            <Flex wrap gap="small" align="center">
              {duration && definition.mode === 'continuous' ? (
                <Flex component="label" align="center" gap={8} wrap>
                  {'采样'}
                  <InputNumber
                    aria-label="试运行采样帧率"
                    suffix="FPS"
                    size="small"
                    style={{ width: 96 }}
                    value={sampling}
                    onChange={(value) => {
                      if (value === null) return
                      bindings.sampling.value = Number(value)
                    }}

                    min={0.1}
                    max={30.0}
                    step={0.1}
                    disabled={busy || !!bindings.interrupted.value}
                  />
                </Flex>
              ) : null}
              {loaded ? (
                <Upload
                  aria-label="选择待检样本"
                  accept="image/*,video/*"
                  disabled={busy || loading}
                  showUploadList={false}
                  beforeUpload={(file) => {
                    void source(file, file.name)
                    return Upload.LIST_IGNORE
                  }}
                >
                  <ActionButton size="small" disabled={busy || loading}>
                    <FileImage size={14} />
                    {'更换样本'}
                  </ActionButton>
                </Upload>
              ) : null}
              {device ? (
                <ActionButton
                  size="small"
                  disabled={!device.online || !camera || busy || loading}
                  onClick={snapshot}
                >
                  <Camera size={14} />
                  {'取实拍图'}
                </ActionButton>
              ) : null}
              {!busy ? (
                <ActionButton type="primary" size="small" disabled={!readyToRun} onClick={run}>
                  <Play size={14} />
                  {bindings.interrupted.value ? '继续检测' : '运行检测'}
                </ActionButton>
              ) : (
                <ActionButton size="small" onClick={stop}>
                  <Square size={13} />
                  {'停止试运行'}
                </ActionButton>
              )}
            </Flex>
          </Flex>
          <div className="trial-layout">
            <Card
              size="small"
              title="检测画面"
              extra={
                loaded && (
                  <Typography.Text
                    type="secondary"
                    className="trial-source"
                    ellipsis
                    title={sourceName}
                  >
                    {sourceName}
                  </Typography.Text>
                )
              }
            >
              <Flex vertical gap={10}>
                {loaded ? (
                  <div className="trial-stage">
                    <div
                      style={{
                        position: 'relative',
                        width: '100%',
                        maxWidth: 'calc(58dvh * ' + aspect + ')',
                        aspectRatio: aspect,
                      }}
                    >
                      <canvas
                        style={{
                          width: '100%',
                          height: '100%',
                          display: duration ? 'none' : 'block',
                        }}
                        ref={bindings.canvas.bind}
                      />
                      {duration > 0 && (
                        <video
                          muted
                          playsInline
                          preload="auto"
                          src={url}
                          aria-label="试运行录像"
                          ref={bindings.player.bind}
                          style={{ width: '100%', height: '100%', display: 'block' }}
                        />
                      )}
                      <RegionOverlay
                        label="拖动画出检测区域"
                        regions={targetRegions}
                        boxes={boxes}
                        models={bindings.models.value}
                        drawable={!!selectedRegion && !busy}
                        matches={matches}
                        onDraw={setRegion}
                      />
                    </div>
                  </div>
                ) : (
                  <Upload.Dragger
                    className="trial-drop"
                    aria-label="选择待检样本"
                    accept="image/*,video/*"
                    disabled={busy || loading}
                    showUploadList={false}
                    beforeUpload={(file) => {
                      void source(file, file.name)
                      return Upload.LIST_IGNORE
                    }}
                  >
                    <Flex vertical align="center" gap="small">
                      <span>
                        <ImagePlus size={25} />
                      </span>
                      <strong>{loading ? '正在读取画面…' : '选择或拖入待检样本'}</strong>
                      <Typography.Text type="secondary">
                        {referenceOnly ? '使用同一机位的另一张图片验证贴标' : '支持图片和本地录像'}
                      </Typography.Text>
                    </Flex>
                  </Upload.Dragger>
                )}
                {loaded && referenceOnly ? (
                  <Typography.Text type="secondary">
                    {matches.length
                      ? '蓝色虚线为基准位置，实线为匹配位置。'
                      : '蓝色虚线为基准位置。'}
                  </Typography.Text>
                ) : null}
                {names.length ? (
                  <Flex component="label" align="center" gap={8} wrap>
                    <span>
                      <SquareDashed size={13} />
                      {' 在画面上拖动标定区域'}
                    </span>
                    <Select
                      style={{ minWidth: 140 }}
                      virtual={false}
                      value={selectedRegion}
                      onChange={(value: string) => {
                        bindings.selectedRegion.value = value
                      }}
                      disabled={busy}
                    >
                      {(names ?? []).map((n) => (
                        <Select.Option key={n} value={n}>
                          {n}
                          {' · '}
                          {regions[n] ? '已标定' : '待标定'}
                        </Select.Option>
                      ))}
                    </Select>
                  </Flex>
                ) : null}
                {duration ? (
                  <Flex className="trial-timeline" align="center" gap={12}>
                    <span>
                      {position.toFixed(2)}
                      {' 秒'}
                    </span>
                    <Slider
                      style={{ flex: 1, minWidth: 100 }}
                      ariaLabelForHandle={records.length ? '查看已检测帧' : '录像位置'}
                      min={0}
                      max={duration}
                      step={0.01}
                      value={position}
                      disabled={busy}
                      tooltip={{ formatter: (v) => v?.toFixed(2) + ' 秒' }}
                      onChange={(at) => {
                        if (records.length && definition.mode === 'continuous') {
                          void show(Math.min(records.length - 1, Math.round(at * sampling)))
                        } else if (bindings.player.value) {
                          bindings.player.value.currentTime = at
                          bindings.position.value = at
                        }
                      }}
                    />
                    <span>
                      {duration.toFixed(2)}
                      {' 秒'}
                    </span>
                  </Flex>
                ) : null}
              </Flex>
            </Card>
            <Flex vertical gap={12} className="trial-side">
              <TrialResults
                definition={definition}
                models={bindings.models.value}
                seen={bindings.seen.value}
                final={final}
                latest={records.at(-1)?.result}
                frames={records.length}
                busy={busy}
                stopped={bindings.stopped.value}
                error={error}
                show={show}
              />
              {response && (
                <Collapse
                  size="small"
                  activeKey={bindings.expanded.value ? ['response'] : []}
                  onChange={(keys) => {
                    bindings.expanded.value = keys.includes('response')
                  }}
                  items={[
                    {
                      key: 'response',
                      label: '返回结构',
                      extra: (
                        <Typography.Text type="secondary">
                          {final ? '最终结果' : '最新帧'}
                        </Typography.Text>
                      ),
                      children: bindings.expanded.value ? (
                        <pre className="trial-json">{JSON.stringify(response, null, 2)}</pre>
                      ) : null,
                    },
                  ]}
                />
              )}
            </Flex>
          </div>
        </Flex>
      </>
    )
  }
})
