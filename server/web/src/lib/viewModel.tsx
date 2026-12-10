import { computed, configure, observable, reaction, runInAction } from 'mobx'
import { observer } from 'mobx-react-lite'
import { Fragment, type ReactNode, createElement, useLayoutEffect, useRef, useState } from 'react'

configure({ enforceActions: 'never' })
export interface Cell<T> {
  value: T
}
class State<T> implements Cell<T> {
  private readonly box
  constructor(initial: T, deep: boolean) {
    this.box = observable.box(initial, { deep })
  }
  get value() {
    return this.box.get()
  }
  set value(v: T) {
    this.box.set(v)
  }
  bind = (element: T | null) => {
    this.box.set(element ?? (undefined as T))
  }
}
export function state<T>(): State<T | undefined>
export function state<T>(v: T): State<T>
export function state<T>(v?: T) {
  return new State(v, true)
}
export function shallowState<T>(v: T) {
  return new State(v, false)
}
export function derive<T>(source: (() => T) | { get: () => T; set: (v: T) => void }): Cell<T> {
  const value = computed(typeof source === 'function' ? source : source.get)
  return {
    get value() {
      return value.get()
    },
    set value(v: T) {
      if (typeof source !== 'function') source.set(v)
    },
  }
}
export const mutable = observable.object
type Source<T> = Cell<T> | (() => T)
type Sources<T extends readonly unknown[]> = { [K in keyof T]: Source<T[K]> }
type Options = { immediate?: boolean; deep?: boolean; flush?: string }
interface Lifetime {
  mounted: (() => void)[]
  cleanup: (() => void)[]
}
let initializing: Lifetime | undefined
export function afterMount(fn: () => void) {
  if (!initializing) throw Error('Missing component lifetime')
  initializing.mounted.push(fn)
}
export function onDispose(fn: () => void) {
  if (!initializing) throw Error('Missing component lifetime')
  initializing.cleanup.push(fn)
}
function structuredSnapshot(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(structuredSnapshot)
  if (value && typeof value === 'object')
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, structuredSnapshot(v)]))
  return value
}
export function observe<T extends readonly unknown[]>(
  sources: readonly [...Sources<T>],
  fn: (next: T, prev: T, cleanup: (fn: () => void) => void) => void,
  options?: Options,
): void
export function observe<T>(
  source: Source<T>,
  fn: (next: T, prev: T, cleanup: (fn: () => void) => void) => void,
  options?: Options,
): void
export function observe(
  source: unknown,
  fn: (next: never, prev: never, cleanup: (fn: () => void) => void) => void,
  options: Options = {},
) {
  const get = (s: unknown): unknown => (typeof s === 'function' ? s() : (s as Cell<unknown>).value)
  const array = Array.isArray(source)
  const read = () => {
    const current = array ? source.map(get) : get(source)
    if (options.deep) return structuredSnapshot(current)
    return current
  }
  let cleanup: (() => void) | undefined
  const stop = reaction(
    read,
    (v, p) => {
      cleanup?.()
      cleanup = undefined
      fn(v as never, p as never, (cb) => {
        cleanup = cb
      })
    },
    {
      fireImmediately: options.immediate,
      scheduler: options.flush === 'sync' ? undefined : queueMicrotask,
      equals: array
        ? (a, b) =>
            Array.isArray(a) &&
            Array.isArray(b) &&
            a.length === b.length &&
            a.every((v, i) => Object.is(v, b[i]))
        : Object.is,
    },
  )
  onDispose(() => {
    stop()
    cleanup?.()
  })
}
export const afterPaint = <T,>(fn?: () => T) =>
  new Promise<T | void>((resolve) => requestAnimationFrame(() => resolve(fn?.())))
export type ViewProps = {
  children?: ReactNode
  className?: string
  style?: React.CSSProperties
  onKeyDown?: React.KeyboardEventHandler
  windowControls?: ReactNode
  tabIndex?: number
}
export function view<P extends object>(setup: (props: P & ViewProps) => () => ReactNode) {
  const Body = observer(({ draw }: { draw: () => ReactNode }) =>
    createElement(Fragment, null, draw()),
  )
  return function ModelView(props: P & ViewProps) {
    const latest = useRef(props)
    latest.current = props
    const [model, setModel] = useState<{
      draw: () => ReactNode
      props: P & ViewProps
      scope: Lifetime
    }>()
    useLayoutEffect(() => {
      const scope: Lifetime = { mounted: [], cleanup: [] }
      const data = observable.object({ ...latest.current }, {}, { deep: false })
      const previous = initializing
      initializing = scope
      try {
        setModel({ draw: setup(data), props: data, scope })
      } finally {
        initializing = previous
      }
      return () => {
        for (const dispose of scope.cleanup.reverse()) dispose()
      }
    }, [])
    useLayoutEffect(() => {
      if (model)
        runInAction(() => {
          for (const k of Object.keys(model.props) as (keyof typeof props)[])
            if (!(k in props)) delete model.props[k]
          Object.assign(model.props, props)
        })
    }, [model, props])
    useLayoutEffect(() => {
      if (model) for (const fn of model.scope.mounted) fn()
    }, [model])
    return model ? <Body draw={model.draw} /> : null
  }
}
export function classes(...items: unknown[]): string {
  return items
    .flatMap((i) =>
      !i
        ? []
        : typeof i === 'string'
          ? [i]
          : Array.isArray(i)
            ? [classes(...i)]
            : Object.entries(i)
                .filter(([, v]) => v)
                .map(([k]) => k),
    )
    .join(' ')
}

export const identity = <T,>(value: T) => value
export function touch<T>(cell: Cell<T>) {
  cell.value = Array.isArray(cell.value) ? ([...cell.value] as T) : cell.value
}

export function entries<K extends string, V>(obj: Record<K, V>) {
  return Object.entries(obj) as [K, V][]
}
