import { Typography } from 'antd'
import type { CSSProperties } from 'react'

export function mediaGrid(minWidth: number): CSSProperties {
  return {
    display: 'grid',
    gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, ' + minWidth + 'px), 1fr))',
    gap: 16,
    alignItems: 'stretch',
  }
}
export function Thumbnail({ src, name }: { src: string; name: string }) {
  return (
    <img
      loading="lazy"
      src={src}
      alt={name}
      style={{
        display: 'block',
        width: '100%',
        aspectRatio: '16 / 9',
        objectFit: 'contain',
        background: 'var(--ant-color-fill-quaternary)',
      }}
    />
  )
}
export function MediaName({ name }: { name: string }) {
  const tail = name.length > 24 ? name.match(/\d+\.\d+s_\d+\.\w+$/)?.[0] || name.slice(-13) : ''
  return (
    <Typography.Text
      title={name}
      style={{ fontWeight: 600, width: '100%', display: 'flex', minWidth: 0, maxWidth: '100%' }}
    >
      <span
        style={{ minWidth: 0, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis' }}
      >
        {tail ? name.slice(0, -tail.length) : name}
      </span>
      {tail && (
        <span style={{ flexShrink: 0, maxWidth: '55%', overflow: 'hidden', whiteSpace: 'nowrap' }}>
          {tail}
        </span>
      )}
    </Typography.Text>
  )
}
