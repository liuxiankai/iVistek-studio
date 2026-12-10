import { Button, Dropdown } from 'antd'
import { Ellipsis } from 'lucide-react'
import { useState } from 'react'

interface Item {
  label: string
  disabled?: boolean
  select: () => void
}
export default function RecordMenu({
  label,
  disabled,
  items,
}: {
  label: string
  disabled?: boolean
  items: Item[]
}) {
  const [open, setOpen] = useState(false)
  return (
    <Dropdown
      trigger={['click']}
      open={open}
      onOpenChange={setOpen}
      disabled={disabled}
      menu={{
        items: items.map(({ label, disabled }) => ({ key: label, label, disabled })),
        onClick: ({ key }) => {
          setOpen(false)
          items.find((i) => i.label === key)?.select()
        },
      }}
    >
      <Button
        type="text"
        shape="circle"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        icon={<Ellipsis size={18} />}
      />
    </Dropdown>
  )
}
