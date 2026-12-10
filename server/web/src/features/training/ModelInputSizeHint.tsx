import { ActionButton } from '../../components/controls'
import { derive, view } from '../../lib/viewModel'
import { validInputSize } from './modelInputSize'
type Props = {
  trainingSize?: number
  currentSize: number | null
  disabled?: boolean
  locked?: boolean
} & { onApply?: (...args: [size: number]) => void }
export default view<Props>((props) => {
  const size = derive(() => validInputSize(props.trainingSize))
  function apply() {
    if (size.value && !props.disabled && !props.locked) props.onApply?.(size.value)
  }
  const bindings = { size }
  return () => {
    const size = bindings.size.value
    const { currentSize, locked, disabled } = props
    return (
      <>
        {size ? (
          <div>
            <span>
              {'该模型的训练输入尺寸为 '}
              {size}
              {'。'}
            </span>
            {size !== currentSize ? (
              <>
                {locked ? (
                  <span>{'本次对比保持原验证尺寸，确保比较条件一致。'}</span>
                ) : (
                  <>
                    <span>{'当前尺寸不同，可能影响小目标识别；建议先按训练尺寸验证。'}</span>
                    <ActionButton size="tiny" disabled={disabled} onClick={apply}>
                      {'使用训练尺寸'}
                    </ActionButton>
                  </>
                )}
              </>
            ) : null}
          </div>
        ) : null}
      </>
    )
  }
})
