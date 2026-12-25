import Ajv2020 from 'ajv/dist/2020.js'
import workspaceSchema from './contract/workspace-config.schema.json' with { type: 'json' }
import actionBindingSchema from './contract/action-binding.schema.json' with { type: 'json' }

const ajv = new Ajv2020({ allErrors: true, strict: false })
ajv.addSchema(actionBindingSchema)
const validateWorkspace = ajv.compile(workspaceSchema)
const validateAction = ajv.compile(actionBindingSchema)

/** Validate declarative UI configuration only; action existence and permissions need runtime registry checks. */
export function validateWorkspaceConfig(value: unknown) {
  const valid = validateWorkspace(value)
  return {
    valid: !!valid,
    errors: valid ? [] : (validateWorkspace.errors || []).map(error => ({
      path: error.instancePath,
      keyword: error.keyword,
      message: error.message || 'schema validation failed',
    })),
  }
}

/** Validate one declarative action binding; does not grant the declared permission. */
export function validateActionBinding(value: unknown) {
  const valid = validateAction(value)
  return {
    valid: !!valid,
    errors: valid ? [] : (validateAction.errors || []).map(error => ({
      path: error.instancePath,
      keyword: error.keyword,
      message: error.message || 'schema validation failed',
    })),
  }
}
