import type { ErrorObject } from 'ajv'
import { Ajv2020 } from 'ajv/dist/2020.js'
import workspaceSchema from './contract/workspace-config.schema.json' with { type: 'json' }
import actionBindingSchema from './contract/action-binding.schema.json' with { type: 'json' }

const ajv = new Ajv2020({ allErrors: true, strict: false })
ajv.addSchema(actionBindingSchema)
const validateWorkspace = ajv.compile(workspaceSchema)
const validateAction = ajv.compile(actionBindingSchema)

function valueAtPath(value: unknown, pointer: string) {
  if (!pointer) return value
  return pointer.split('/').slice(1).reduce<unknown>((current, part) => {
    const key = part.replace(/~1/g, '/').replace(/~0/g, '~')
    return current && typeof current === 'object' ? (current as Record<string, unknown>)[key] : undefined
  }, value)
}

function validationErrors(errors: typeof validateWorkspace.errors, value: unknown) {
  return (errors || []).map((error: ErrorObject) => {
    const path = error.instancePath || '/'
    const actual = valueAtPath(value, error.instancePath)
    const actualType = actual === null ? 'null' : Array.isArray(actual) ? 'array' : typeof actual
    const sensitive = /token|secret|password|credential|cookie|key/i.test(path)
    const expected = error.keyword === 'type' ? String((error.params as { type?: unknown }).type || 'schema-defined type')
      : error.keyword === 'required' ? 'required field'
      : error.keyword === 'additionalProperties' ? 'no undeclared field'
      : 'schema constraint: ' + error.keyword
    return {
      path,
      keyword: error.keyword,
      message: error.message || 'schema validation failed',
      expected_type: expected,
      actual_type: actualType,
      actual_value: sensitive ? '[REDACTED]' : typeof actual === 'string' ? actual.slice(0, 160)
        : (actual === null || ['number', 'boolean'].includes(typeof actual)) ? actual : '[' + actualType + ']',
      suggested_action: error.keyword === 'required' ? 'Add the missing field using the contract schema.'
        : error.keyword === 'additionalProperties' ? 'Remove the undeclared field or use a compatible schema version.'
        : 'Correct this field to satisfy the declared schema constraint.',
    }
  })
}

/** Validate declarative UI configuration only; validation never grants permissions. */
export function validateWorkspaceConfig(value: unknown) {
  const valid = validateWorkspace(value)
  return { valid: !!valid, errors: valid ? [] : validationErrors(validateWorkspace.errors, value) }
}

/** Validate one declarative action binding; does not grant the declared permission. */
export function validateActionBinding(value: unknown) {
  const valid = validateAction(value)
  return { valid: !!valid, errors: valid ? [] : validationErrors(validateAction.errors, value) }
}
