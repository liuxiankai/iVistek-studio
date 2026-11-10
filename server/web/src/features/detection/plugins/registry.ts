import { SceneUIRegistry } from './contract'
import { objectDetectionUI } from './object-detection'
import { brakeValveUI } from './brake-valve'
import { quantityCheckUI } from './quantity-check'

// Explicit bundled registration; never import code from a server-supplied URL.
export const sceneUIRegistry = new SceneUIRegistry([
  objectDetectionUI,
  brakeValveUI,
  quantityCheckUI,
])
