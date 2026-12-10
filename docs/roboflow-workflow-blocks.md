# Roboflow Workflows 节点与作用

核对日期为 2026 年 12 月 7 日。官方 Blocks 目录有 191 个详情页。两页 PTZ Tracking 指向同一类型 `roboflow_core/onvif_sink@v1`，表中合并展示，并保留两个来源。其余按文档列出的节点名称与版本分别展示，包括弃用版本。目录得到 189 项产品节点和 1 个 Salesforce 自定义示例，另附企业集成页列出的 6 项，共 196 行。每行可打开原文查看配置字段、输入输出及部署限制。[官方文档索引](https://docs.roboflow.com/llms.txt) · [官方企业集成](https://docs.roboflow.com/workflows/deploy/enterprise-integrations)

编辑器中的 Inputs 声明图像与其他参数，Outputs 选择返回哪些上游结果。相机、视频文件、批处理和 API 调用负责给图提供输入。以连续检测为例，Object Detection Model 为每帧提供检测框，ByteTrack Tracker 给同一目标分配跨帧 ID，Line Counter 或 Time in Zone 再按轨迹计数或计时。

公开目录之外，团队可以通过 Custom Python 编写自己的节点。私有节点取决于工作空间，企业节点依赖套餐，部分模型需要相应运行环境或提供方凭据。本表按公开文档核对，未逐项实机运行。[自定义节点](https://docs.roboflow.com/workflows/blocks/blocks/custom-blocks)

| 官方分类 | 清单项数 |
| --- | ---: |
| 运行模型 | 58 |
| 传统计算机视觉 | 20 |
| 变换与裁剪 | 12 |
| 视频与跨帧处理 | 22 |
| 逻辑与分支 | 10 |
| 高级数据处理 | 26 |
| 预测可视化 | 28 |
| 数据存储与外发 | 9 |
| 通知 | 4 |
| 自定义节点示例 | 1 |
| 企业集成 | 6 |

## 运行模型（58 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Anomaly Detection Model | 对照正常样本模型计算异常分数，并定位图像中的异常区域。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/anomaly-detection-model) |
| Anthropic Claude | 通过 Anthropic Claude API 对输入图像执行提示词任务。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/anthropic-claude) |
| Barcode Detection | 定位并解码图像中的条形码。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/barcode-detection) |
| Clip Comparison | 比较 CLIP 的图像和文本向量，输出相似程度。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/clip-comparison) |
| CLIP Embedding Model | 为图像或文本生成 CLIP 特征向量。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/clip-embedding-model) |
| CogVLM | **已弃用。** 运行自托管的 CogVLM，对图像作提示词问答。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/cog-vlm) |
| Cosmos 3 | 用 NVIDIA Cosmos 3 对物理场景进行视觉推理。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/cosmos3) |
| Depth Estimation | 从单张图像估计场景的相对深度。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/depth-estimation) |
| EasyOCR | 使用 EasyOCR 识别图片中的文字。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/easy-ocr) |
| Embedding Model | 用分类模型的特征表示生成图像向量。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/embedding-model) |
| Florence-2 Model | 用 Florence-2 根据任务提示执行图像理解。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/florence2-model) |
| Gaze Detection | **已弃用。** 检测人脸并估计视线方向。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/gaze-detection) |
| GLM-OCR | 使用 GLM-OCR 识别图中文字。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/glmocr) |
| Google Gemini | 使用 Google Gemini 对输入图像执行视觉语言任务。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/google-gemini) |
| Google Gemma API | **已弃用。** 通过 OpenRouter 调用 Gemma 的旧 API 节点。官方替代项为 Google Gemma v2。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/google-gemma-api) |
| Google Gemma | 通过 OpenRouter 调用支持视觉输入的 Google Gemma 模型。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/google-gemma) |
| Google Vision OCR | 调用 Google Vision API 识别图中文字。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/google-vision-ocr) |
| Instance Segmentation Model | 预测每个独立目标的位置、类别及像素掩膜。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/instance-segmentation-model) |
| Keypoint Detection Model | 预测各对象的关键点位置，可表示姿态或骨架。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/keypoint-detection-model) |
| Llama 3.2 Vision | **已弃用。** 旧版通过 OpenRouter 调用 Llama 3.2 Vision。官方替代项为 Meta。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/llama3-2-vision) |
| LMM For Classification | **已弃用。** 以多模态大模型和候选类别对图片分类。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/lmm-for-classification) |
| LMM | **已弃用。** 将图像和提示词提交给旧版通用多模态模型接口。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/lmm) |
| Meta | 通过 OpenRouter 调用 Meta Muse 视觉模型。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/meta) |
| Mistral AI | 通过 OpenRouter 调用 Mistral 视觉模型。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/mistral-ai) |
| Moondream2 | 在图片上运行 Moondream2 视觉语言模型。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/moondream2) |
| MoonshotAI Kimi | 通过 OpenRouter 调用 Moonshot AI 的 Kimi 视觉语言模型。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/moonshot-ai-kimi) |
| Multi-Label Classification Model | 为同一张图片输出多个可能同时成立的类别。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/multi-label-classification-model) |
| Object Detection Model | 运行目标检测模型，输出各目标的框、类别和置信度。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/object-detection-model) |
| OCR Model | 使用 DocTR 定位并识别文字。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/ocr-model) |
| OpenAI-Compatible LLM | 向兼容 OpenAI 接口的服务发送提示词。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/open-ai-compatible-llm) |
| OpenAI Decisions | 对图片提出判断、选择或分级问题，取得带概率的结构化答案。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/open-ai-decisions) |
| OpenAI | 使用 OpenAI 的视觉模型处理图像及提示词。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/open-ai) |
| OpenRouter | 按模型标识调用 OpenRouter 中选择的模型。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/open-router) |
| Perception Encoder Embedding Model | 用 Perception Encoder 将图像或文本编码为特征向量。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/perception-encoder-embedding-model) |
| PP-OCR | 使用 PaddleOCR 的 PP-OCR 提取图中文字。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/ppocr) |
| QR Code Detection | 定位并解码图像中的二维码。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qr-code-detection) |
| Qwen-VL | 按配置运行 Qwen 视觉模型，支持原生或 OpenRouter 路径。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qwen-vl) |
| Qwen | Qwen 系列的另一版本入口，可按配置选择原生模型或 OpenRouter。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qwen) |
| Qwen2.5-VL | **已弃用。** 对图像运行 Qwen2.5-VL。官方替代项为统一的 Qwen-VL。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qwen2-5-vl) |
| Qwen 3.5 API | **已弃用。** 通过 OpenRouter 调用 Qwen 3.5。官方替代项为统一的 Qwen-VL。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qwen3-5-api) |
| Qwen3.5-VL | **已弃用。** 运行 Qwen3.5-VL 的旧版视觉节点。官方替代项为统一的 Qwen-VL。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qwen3-5-vl) |
| Qwen3.5 | 对图像和可选提示词运行 Qwen3.5，输出文本回答。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qwen3-5) |
| Qwen 3.6 API | **已弃用。** 通过 OpenRouter 调用 Qwen 3.6。官方替代项为统一的 Qwen-VL。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qwen3-6-api) |
| Qwen3-VL | **已弃用。** 运行 Qwen3-VL 的旧版视觉节点。官方替代项为统一的 Qwen-VL。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/qwen3-vl) |
| Roboflow Visual Search Classifier | 检索最相似的已标注图片，据其标签对当前图片分类。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/roboflow-visual-search-classifier) |
| SAM 3 Interactive | 用点或框提示 SAM 3，对指定对象进行交互式分割。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/sam3-interactive) |
| SAM 3 | 用文本提示 SAM 3，对指定概念做零样本分割。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/sam3) |
| Seg Preview | 按类别名称和阈值预测实例框与掩膜，依赖 Roboflow 托管运行环境。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/seg-preview) |
| Segment Anything 2 Model | 用 SAM 2 从框提示或整图生成分割掩膜。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/segment-anything2-model) |
| Semantic Segmentation Model | 为每一个像素分配语义类别。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/semantic-segmentation-model) |
| Single-Label Classification Model | 为整张图片预测一个主类别。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/single-label-classification-model) |
| SmolVLM2 | 对图像运行 SmolVLM2 视觉语言模型。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/smol-vlm2) |
| SpaceXAI | 调用 xAI Grok 的视觉能力分析图像。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/spacexai) |
| Stability AI Image Generation | 根据文本生成图像，或根据输入图像生成变体。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/stability-ai-image-generation) |
| Stability AI Inpainting | 使用分割掩膜指定重绘区域并生成替换内容。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/stability-ai-inpainting) |
| Stability AI Outpainting | 根据检测框裁剪并向指定方向扩展生成图像。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/stability-ai-outpainting) |
| YOLO-World Model | 按文本类别提示运行 YOLO-World，进行零样本目标检测。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/yolo-world-model) |
| Z.ai | 通过 OpenRouter 调用 Z.ai 的 GLM 视觉模型。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/run-a-model/z-ai) |

## 传统计算机视觉（20 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Auto Rotate on Edges | 检测主要直边并旋转图像，使边缘接近水平或垂直。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/auto-rotateon-edges) |
| Camera Focus | 计算清晰度分数，用于检查相机对焦。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/camera-focus) |
| Contrast Enhancement | 将像素强度分布拉伸至可用动态范围，增强对比度。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/contrast-enhancement) |
| Contrast Equalization | 通过直方图均衡提升对比度。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/contrast-equalization) |
| Distance Measurement | 测量二维平面上两个检测框之间的距离。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/distance-measurement) |
| Dominant Color | 提取图像的主要颜色，输出 RGB 值。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/dominant-color) |
| Image Blur | 对输入图像施加模糊处理。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/image-blur) |
| Image Contours | 提取并统计图像轮廓。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/image-contours) |
| Image Convert Grayscale | 将 RGB 图像转换为灰度图。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/image-convert-grayscale) |
| Image Preprocessing | 缩放、翻转或旋转图像。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/image-preprocessing) |
| Image Threshold | 按阈值区分图像区域，生成二值等阈值处理结果。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/image-threshold) |
| Mask Area Measurement | 计算分割掩膜面积，提供标定比例时可换算为实际面积。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/mask-area-measurement) |
| Mask Edge Snap | 用图像边缘细化实例掩膜的轮廓。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/mask-edge-snap) |
| Morphological Transformation | 对图像进行腐蚀、膨胀等形态学处理。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/morphological-transformation) |
| Nearest Neighbor Detection Match | 按像素距离为每个查询目标找出最近的候选检测。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/nearest-neighbor-detection-match) |
| Pixel Color Count | 在颜色容差内统计匹配指定颜色的像素数量。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/pixel-color-count) |
| SIFT Comparison | 匹配不同图像的 SIFT 描述子，比较局部特征。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/sift-comparison) |
| SIFT | 提取 SIFT 关键点及描述子，供匹配和图像对齐使用。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/sift) |
| Size Measurement | 以已知尺寸的参照物为基准，估算其他目标的尺寸。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/size-measurement) |
| Template Matching | 在待测图像中定位与模板图像匹配的区域。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/classical-computer-vision/template-matching) |

## 变换与裁剪（12 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Absolute Static Crop | 按固定像素坐标和尺寸裁剪。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/absolute-static-crop) |
| Bounding Rectangle | 计算包围检测多边形的最小外接矩形。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/bounding-rectangle) |
| Camera Calibration | 按相机标定参数校正镜头畸变。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/camera-calibration) |
| Detection Offset | 给检测区域增加边距，调整框的范围。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/detection-offset) |
| Detections Combine | 将两组预测拼接成同一组结果。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/detections-combine) |
| Detections Merge | 将多个检测合为一个包围框。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/detections-merge) |
| Detections Transformation | 使用配置的操作链变换检测框或其属性。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/detections-transformation) |
| Dynamic Crop | 按上游检测框逐个裁出目标区域。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/dynamic-crop) |
| GeoTag Detection | 将检测结果从像素坐标投影到实际 GPS 位置。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/geo-tag-detection) |
| QR Code Generator | 将输入文本编码成二维码图像。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/qr-code-generator) |
| Relative Static Crop | 按原图宽高比例裁剪固定区域。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/relative-static-crop) |
| Stitch Images | 通过共同特征对齐两张有重叠的图像并拼接。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/transformations/stitch-images) |

## 视频与跨帧处理（22 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Action Recognition Model | 在一段连续帧上识别动作或事件。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/action-recognition-model) |
| Background Subtraction | 根据历史帧估计背景，提取发生变化的前景。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/background-subtraction) |
| BoT-SORT Tracker | 跨帧关联目标，并可补偿相机运动。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/bo-tsort-tracker) |
| Buffer | 保存最近 N 个输入值，作为一个数组输出。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/buffer) |
| ByteTrack Tracker | 用 ByteTrack 在连续帧之间关联检测，输出目标跟踪 ID。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/byte-track-tracker) |
| Byte Tracker | **已弃用。** 旧版 ByteTrack 跨帧跟踪。官方替代项为 ByteTrack Tracker。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/byte-tracker) |
| Detections Stabilizer | 平滑连续帧的检测结果，减少抖动和闪烁。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/detections-stabilizer) |
| Frame Delay | 取同一路视频在 N 帧之前的输入值。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/frame-delay) |
| Identify Changes | 将当前特征向量与历史数据比较，识别变化。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/identify-changes) |
| Identify Outliers | 对照历史向量分布标记离群样本。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/identify-outliers) |
| Image Stack | 将最近 N 张视频帧压缩后存入先进先出的有界队列。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/image-stack) |
| Line Counter | 依据目标跟踪轨迹，分别统计正反方向的越线数量。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/line-counter) |
| Motion Detection | 用 OpenCV 检测视频中的运动区域。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/motion-detection) |
| OC-SORT Tracker | 使用 OC-SORT 跟踪对象，处理短时遮挡和非线性运动。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/ocsort-tracker) |
| Path Deviation | 用 Fréchet 距离度量运动轨迹与参考路径的偏离。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/path-deviation) |
| PTZ Tracking (ONVIF) | 向兼容 ONVIF 的云台相机发出控制，使其跟随目标。 | [官方说明1](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/ptz-tracking-onvif) · [官方说明2](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/ptz-trackingonvif) |
| SAM2 Video Tracker | 用 SAM 2 视频预测器连续分割并跟踪指定对象。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/sam2-video-tracker) |
| SAM3 Video Tracker | 根据概念或视觉提示，用 SAM 3 跨帧分割并跟踪目标。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/sam3-video-tracker) |
| SORT Tracker | 用轻量 SORT 算法在连续帧之间关联目标。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/sort-tracker) |
| Time in Zone | 按跟踪 ID 统计目标在指定区域内的停留时间。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/timein-zone) |
| Track Class Lock | 对同一轨迹的类别投票，抑制类别随帧跳变。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/track-class-lock) |
| Velocity | 按轨迹位置和时间估算速度，支持平滑与单位换算。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/video-processing/velocity) |

## 逻辑与分支（10 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Continue If | 仅在条件成立时执行下游分支。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/continue-if) |
| Delta Filter | 检测输入值的变化，发生变化时才放行分支。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/delta-filter) |
| Detections Consensus | 在多个检测模型的预测之间建立匹配，按共识规则判断目标是否存在。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/detections-consensus) |
| Detections Filter | 按条件筛选检测结果，仅将符合规则的目标传给下游。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/detections-filter) |
| Inner Workflow | 调用嵌套工作流，并将父工作流参数映射到子工作流输入。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/inner-workflow) |
| OpenAI Decisions Switch | 让视觉模型依据图像从预先定义的分支中选择执行路径。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/open-ai-decisions-switch) |
| Overlap Filter | 依据检测对象与其他类别目标的重叠关系筛选对象。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/overlap-filter) |
| Per-Class Confidence Filter | 为各类别分别设置置信度阈值并过滤检测结果。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/per-class-confidence-filter) |
| Rate Limiter | 限制一个分支的执行频率，常用于控制落盘或告警次数。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/rate-limiter) |
| Switch Case | 将输入值与多个条件比较，选择对应分支。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/logic-and-branching/switch-case) |

## 高级数据处理（26 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Cache Get | 按键读取同一视频上下文中先前写入的缓存值。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/cache-get) |
| Cache Set | 按键保存中间结果，供同一上下文的后续步骤或帧读取。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/cache-set) |
| Cosine Similarity | 计算两个特征向量的余弦相似度。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/cosine-similarity) |
| Current Time | 按指定时区输出当前日期和时间。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/current-time) |
| Detection Event Log | 按跟踪 ID 记录目标首次、最近出现及离场时间，按最少出现帧数筛选事件。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/detection-event-log) |
| Detections Classes Replacement | 用下游分类模型的预测类别替换上游检测框的类别。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/detections-classes-replacement) |
| Detections Difference | 匹配前后两张图的检测结果，分别输出消失、保留和新增的目标。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/detections-difference) |
| Detections List Roll-Up | 将切片或多级裁剪产生的嵌套检测列表汇总回上一层。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/detections-list-roll-up) |
| Detections Stitch | 把各切片内的预测坐标映射回原图，合并切片间的重复检测。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/detections-stitch) |
| Dimension Collapse | 将嵌套的数据收集到同一个列表，减少维度。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/dimension-collapse) |
| Dynamic Zone | 从实例掩膜提取凸多边形，可指定顶点数量，供区域统计或过滤使用。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/dynamic-zone) |
| Environment Secrets Store | 从运行环境读取指定的密钥，供需要凭据的步骤使用。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/environment-secrets-store) |
| Expression | 对输入变量执行配置的表达式，生成派生值。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/expression) |
| First Non Empty Or Default | 按顺序取第一个非空输入，全空时输出默认值。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/first-non-empty-or-default) |
| Image Slicer | 将大图切成小块，可分别检测小目标，再把结果拼回原图。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/image-slicer) |
| JSON Parser | 将字符串解析为结构化 JSON。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/json-parser) |
| Model Monitoring Inference Aggregator | 定期将推理结果抽样汇总并上报 Roboflow Model Monitoring。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/model-monitoring-inference-aggregator) |
| Overlap Analysis | 计算两组检测之间的两两重叠程度。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/overlap-analysis) |
| Perspective Correction | 将多边形平面上的检测坐标投影到指定宽高的矩形平面。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/perspective-correction) |
| Property Definition | 从预测或其他步骤的输出中提取类别、置信度、数量等属性。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/property-definition) |
| Roboflow Custom Metadata | 给 Roboflow 模型监控记录附加业务元数据。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/roboflow-custom-metadata) |
| Roboflow Visual Search | 在指定项目中检索视觉上相似的图片。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/roboflow-visual-search) |
| Stitch OCR Detections | 按空间顺序将不同区域的 OCR 检测拼成连续文本。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/stitch-ocr-detections) |
| String Template | 以运行时变量填充文本模板，可用于生成提示词或通知内容。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/string-template) |
| VLM As Classifier | **已弃用。** 把视觉语言模型输出的文本解析成分类预测。新版模型节点可直接输出 predictions。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/vlm-as-classifier) |
| VLM As Detector | **已弃用。** 把视觉语言模型输出的文本解析成检测框。新版模型节点可直接输出 predictions。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/advanced-blocks/vlm-as-detector) |

## 预测可视化（28 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Anomaly Heatmap Visualization | 将异常模型输出的异常分布叠加为热力图。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/anomaly-heatmap-visualization) |
| Background Color Visualization | 给未被模型检测覆盖的背景区域着色。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/background-color-visualization) |
| Blur Visualization | 对检测到的目标区域进行模糊处理。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/blur-visualization) |
| Bounding Box Visualization | 在图像上绘制检测框。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/bounding-box-visualization) |
| Circle Visualization | 在检测区域周围画圆。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/circle-visualization) |
| Classification Label Visualization | 将整图分类结果作为标签绘制在图上。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/classification-label-visualization) |
| Color Visualization | 使用实色填充检测到的对象。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/color-visualization) |
| Corner Visualization | 仅绘制检测框的角点标记。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/corner-visualization) |
| Crop Visualization | 裁出并放大检测部分，用于突出显示。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/crop-visualization) |
| Dot Visualization | 在检测对象的指定锚点画点。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/dot-visualization) |
| Ellipse Visualization | 用椭圆标出检测对象。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/ellipse-visualization) |
| Grid Visualization | 将多张图片按网格排成一张预览图。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/grid-visualization) |
| Halo Visualization | 在目标轮廓周围叠加光晕。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/halo-visualization) |
| Heatmap Visualization | 根据检测分布绘制热力图。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/heatmap-visualization) |
| Icon Visualization | 在固定位置或检测对象位置绘制图标。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/icon-visualization) |
| Keypoint Visualization | 绘制模型预测的关键点。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/keypoint-visualization) |
| Label Visualization | 绘制目标类别或自定义标签。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/label-visualization) |
| Line Counter Visualization | 绘制越线边界及已有的进出计数。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/line-counter-visualization) |
| Mask Visualization | 将预测掩膜叠加到原图。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/mask-visualization) |
| Model Comparison Visualization | 可视化两个模型在同一图像上的检测差异。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/model-comparison-visualization) |
| Pixelate Visualization | 对检测区域做像素化处理。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/pixelate-visualization) |
| Polygon Visualization | 按检测结果绘制多边形轮廓。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/polygon-visualization) |
| Polygon Zone Visualization | 绘制预设多边形区域，辅助检查区域边界。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/polygon-zone-visualization) |
| Reference Path Visualization | 绘制参考运动路径。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/reference-path-visualization) |
| Rich Label Visualization | 以可选字体和抗锯齿样式绘制文本标签。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/rich-label-visualization) |
| Text Display | 按指定样式和位置显示自定义文本。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/text-display) |
| Trace Visualization | 根据跟踪结果绘制历史运动轨迹。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/trace-visualization) |
| Triangle Visualization | 用三角形标记检测对象的位置。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/visualize-predictions/triangle-visualization) |

## 数据存储与外发（9 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| CSV Formatter | 按指定列将上游数据格式化为 CSV。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/csv-formatter) |
| Data Aggregator | 按时间窗口聚合步骤输出，生成统计量。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/data-aggregator) |
| Local File Sink | 把 CSV、JSON 或文本结果写入运行机器的本地文件。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/local-file-sink) |
| Roboflow Asset Library Attributes | 更新 Asset Library 中指定图片的属性和标签。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/roboflow-asset-library-attributes) |
| Roboflow Dataset Upload | 把图像及预测上传到指定 Roboflow 数据集。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/roboflow-dataset-upload) |
| Roboflow Vision Events | 向 Roboflow Vision Events API 发送视觉事件。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/roboflow-vision-events) |
| S3 Sink | 将结果上传到 AWS S3 存储桶。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/s3-sink) |
| Write Vision Event Bundle | 将事件及关联内容打成独立归档包，写入本地目录。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/vision-event-bundle) |
| Webhook Sink | 通过 HTTP 将工作流结果发送给指定的外部 API。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/data-storage/webhook-sink) |

## 通知（4 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Email Notification | 把包含运行结果的通知发送到邮箱。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/notifications/email-notification) |
| Slack Notification | 将消息发送到 Slack。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/notifications/slack-notification) |
| Twilio SMS Notification | 使用 Twilio 发送纯文本短信。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/notifications/twilio-sms-notification) |
| Twilio SMS/MMS Notification | 使用 Twilio 发送文本短信或带媒体的彩信。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/notifications/twilio-smsmms-notification) |

## 自定义节点示例（1 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| Salesforce Work Order Block | 将业务检测转换为 Salesforce 工单，并附上证据图片。它是官方演示的自定义 Python 实现。 | [官方说明](https://docs.roboflow.com/workflows/blocks/blocks/custom-blocks/salesforce-work-order-block) |

## 企业集成（6 项）

| 官方名称 | 作用 | 来源 |
| --- | --- | --- |
| OPC UA Writer Sink | 通过 OPC UA 将结果写入指定服务端的标签，例如 Ignition。 | [官方企业集成](https://docs.roboflow.com/workflows/deploy/enterprise-integrations) |
| MQTT Writer | 向 MQTT 代理发布预测消息，供订阅方消费。 | [官方企业集成](https://docs.roboflow.com/workflows/deploy/enterprise-integrations) |
| PLC Writer | 将工作流中的值写入产线 PLC。 | [官方企业集成](https://docs.roboflow.com/workflows/deploy/enterprise-integrations) |
| Modbus TCP Writer | 通过 Modbus TCP 将结果写入目标设备。 | [官方企业集成](https://docs.roboflow.com/workflows/deploy/enterprise-integrations) |
| Microsoft SQL Server Sink | 将工作流结果写入 SQL Server。 | [官方企业集成](https://docs.roboflow.com/workflows/deploy/enterprise-integrations) |
| Set Stream Camera Parameters | 从上游值或常量设置指定视频流相机的参数，例如曝光、焦距或线频。支持项取决于相机类型。 | [官方企业集成](https://docs.roboflow.com/workflows/deploy/enterprise-integrations) |
