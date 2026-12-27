import test from 'node:test';
import assert from 'node:assert/strict';
import {evaluateShots, template} from './shot-gate.mjs';

const sha = c => c.repeat(64);
const good = {ROS: 'OK', VES: 'OK', LOC: 'OK', LUZ: 'OK'};
let serial = 0;
const unique = () => (++serial).toString(16).padStart(64, '0');
const probe = (anchors = {}, c = 'a') => ({kind: 'probe', media_sha256: sha(c), units: 5, anchors: {...good, ...anchors}});
const final = (extra = {}) => ({kind: 'final', media_sha256: unique(), units: 20, width: 1080, height: 1920, anchors: good, ...extra});
const approval = (c = 'a') => ({status: 'APPROVED', reviewer: 'Sintetico', evidence: 'Prueba offline', probe_sha256: sha(c)});
function plan(attempts = [], ok = null) {
  const p = template();
  p.generation_authorized = true; p.unit_cap = 100;
  for (const r of Object.values(p.references)) Object.assign(r, {status: 'APPROVED', reviewer: 'Sintetico', evidence: 'Prueba offline'});
  Object.assign(p.shots[0], {attempts, approval: ok});
  return p;
}
const next = (...x) => evaluateShots(plan(...x)).shots[0].next;

test('la plantilla queda bloqueada hasta aprobar ambas fichas', () => {
  const r = evaluateShots(template());
  assert.equal(r.status, 'BLOCKED');
  assert.equal(r.blockers.filter(b => b.startsWith('ficha de')).length, 2);
});

test('orden completo: prueba, QA, aprobacion, 1080p y montaje', () => {
  assert.equal(next(), 'RUN_LIGHT_PROBE');
  assert.equal(next([probe()]), 'REQUEST_APPROVAL');
  assert.equal(next([probe()], approval()), 'RENDER_1080P');
  const r = evaluateShots(plan([probe(), final()], approval()));
  assert.equal(r.status, 'READY_FOR_ASSEMBLY');
  assert.equal(r.units_used, 25);
  assert.equal(r.publication_authorized, false);
});

test('una toma fallida se repite sola, maximo dos veces, y luego se cambia', () => {
  const bad = c => probe({ROS: 'X'}, c);
  assert.equal(next([bad('a')]), 'RETRY_THIS_SHOT_ONLY');
  assert.equal(next([bad('a'), bad('b')]), 'RETRY_THIS_SHOT_ONLY');
  assert.equal(next([bad('a'), bad('b'), bad('c')]), 'CHANGE_SHOT');
  const p = plan([probe(), final()], approval());
  p.shots.push({id: 'S02', critical: ['ROS'], attempts: [bad('b')], approval: null});
  assert.deepEqual(evaluateShots(p).shots.map(s => s.next), ['DONE', 'RETRY_THIS_SHOT_ONLY']);
});

test('lo no observable no se aprueba y lo no critico solo avisa', () => {
  assert.equal(next([probe({ROS: 'NO'})]), 'HUMAN_REVIEW');
  assert.equal(next([probe({LUZ: undefined})]), 'HUMAN_REVIEW');
  const r = evaluateShots(plan([probe({LUZ: 'X'})]));
  assert.equal(r.shots[0].next, 'REQUEST_APPROVAL');
  assert.equal(r.shots[0].warnings.length, 1);
});

test('no se puede saltar la prueba, la aprobacion ni reutilizar una aprobacion vieja', () => {
  assert.equal(evaluateShots(plan([final()], approval())).status, 'BLOCKED');
  assert.equal(evaluateShots(plan([probe(), final()])).status, 'BLOCKED');
  assert.equal(next([probe({ROS: 'X'}), probe({}, 'b')], approval('a')), 'REQUEST_APPROVAL');
  assert.equal(next([probe()], {...approval(), revoked: true}), 'REQUEST_APPROVAL');
});

test('el final debe ser 1080p y pasar continuidad', () => {
  assert.equal(next([probe(), final({width: 720, height: 1280})], approval()), 'HUMAN_REVIEW');
  assert.equal(next([probe(), final({height: 99999})], approval()), 'HUMAN_REVIEW');
  assert.equal(next([probe(), final({anchors: {...good, ROS: 'X'}})], approval()), 'RETRY_THIS_SHOT_ONLY');
});

test('sin autorizacion o sin unidades no se pide generar', () => {
  assert.equal(evaluateShots({...plan(), generation_authorized: false}).status, 'NEEDS_AUTHORIZATION');
  assert.equal(evaluateShots({...plan([probe()], approval()), unit_cap: 5}).status, 'NEEDS_AUTHORIZATION');
  assert.equal(evaluateShots({...plan([probe()]), unit_cap: 4}).status, 'BLOCKED');
});

test('un mismo archivo no sirve como prueba y final, ni para dos tomas', () => {
  assert.equal(evaluateShots(plan([probe(), final({media_sha256: sha('a')})], approval())).status, 'BLOCKED');
  const p = plan([probe(), final({media_sha256: sha('f')})], approval());
  p.shots.push({id: 'S02', critical: ['ROS'], attempts: [probe({}, 'b'), final({media_sha256: sha('f')})], approval: approval('b')});
  assert.equal(evaluateShots(p).status, 'BLOCKED');
});

test('una revocacion ambigua invalida la aprobacion y la ficha', () => {
  for (const revoked of ['true', 1, 'yes', null]) {
    assert.equal(next([probe()], {...approval(), revoked}), 'REQUEST_APPROVAL');
    const p = plan([probe(), final()], approval());
    p.references.character.revoked = revoked;
    assert.equal(evaluateShots(p).status, 'BLOCKED');
  }
});

test('una toma agotada no se salva con otro intento: se reemplaza y conserva sus unidades', () => {
  const bad = () => final({anchors: {...good, ROS: 'X'}});
  const p = plan([probe(), bad(), bad(), bad(), final()], approval());
  assert.equal(evaluateShots(p).shots[0].next, 'CHANGE_SHOT');
  p.shots[0].replaced_by = 'S01b';
  p.shots.push({id: 'S01b', critical: ['ROS'], attempts: [probe({}, 'b'), final({units: 1})], approval: approval('b')});
  const r = evaluateShots(p);
  assert.deepEqual(r.shots.map(s => s.next), ['REPLACED', 'DONE']);
  assert.equal(r.status, 'READY_FOR_ASSEMBLY');
  assert.equal(r.units_used, 91);
  for (const target of ['S01', 'no-existe', '', 7]) {
    p.shots[0].replaced_by = target;
    assert.equal(evaluateShots(p).status, 'BLOCKED');
  }
  p.shots[0].replaced_by = 'S01b'; p.shots[1].replaced_by = 'S01';
  assert.equal(evaluateShots(p).status, 'BLOCKED');
});

test('una toma reemplazada se valida igual y solo se reemplaza si esta agotada', () => {
  const bad = c => probe({ROS: 'X'}, c);
  const replaced = attempts => {
    const p = plan(attempts);
    p.shots[0].replaced_by = 'S02';
    p.shots.push({id: 'S02', critical: ['ROS'], attempts: [probe({}, 'd'), final()], approval: approval('d')});
    return p;
  };
  const spent = () => [bad('a'), bad('b'), bad('c')];
  assert.equal(evaluateShots(replaced(spent())).status, 'READY_FOR_ASSEMBLY');
  for (const attempts of [[...spent(), {...probe({}, 'e'), units: '5000'}], [...spent(), {...probe(), media_sha256: 'E'.repeat(64)}],
    {}, [null, 5], [], [bad('a')], [probe()]]) {
    assert.equal(evaluateShots(replaced(attempts)).status, 'BLOCKED');
  }
  const p = replaced(spent());
  p.shots.push({id: 'S03', critical: ['ROS'], attempts: ['1', '2', '3'].map(bad), approval: null, replaced_by: 'S02'});
  assert.equal(evaluateShots(p).status, 'BLOCKED');
});

test('entradas malformadas nunca pasan', () => {
  for (const bad of [null, [], {}, {...plan(), shots: []}, plan([{kind: 'probe'}]), plan([null])]) {
    assert.equal(evaluateShots(bad).status, 'BLOCKED');
  }
});
