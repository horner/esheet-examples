import assert from 'node:assert/strict';
import { readFile, readdir } from 'node:fs/promises';
import { createFormStore, formDefinitionSchema, resolveEffect, validateField } from '@esheet/core';
import { dump, load } from 'js-yaml';

const formsRoot = new URL('../forms/', import.meta.url);
const entries = (await readdir(formsRoot, { withFileTypes: true }))
  .filter((entry) => entry.isDirectory() && entry.name.startsWith('phenx-'))
  .sort((a, b) => a.name.localeCompare(b.name));
assert.ok(entries.length, 'No local PhenX forms found');

// Exercise each authored choice on a reachable branch. Native export correctly
// omits hidden questions, even if the store has an old answer for one.
function followBranch(field, fieldsById, store) {
  const state = store.getState();
  if (resolveEffect('visible', field, state.normalized, state.responses)) return;
  const rule = field.rules.find(rule => rule.effect === 'visible');
  for (const condition of rule.logic === 'OR' ? rule.conditions.slice(0, 1) : rule.conditions) {
    const target = fieldsById.get(condition.targetId);
    followBranch(target, fieldsById, store);
    const { operator, expected } = condition;
    let response = {};
    if (operator === 'includes') {
      const selected = store.getState().responses[target.id]?.selected ?? [];
      response.selected = [...selected, target.options.find(option => option.id === expected)];
    } else if (operator === 'greaterThan') {
      response.answer = String(Number(expected) + 1);
    } else if (operator === 'equals' || operator === 'notEmpty') {
      if (target.options) {
        response.selected = operator === 'equals' ? target.options.find(option => option.id === expected) : target.options[0];
      } else {
        response.answer = operator === 'equals' ? expected : '1';
      }
    } else {
      assert.ok(operator === 'empty' || operator === 'notEquals');
    }
    store.getState().setResponse(target.id, response);
  }
  assert.ok(resolveEffect('visible', field, state.normalized, store.getState().responses),
    'Could not reach source branch for ' + field.id);
}

async function verifyForm(name) {
  const root = new URL(name + '/', formsRoot);
  const source = JSON.parse(await readFile(new URL('source.json', root), 'utf8'));
  const original = load(await readFile(new URL('form.yaml', root), 'utf8'));
  const definition = formDefinitionSchema.parse(original);
  assert.deepEqual(definition, original, 'Schema parsing discarded part of the example');
  assert.equal(definition.id, name);
  assert.equal(definition._sourceData.phenx.protocolId, name.slice('phenx-'.length));
  assert.deepEqual(definition._sourceData.phenx, source);
  assert.equal(definition.description, source.attribution);
  assert.ok(definition.description.includes('www.phenxtoolkit.org'));
  const fields = definition.pages.flatMap(page => page.fields);
  assert.equal(new Set(fields.map(f => f.id)).size, fields.length, 'Duplicate field IDs');
  assert.ok(fields.some(f => f.fieldType !== 'display'));

  // Follow the builder's edit and native YAML export path, entirely in memory.
  const store = createFormStore(definition);
  const editedTitle = definition.title + ' (edited)';
  store.getState().setFormTitle(editedTitle);
  const hydrated = store.getState().hydrateDefinition();
  const reparsed = formDefinitionSchema.parse(load(dump(hydrated, { indent: 2, lineWidth: -1 })));
  assert.deepEqual(reparsed, hydrated);
  assert.equal(reparsed.title, editedTitle);
  assert.equal(reparsed.id, definition.id);
  assert.equal(reparsed.description, definition.description);
  assert.deepEqual(reparsed._sourceData, definition._sourceData);
  const reopened = createFormStore(reparsed);
  const exported = reparsed.pages.flatMap(page => page.fields);
  const fieldsById = new Map(exported.map(field => [field.id, field]));
  assert.deepEqual(exported.map(f => f.id), fields.map(f => f.id));
  assert.ok(reopened.getState().hydrateResponse().items.every(item => item.answer === undefined));
  let options = 0;
  for (let i = 0; i < fields.length; i++) {
    const field = fields[i];
    // Hydration may add native layout defaults; every authored property must survive.
    for (const [key, value] of Object.entries(field)) assert.deepEqual(exported[i][key], value);
    const provenance = field._sourceData.phenx;
    if (source.sourceFormat === 'phenx-data-dictionary-csv') {
      if (field.fieldType === 'display') {
        assert.equal(provenance.url, source.url);
      } else {
        assert.ok(provenance.dictionaryName, 'Missing original dictionary variable name');
        assert.equal(source.dataDictionary.fieldTypes[field.id], field.fieldType);
        assert.equal(provenance.variableId, field.id);
      }
    } else {
      assert.ok(provenance.redcapName, 'Missing original REDCap name');
    }
    if (provenance.variableId) assert.equal(field.id, provenance.variableId);
    for (const rule of field.rules ?? []) {
      for (const condition of rule.conditions) {
        assert.ok(fields.some(f => f.id === condition.targetId), 'Dangling condition target');
      }
    }
    reopened.getState().resetResponses();
    followBranch(field, fieldsById, reopened);
    for (const { id, value } of field.options ?? []) {
      assert.equal(typeof id, 'string', 'Source option IDs must retain their spelling');
      const selected = field.fieldType === 'check' ? [{ id, value }] : { id, value };
      reopened.getState().setResponse(field.id, { selected });
      const item = reopened.getState().hydrateResponse().items.find(item => item.id === field.id);
      assert.deepEqual(item.answer, selected, 'eSheet must retain the chosen code and label');
      options++;
    }
  }

  if (source.protocolId === '231201') {
    const bySourceName = new Map(fields.map(field => [field._sourceData.phenx.redcapName, field]));
    const quantity = bySourceName.get('dietary_intake_cereal');
    const unit = bySourceName.get('dietary_intake_cereal_unit');
    const confirmation = bySourceName.get('dietary_intake_cereal_confirmation');
    const normalized = store.getState().normalized;
    for (const [unitId, threshold] of [['1', 1], ['2', 14], ['3', 60]]) {
      const responses = { [unit.id]: { selected: unit.options.find(option => option.id === unitId) } };
      assert.equal(resolveEffect('visible', confirmation, normalized, responses), false);
      for (const [answer, show] of [[threshold, false], [threshold + 0.5, true]]) {
        responses[quantity.id] = { answer: String(answer) };
        assert.equal(resolveEffect('visible', confirmation, normalized, responses), show);
      }
    }
    for (const [answer, errors] of [['-0.1', 1], ['0', 0], ['0.5', 0], ['1e100', 0]]) {
      assert.equal(validateField(quantity.id, normalized, { [quantity.id]: { answer } }).length, errors);
    }
  }

  if (source.protocolId === '770101') {
    assert.equal(fields.length, 1);
    assert.equal(fields[0].id, 'PX770101010000');
    assert.equal(fields[0].fieldType, 'radio');
    assert.ok(!fields[0].required);
    assert.deepEqual(fields[0].options.map(({ id, value }) => [id, value]), [
      ['1', 'Excellent'], ['2', 'Very good'], ['3', 'Good'], ['4', 'Fair'],
      ['5', 'Poor'], ['7', 'Refused'], ['9', "Don't know"],
    ]);
  }
  console.log(`${name}: native YAML edit and reopen passed (${fields.length} fields, ${options} coded choices).`);
}

let failures = 0;
for (const entry of entries) {
  try {
    await verifyForm(entry.name);
  } catch (error) {
    console.error(entry.name, error);
    failures++;
  }
}
if (failures) process.exitCode = 1;
