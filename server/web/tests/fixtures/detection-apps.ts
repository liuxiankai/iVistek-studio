import type { Application, ApplicationInput, SessionContext } from '../../src/features/detection/api'

export function singlePlanApplication(value: Omit<Application, 'config'> & { project_id?: string; config: Omit<SessionContext, 'inspection_item' | 'match'> }): Application {
  const { project_id, project_name, source_id, source_name, model_id, model_name, model_sha256, plugin_id, plugin_name, plugin_version, plugin_contract,
    plugin_config, confidence, image_size, device, task, categories, ...common } = value.config
  const { project_id: _legacyProject, ...application } = value
  return { ...application, config: { ...common, plans: [{ id: 'default', name: '默认方案', inspection_item: 'default', match: {},
    project_id, project_name, source_id, source_name,
    model_id, model_name, model_sha256, plugin_id, plugin_name, plugin_version, plugin_contract, plugin_config,
    confidence, image_size, device, task, categories }] } }
}
export function sessionContext(app: Application): SessionContext {
  const { plans, ...common } = app.config
  const { id, name, ...plan } = plans[0]!
  return { ...common, ...plan, plan_id: id, plan_name: name }
}
export function saveApplication(app: Application, input: ApplicationInput): Application {
  return { ...app, name: input.name, config: { ...app.config, ...input,
    plans: input.plans.map((plan) => ({ ...app.config.plans[0]!, ...plan })) } }
}
