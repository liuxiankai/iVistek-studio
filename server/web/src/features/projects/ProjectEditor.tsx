import { Flex, Typography } from 'antd'
import { Button, Input } from 'antd'
import type { InputRef } from 'antd'

import AppDialog from '../../components/AppDialog'
import { type FormEvent, useEffect, useRef, useState } from 'react'
import { message, request } from '../../lib/http'
import { type Project, projectPath } from './api'

interface Props {
  project?: Project
  onClose: () => void
  onSaved: (project: Project) => void
}

export function ProjectEditor({ project, onClose, onSaved }: Props) {
  const [name, setName] = useState(project?.name ?? '')
  const [description, setDescription] = useState(project?.description ?? '')
  const [invalid, setInvalid] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const input = useRef<InputRef>(null)
  useEffect(() => () => pending.current?.abort(), [])
  useEffect(() => {
    if (error && !busy) input.current?.focus()
  }, [busy, error])

  async function save(event: FormEvent) {
    event.preventDefault()
    if (pending.current) return
    if (!name.trim()) {
      setInvalid(true)
      input.current?.focus()
      return
    }
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError('')
    try {
      const result = await request<Project>(project ? projectPath(project.id) : '/projects', {
        method: project ? 'PUT' : 'POST',
        body: JSON.stringify({ name: name.trim(), description, task: 'detect' }),
        signal: controller.signal,
      })
      if (!controller.signal.aborted) onSaved(result)
    } catch (cause) {
      if (!controller.signal.aborted) setError(message(cause))
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }
  return (
    <AppDialog
      title={project ? '编辑项目' : '创建项目'}
      busy={busy}
      dismissOnBackdrop
      onClose={() => {
        if (!pending.current) onClose()
      }}
    >
      <form onSubmit={save} noValidate>
        <Flex vertical gap="middle">
          <Flex component="label" vertical gap={4}>
            <span>项目名称</span>
            <Input
              required
              autoFocus
              ref={input}
              disabled={busy}
              status={invalid ? 'error' : undefined}

              value={name}
              onChange={(e) => {
                setName(e.target.value)
                setInvalid(!e.target.value.trim())
              }}
              placeholder="输入项目名称"
              maxLength={80}
              aria-invalid={invalid}
              aria-describedby={invalid ? 'project-name-error' : undefined}
            />
            {invalid && (
              <Typography.Text id="project-name-error" type="danger" role="alert">
                请输入项目名称
              </Typography.Text>
            )}
          </Flex>
          <Flex component="label" vertical gap={4}>
            <span>任务类型</span>
            <Input value="目标检测" readOnly />
          </Flex>
          <Flex component="label" vertical gap={4}>
            <span>项目说明</span>
            <Input.TextArea
              value={description}
              disabled={busy}

              rows={3}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="描述数据来源或检测目标（选填）"
              maxLength={1000}
            />
          </Flex>
          {error && <p role="alert">{error}</p>}
        </Flex>
        <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
          <Button disabled={busy} onClick={onClose}>
            取消
          </Button>
          <Button htmlType="submit" type="primary" disabled={busy}>
            {busy ? '正在保存…' : project ? '保存修改' : '创建项目'}
          </Button>
        </Flex>
      </form>
    </AppDialog>
  )
}
