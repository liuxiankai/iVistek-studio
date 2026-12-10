import { Disclosure } from '../../components/Disclosure'
import { Descriptions, Typography } from 'antd'
import { entries, view } from '../../lib/viewModel'
import type { ValidationRun } from './api'
type Props = { run: ValidationRun } & {}
export default view<Props>((props) => {
  const labels: Record<string, string> = {
    ultralytics: 'Ultralytics',
    torch: 'PyTorch',
    cuda: 'CUDA 构建',
    device: '实际设备',
    device_name: '设备名称',
    precision: '计算精度',
    preprocessing: '图像预处理',
    postprocessing: '预测后处理',
  }

  return () => {
    const { run } = props
    return (
      <>
        <Disclosure
          label={
            <>
              {' 验证口径与实际运行环境 · '}
              {Object.keys(run.context.runtime ?? {}).length ? '已记录' : '未记录'}
            </>
          }
        >
          {!Object.keys(run.context.runtime ?? {}).length ? (
            <p>
              {run.completed
                ? '此报告缺少实际推理环境。重新验证可记录当前口径，旧结果保持不变。'
                : '第一张图片完成后记录实际推理环境。'}
            </p>
          ) : null}
          <Descriptions
            size="small"
            bordered
            column={{ xs: 1, lg: 2 }}
            styles={{ content: { overflowWrap: 'anywhere' } }}
            items={[
              { key: 'confidence', label: '置信度阈值', children: run.options.confidence },
              { key: 'iou', label: '匹配 IoU', children: run.options.match_iou },
              { key: 'size', label: '输入尺寸', children: `${run.options.image_size} 像素` },
              { key: 'evaluator', label: '评估算法', children: run.context.evaluator ?? '未记录' },
              {
                key: 'dataset',
                label: '数据指纹',
                children: run.context.dataset_fingerprint ?? '未记录',
              },
              { key: 'model', label: '模型指纹', children: run.context.model_sha256 ?? '未记录' },
              ...entries(run.context.runtime ?? {}).map(([key, value]) => ({
                key: 'runtime-' + key,
                label: labels[key] ?? key,
                children: value,
              })),
            ]}
          />
          <Typography.Paragraph type="secondary" style={{ marginBlock: '12px 0' }}>
            {
              '指标按本次阈值计算。预测未匹配标注计为误检，标注未匹配预测计为漏检。错类目标会同时计入两项，缺少可计算的样本时显示「—」。'
            }
          </Typography.Paragraph>
        </Disclosure>
      </>
    )
  }
})
