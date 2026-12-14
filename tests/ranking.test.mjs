import test from 'node:test';
import assert from 'node:assert/strict';
import {changedSections, fromDraft, maxTotal, toDraft} from '../src/ranking.js';
import {RANKING} from './ranking-fixture.mjs';


test('ranking draft round-trips lists and numbers', () => {
  const draft = toDraft(RANKING);
  assert.equal(draft.location.tiers[0].terms, 'cologne\nköln');
  assert.equal(draft.skills.max_points, '40');
  assert.deepEqual(fromDraft(draft), RANKING);
  assert.equal(maxTotal(RANKING), 80);
  assert.deepEqual(changedSections(draft, RANKING), []);
});

test('edited sections are detected and the maximum follows the weights', () => {
  const draft = toDraft(RANKING);
  draft.location.tiers[0].points = '25';
  draft.location.tiers[0].terms = ' cologne \n\nköln\naachen';
  const ranking = fromDraft(draft);
  assert.deepEqual(ranking.location.tiers[0].terms, ['cologne','köln','aachen']);
  assert.equal(maxTotal(ranking), 95);
  assert.deepEqual(changedSections(draft, RANKING), ['location']);
});
