import { PaginationControls } from './PaginationControls'
interface Props {
  className?: string
  page: number
  pageSize: number
  total: number
  busy?: boolean
  maxPageSize?: number
  onChange?: (page: number) => void
  onSizeChange?: (size: number) => void
}
export default function PagePagination({
  page,
  pageSize,
  total,
  busy,
  className,
  maxPageSize = 100,
  onChange,
  onSizeChange,
}: Props) {
  return (
    <div aria-label="分页" className={className}>
      <PaginationControls
        key={[page, pageSize, total].join('-')}
        page={page}
        pageSize={pageSize}
        total={total}
        busy={busy}
        maxPageSize={maxPageSize}
        change={(v) => onChange?.(v)}
        resize={(v) => onSizeChange?.(v)}
      />
    </div>
  )
}
