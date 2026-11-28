import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createFormStore, formDefinitionSchema } from '@esheet/core';
import { dump, load } from 'js-yaml';

const formUrl = new URL('../forms/phenx-770101/form.yaml', import.meta.url);
const original = load(await readFile(formUrl, 'utf8'));
const definition = formDefinitionSchema.parse(original);
assert.deepEqual(definition, original, 'Schema parsing discarded part of the example');

const variableId = 'PX770101010000';
assert.equal(definition.pages.length, 1);
assert.equal(definition.pages[0].fields.length, 1);
const field = definition.pages[0].fields[0];
assert.equal(field.id, variableId);
assert.equal(field.fieldType, 'radio');
assert.ok(!field.required, 'A respondent may skip the question');
assert.equal(definition._sourceData.phenx.protocolId, '770101');
assert.equal(definition.description, definition._sourceData.phenx.attribution);
assert.ok(definition.description.includes('www.phenxtoolkit.org'));
assert.equal(field._sourceData.phenx.variableId, variableId);
assert.deepEqual(field.options.map(({ id, value }) => [id, value]), [
  ['1', 'Excellent'],
  ['2', 'Very good'],
  ['3', 'Good'],
  ['4', 'Fair'],
  ['5', 'Poor'],
  ['7', 'Refused'],
  ['9', "Don't know"],
]);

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
const exportedField = reparsed.pages[0].fields[0];
assert.equal(exportedField.id, field.id);
assert.equal(exportedField.question, field.question);
assert.deepEqual(exportedField.options, field.options);
assert.deepEqual(exportedField._sourceData, field._sourceData);

const reopened = createFormStore(reparsed);
const unanswered = reopened.getState().hydrateResponse().items;
assert.equal(unanswered.length, 1);
assert.equal(unanswered[0].id, variableId);
assert.equal(unanswered[0].answer, undefined);
for (const { id, value } of exportedField.options) {
  reopened.getState().setResponse(variableId, { selected: { id, value } });
  const [item] = reopened.getState().hydrateResponse().items;
  assert.deepEqual(item.answer, { id, value }, 'eSheet must retain the selected code and label');
}

console.log('Verified PhenX 770101: native YAML edit and export, provenance, and seven distinct coded responses.');
