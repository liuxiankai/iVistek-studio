import { Flex } from 'antd'
import {
  Table,
  ColorPicker as AntColorPicker,
  Upload,
  Alert,
  Button,
  Checkbox,
  Dropdown as AntDropdown,
  Input,
  InputNumber,
  Popover as AntPopover,
  Select,
  Switch,
  Tag,
} from 'antd'
import { ProgressTrack } from './ProgressTrack'
import { type LucideIcon } from 'lucide-react'
import {
  Children,
  isValidElement,
  type ReactElement,
  type AriaAttributes,
  type CSSProperties,
  type InputHTMLAttributes,
  type KeyboardEventHandler,
  type MouseEvent,
  type ReactNode,
  type Ref,
  useEffect,
  useState,
} from 'react'
type Base = AriaAttributes & {
  children?: ReactNode
  className?: string
  style?: CSSProperties
  disabled?: boolean
  size?: string
}
type Action = Base & {
  type?: string
  text?: boolean
  quaternary?: boolean
  secondary?: boolean
  loading?: boolean
  title?: string
  block?: boolean
  round?: boolean
  circle?: boolean
  tag?: string
  href?: string
  attrType?: 'button' | 'submit' | 'reset'
  ref?: Ref<HTMLButtonElement>
  onClick?: (e: MouseEvent) => void
  onKeyDown?: KeyboardEventHandler<HTMLButtonElement>
}
export function ActionButton({
  tag,
  href,
  attrType,
  type,
  text,
  quaternary,
  secondary,
  loading,
  block,
  round,
  circle,
  size,
  disabled,
  onClick,
  children,
  className,
  ...rest
}: Action) {
  return (
    <Button
      {...rest}
      href={tag === 'a' ? href : undefined}
      htmlType={attrType}
      type={
        text || quaternary || circle
          ? 'text'
          : type === 'primary' || (type === 'error' && !secondary)
            ? 'primary'
            : 'default'
      }
      danger={type === 'error'}
      loading={loading}
      disabled={disabled || loading}
      block={block}
      shape={circle ? 'circle' : round ? 'round' : 'default'}
      size={size === 'large' ? 'large' : size === 'small' ? 'small' : 'middle'}
      className={className}
      onClick={onClick}
    >
      {children}
    </Button>
  )
}
type TextProps = Base & {
  value?: string
  onUpdateValue?: (v: string) => void
  onClear?: () => void
  multiline?: boolean
  clearable?: boolean
  autosize?: unknown
  maxLength?: number
  inputProps?: Omit<InputHTMLAttributes<HTMLInputElement>, 'size' | 'prefix'>
  placeholder?: string
  autoComplete?: string
  readOnly?: boolean
  type?: string
  prefix?: ReactNode
  onKeyDown?: KeyboardEventHandler
}
export function TextInput({
  value,
  onUpdateValue,
  onClear,
  multiline,
  clearable,
  autosize,
  maxLength,
  inputProps,
  placeholder,
  autoComplete,
  readOnly,
  type,
  prefix,
  onKeyDown,
  disabled,
  ...rest
}: TextProps) {
  const common = {
    value: value ?? '',
    disabled,
    placeholder,
    readOnly,
    className: rest.className,
    maxLength: maxLength ?? inputProps?.maxLength,
    autoComplete: autoComplete ?? inputProps?.autoComplete,
    'aria-label': rest['aria-label'] ?? inputProps?.['aria-label'],
    id: inputProps?.id,
    onKeyDown,
    allowClear: clearable,
    onClear,
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      onUpdateValue?.(e.target.value),
  }
  if (multiline)
    return (
      <Input.TextArea
        {...common}
        autoSize={typeof autosize === 'object' && autosize ? autosize : { minRows: 3 }}
      />
    )
  return <Input {...inputProps} {...common} type={type ?? inputProps?.type} prefix={prefix} />
}
type Numeric = Base & {
  value: number | null | undefined
  onUpdateValue?: (v: number) => void
  min?: number
  max?: number
  step?: number
  precision?: number
  inputProps?: Omit<InputHTMLAttributes<HTMLInputElement>, 'size' | 'prefix'>
  placeholder?: string
  clearable?: boolean
  updateValueOnInput?: boolean
}
export function NumberInput({
  value,
  onUpdateValue,
  min,
  max,
  step,
  precision,
  inputProps,
  placeholder,
  disabled,
  updateValueOnInput = true,
  ...rest
}: Numeric) {
  const [draft, setDraft] = useState<number | null>(value ?? null)
  useEffect(() => setDraft(value ?? null), [value])
  return (
    <InputNumber<number>
      style={{ width: '100%' }}
      id={inputProps?.id}
      aria-label={rest['aria-label'] ?? inputProps?.['aria-label']}
      value={draft}
      disabled={disabled}
      placeholder={placeholder}
      min={min}
      max={max}
      step={step}
      precision={precision}
      onChange={(next) => {
        setDraft(next)
        if (next !== null && updateValueOnInput) onUpdateValue?.(next)
      }}
      onBlur={() => {
        if (draft === null) setDraft(value ?? null)
        else if (!updateValueOnInput) onUpdateValue?.(draft)
      }}
    />
  )
}
type Option = { label: string; value: string | number; disabled?: boolean }
type SelectProps<T> = Base & {
  value: T
  options: readonly Option[]
  onUpdateValue?: (v: NoInfer<T>) => void
  multiple?: boolean
  clearable?: boolean
  loading?: boolean
  filterable?: boolean
  placeholder?: string
}
export function SelectInput<T extends string | number | null | string[] | undefined>({
  value,
  options,
  onUpdateValue,
  multiple,
  clearable,
  filterable,
  disabled,
  loading,
  placeholder,
  className,
  style,
  ...rest
}: SelectProps<T>) {
  const label = rest['aria-label'] ?? placeholder ?? '选择选项'
  return (
    <Select<T>
      aria-label={label}
      className={className}
      style={{ width: '100%', ...style }}
      value={value}
      options={[...options]}
      mode={multiple ? 'multiple' : undefined}
      allowClear={clearable}
      showSearch={filterable ? { optionFilterProp: 'label' } : false}
      disabled={disabled || loading}
      loading={loading}
      virtual={false}
      placeholder={placeholder ?? '请选择'}
      onChange={(next) => onUpdateValue?.((next ?? (multiple ? [] : null)) as T)}
    />
  )
}
export function CheckInput({
  checked,
  indeterminate,
  disabled,
  onUpdateChecked,
  children,
  ...rest
}: Base & { checked: boolean; indeterminate?: boolean; onUpdateChecked?: (v: boolean) => void }) {
  return (
    <Checkbox
      aria-label={rest['aria-label']}
      disabled={disabled}
      checked={checked}
      indeterminate={indeterminate}
      onChange={(e) => onUpdateChecked?.(e.target.checked)}
    >
      {children}
    </Checkbox>
  )
}
export function SwitchInput({
  value,
  disabled,
  onUpdateValue,
  ...rest
}: Base & { value?: boolean; onUpdateValue?: (v: boolean) => void }) {
  return (
    <label>
      <Switch
        size="small"
        checked={!!value}
        disabled={disabled}
        aria-label={rest['aria-label']}
        onChange={onUpdateValue}
      />
    </label>
  )
}
export function Form({
  children,
  onSubmit,
  disabled,
}: Base & { labelPlacement?: string; onSubmit?: React.FormEventHandler<HTMLFormElement> }) {
  return (
    <form onSubmit={onSubmit}>
      <fieldset disabled={disabled}>{children}</fieldset>
    </form>
  )
}
export function FormField({
  children,
  label,
  required,
}: Base & { label: string; required?: boolean; showFeedback?: boolean }) {
  return (
    <Flex component="label" vertical gap={4}>
      <span>
        {label}
        {required ? ' *' : ''}
      </span>
      {children}
    </Flex>
  )
}
// Existing feature tables provide semantic thead/tbody rows; Ant handles sizing, overflow and cell rendering.
type TableElement = ReactElement<React.TdHTMLAttributes<HTMLTableCellElement>>
function tableElements(children: ReactNode): TableElement[] {
  return Children.toArray(children).filter((child): child is TableElement => isValidElement(child))
}
export function DataTable({
  children,
  bordered,
  className,
}: Base & { bordered?: boolean; singleLine?: boolean }) {
  const sections = tableElements(children)
  const header = tableElements(sections.find((s) => s.type === 'thead')?.props.children)[0]
  const headers = tableElements(header?.props.children)
  const rows = tableElements(sections.find((s) => s.type === 'tbody')?.props.children).map(
    (row, i) => ({
      key: row.key ?? i,
      props: row.props,
      cells: tableElements(row.props.children),
    }),
  )
  const columns = headers.map((th, i) => ({
    key: String(i),
    title: th.props.children ?? th.props['aria-label'],
    onHeaderCell: () => ({ className: th.props.className }),
    render: (_: unknown, row: (typeof rows)[number]) => row.cells[i]?.props.children,
    onCell: (row: (typeof rows)[number]) => {
      const { children, ...props } = row.cells[i]?.props ?? {}
      void children
      return props
    },
  }))
  return (
    <Table
      className={className}
      size="small"
      bordered={bordered}
      pagination={false}
      columns={columns}
      dataSource={rows}
      onRow={(row) => {
        const { children, ...attrs } = row.props
        void children
        return attrs as React.HTMLAttributes<HTMLElement>
      }}
      scroll={{ x: 'max-content' }}
    />
  )
}
export function StatusTag({ type, children }: Base & { bordered?: boolean; type?: string }) {
  return <Tag color={type === 'primary' || type === 'info' ? 'processing' : type}>{children}</Tag>
}
export function AlertBox({
  children,
  title,
  type,
  showIcon = true,
  className,
  role,
}: Base & { type?: string; title?: string; showIcon?: boolean; role?: string }) {
  return (
    <Alert
      className={className}
      type={type === 'error' || type === 'warning' || type === 'success' ? type : 'info'}
      role={role ?? 'status'}
      showIcon={showIcon}
      title={title ?? children}
      description={title ? children : undefined}
    />
  )
}
export function ProgressBar({
  percentage,
  ...p
}: Base & {
  percentage: number
  status?: string
  type?: string
  showIndicator?: boolean
  height?: number
  processing?: boolean
}) {
  return (
    <ProgressTrack
      aria-label={p['aria-label'] ?? '进度'}
      variant={p.processing && !percentage ? 'indeterminate' : 'determinate'}
      value={percentage}
      color={p.status === 'error' ? 'error' : p.status === 'success' ? 'success' : 'primary'}
    />
  )
}
type Floating = Base & {
  trigger?: ReactNode
  placement?: string
  showArrow?: boolean
  show?: boolean
  onUpdateShow?: (v: boolean) => void
}
export function Popover({ trigger, children, show, onUpdateShow, style }: Floating) {
  return (
    <AntPopover
      trigger="click"
      placement="bottomRight"
      content={children}
      open={show}
      onOpenChange={onUpdateShow}
      styles={{ container: style }}
    >
      <span>{trigger}</span>
    </AntPopover>
  )
}
export function Dropdown({
  options,
  onSelect,
  children,
}: Base & {
  trigger?: string
  options: { key: string; label: string }[]
  onSelect?: (v: string) => void
}) {
  return (
    <AntDropdown
      trigger={['click']}
      menu={{ items: options, onClick: ({ key }) => onSelect?.(key) }}
    >
      <span>{children}</span>
    </AntDropdown>
  )
}
export function ColorPicker({
  value,
  onUpdateValue,
  disabled,
  swatches,
  ...p
}: Base & {
  value: string
  onUpdateValue?: (v: string) => void
  swatches: string[]
  modes?: string[]
  actions?: string[]
  to?: boolean
  showAlpha?: boolean
}) {
  const [open, setOpen] = useState(false),
    [color, setColor] = useState(value)
  return (
    <AntColorPicker
      value={open ? color : value}
      format="hex"
      disabledAlpha
      disabled={disabled}
      open={open}
      onOpenChange={(next) => {
        setColor(value)
        setOpen(next)
      }}
      onChange={(next) => setColor(next.toHexString())}
      presets={[{ label: '可用颜色', colors: swatches }]}
      panelRender={(panel) => (
        <Flex vertical gap="small" role="group" aria-label="类别颜色选项">
          {panel}
          <Button
            type="primary"
            onClick={() => {
              onUpdateValue?.(color)
              setOpen(false)
            }}
          >
            确认
          </Button>
        </Flex>
      )}
    >
      <Button
        aria-label={p['aria-label']}
        disabled={disabled}
        icon={
          <span
            style={{ display: 'block', width: 18, height: 18, background: value, borderRadius: 4 }}
          />
        }
      />
    </AntColorPicker>
  )
}
export interface UploadItem {
  file: File
  id: string
  name: string
}
export function FileUpload({
  children,
  fileList,
  onUpdateFileList,
  multiple,
  accept,
  disabled,
  inputProps,
}: Base & {
  fileList: UploadItem[]
  defaultUpload?: boolean
  showFileList?: boolean
  multiple?: boolean
  accept?: string
  inputProps?: InputHTMLAttributes<HTMLInputElement>
  onUpdateFileList: (v: UploadItem[]) => void
}) {
  return (
    <Upload.Dragger
      aria-label={inputProps?.['aria-label']}
      multiple={multiple}
      accept={accept}
      disabled={disabled}
      showUploadList={false}
      fileList={[]}
      beforeUpload={(file, batch) => {
        if (file === batch[0]) {
          const items = batch.map((f) => ({ file: f, id: f.uid, name: f.name }))
          onUpdateFileList(multiple ? [...fileList, ...items] : items.slice(0, 1))
        }
        return Upload.LIST_IGNORE
      }}
    >
      {children}
    </Upload.Dragger>
  )
}
export function DynamicIcon({
  icon: Icon,
  ...p
}: {
  icon: LucideIcon
  size?: number
  strokeWidth?: number
  className?: string
}) {
  return <Icon {...p} />
}
export { useNotices } from './Notices'
