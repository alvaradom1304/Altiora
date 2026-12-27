#!/usr/bin/env node
/** Siguiente paso por toma: fichas -> prueba liviana -> QA -> aprobacion -> 1080p. No genera video ni autoriza creditos. */
import {resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {readEvidence} from './production-qa.mjs';

const MAX_RETRIES = 2;
const isObject = x => x !== null && typeof x === 'object' && !Array.isArray(x);
const text = x => typeof x === 'string' && x.trim().length > 0;
const hash = x => typeof x === 'string' && /^[a-f0-9]{64}$/.test(x);
const units = x => typeof x === 'number' && Number.isFinite(x) && x >= 0;
const approved = x => isObject(x) && x.status === 'APPROVED' && (x.revoked === undefined || x.revoked === false) && text(x.reviewer) && text(x.evidence);

export function template() {
  const reference = anchors => ({status: 'PENDING', reviewer: '', evidence: '', anchors});
  return {
    schema_version: 1, generation_authorized: false, unit_cap: 0,
    references: {character: reference(['ROS', 'VES']), location: reference(['LOC', 'LUZ'])},
    shots: [{id: 'S01', critical: ['ROS', 'VES'], attempts: [], approval: null}]
  };
}

function reviewAnchors(attempt, anchors, critical) {
  const value = a => isObject(attempt.anchors) ? attempt.anchors[a] : undefined;
  if (critical.some(a => value(a) === 'X')) return 'FAIL';
  // No observable, ausente o mal escrito nunca cuenta como aprobado.
  if (critical.some(a => value(a) !== 'OK') || anchors.some(a => !['OK', 'X', 'NO'].includes(value(a)))) return 'REVIEW';
  return 'PASS';
}

function nextForShot(shot, anchors) {
  const problems = [];
  const critical = Array.isArray(shot.critical) ? shot.critical : [];
  if (!critical.length || !critical.every(a => anchors.includes(a))) problems.push('anclas criticas ausentes o fuera de las fichas');
  const attempts = Array.isArray(shot.attempts) ? shot.attempts : [];
  if (!Array.isArray(shot.attempts)) problems.push('attempts debe ser una lista');
  if (attempts.some(a => !isObject(a) || !['probe', 'final'].includes(a.kind) || !hash(a.media_sha256) || !units(a.units))) {
    problems.push('intento sin tipo, SHA-256 o unidades validas');
  }
  if (problems.length) return {next: 'FIX_PLAN', problems, warnings: []};

  const probes = attempts.filter(a => a.kind === 'probe'), finals = attempts.filter(a => a.kind === 'final');
  const firstFinal = attempts.findIndex(a => a.kind === 'final');
  if (firstFinal === 0 || (firstFinal > 0 && attempts.slice(firstFinal).some(a => a.kind === 'probe'))) {
    return {next: 'FIX_PLAN', problems: ['el render final debe ir despues de la prueba liviana'], warnings: []};
  }
  const assess = list => {
    // Agotar los reintentos cierra la toma: otro intento no la salva; se reemplaza con replaced_by.
    if (list.filter(a => reviewAnchors(a, anchors, critical) === 'FAIL').length > MAX_RETRIES) return 'CHANGE_SHOT';
    const last = list.at(-1);
    const verdict = reviewAnchors(last, anchors, critical);
    if (verdict === 'FAIL') return 'RETRY_THIS_SHOT_ONLY';
    return verdict === 'REVIEW' ? 'HUMAN_REVIEW' : null;
  };
  const warnings = attempts.length
    ? anchors.filter(a => !critical.includes(a) && attempts.at(-1).anchors?.[a] !== 'OK').map(a => `ancla no critica sin aprobar: ${a}`) : [];
  if (!probes.length) return {next: 'RUN_LIGHT_PROBE', problems, warnings};
  const probeIssue = assess(probes);
  if (probeIssue) return {next: finals.length ? 'FIX_PLAN' : probeIssue,
    problems: finals.length ? ['hay un render final sin prueba aprobada'] : problems, warnings};
  // La aprobacion queda ligada al archivo exacto de la ultima prueba.
  if (!approved(shot.approval) || shot.approval.probe_sha256 !== probes.at(-1).media_sha256) {
    return {next: finals.length ? 'FIX_PLAN' : 'REQUEST_APPROVAL',
      problems: finals.length ? ['hay un render final sin aprobacion de su prueba'] : problems, warnings};
  }
  if (!finals.length) return {next: 'RENDER_1080P', problems, warnings};
  const last = finals.at(-1);
  const exhausted = assess(finals) === 'CHANGE_SHOT';
  if (!exhausted && (!Number.isInteger(last.width) || !Number.isInteger(last.height)
    || Math.min(last.width, last.height) !== 1080 || Math.max(last.width, last.height) > 1920)) {
    return {next: 'HUMAN_REVIEW', problems: ['el render final no es 1080p'], warnings};
  }
  return {next: assess(finals) ?? 'DONE', problems, warnings};
}

function resolveShot(shot, anchors) {
  const result = nextForShot(shot, anchors);
  if (shot.replaced_by === undefined || result.next === 'FIX_PLAN') return result;
  return result.next === 'CHANGE_SHOT' ? {...result, next: 'REPLACED'}
    : {...result, next: 'FIX_PLAN', problems: ['solo se reemplaza una toma que agoto sus reintentos']};
}

export function evaluateShots(plan) {
  plan = isObject(plan) ? plan : {};
  const blockers = [];
  if (plan.schema_version !== 1) blockers.push('schema_version debe ser 1');
  const refs = isObject(plan.references) ? plan.references : {};
  const anchors = [];
  for (const [key, label] of [['character', 'personaje'], ['location', 'local']]) {
    const ref = refs[key];
    const valid = isObject(ref) && Array.isArray(ref.anchors) && ref.anchors.length > 0 && ref.anchors.every(text);
    if (valid) anchors.push(...ref.anchors);
    if (!approved(ref) || !valid) blockers.push(`ficha de ${label} sin aprobar o sin anclas`);
  }
  if (new Set(anchors).size !== anchors.length) blockers.push('anclas repetidas entre fichas');
  const shots = Array.isArray(plan.shots) ? plan.shots : [];
  if (!shots.length || !shots.every(s => isObject(s) && text(s.id)) || new Set(shots.map(s => s?.id)).size !== shots.length) {
    blockers.push('lista de tomas vacia, sin id o con ids repetidos');
  }
  const attempts = shots.flatMap(s => Array.isArray(s?.attempts) ? s.attempts : []);
  const hashes = attempts.map(a => a?.media_sha256).filter(hash);
  if (new Set(hashes).size !== hashes.length) blockers.push('un mismo archivo figura en varios intentos o tomas');
  const targets = shots.map(s => s?.replaced_by).filter(x => x !== undefined);
  if (new Set(targets).size !== targets.length) blockers.push('una misma toma reemplaza a varias');
  const byId = new Map(shots.map(s => [s?.id, s]));
  for (const shot of shots) {
    const seen = new Set();
    let current = shot;
    while (isObject(current) && current.replaced_by !== undefined && !seen.has(current.id)) {
      seen.add(current.id);
      current = byId.get(current.replaced_by);
    }
    if (!isObject(current) || seen.has(current.id)) {
      blockers.push(`reemplazo inexistente o circular en la toma ${shot?.id}`);
    }
  }
  const used = attempts.reduce((sum, a) => sum + (units(a?.units) ? a.units : 0), 0);
  if (!units(plan.unit_cap)) blockers.push('unit_cap ausente o invalido');
  else if (used > plan.unit_cap) blockers.push(`tope de unidades superado: ${used} > ${plan.unit_cap}`);

  const results = blockers.length ? [] : shots.map(s => ({id: s.id, ...resolveShot(s, anchors)}));
  const spends = results.filter(r => ['RUN_LIGHT_PROBE', 'RETRY_THIS_SHOT_ONLY', 'CHANGE_SHOT', 'RENDER_1080P'].includes(r.next));
  let status = 'IN_PROGRESS';
  if (blockers.length || results.some(r => r.next === 'FIX_PLAN')) status = 'BLOCKED';
  else if (results.every(r => ['DONE', 'REPLACED'].includes(r.next))) status = 'READY_FOR_ASSEMBLY';
  else if (spends.length && (plan.generation_authorized !== true || used >= plan.unit_cap)) status = 'NEEDS_AUTHORIZATION';
  return {
    schema_version: 1, status, blockers, shots: results, units_used: used,
    units_left: units(plan.unit_cap) ? Math.max(plan.unit_cap - used, 0) : null,
    publication_authorized: false,
    limitations: ['Evalua lo declarado en el plan; no abre los videos ni autentica a quien aprueba.',
      'No conoce el costo del siguiente intento: comparar units_left antes de generar.',
      'READY_FOR_ASSEMBLY pasa a montaje y a production:qa; no autoriza publicar ni gastar.']
  };
}

async function main() {
  const args = process.argv.slice(2);
  if (args.length === 1 && args[0] === '--template') {console.log(JSON.stringify(template(), null, 2)); return;}
  if (args.length !== 2 || args[0] !== '--plan') throw new Error('Usar --template o --plan <ruta-relativa.json>');
  const result = evaluateShots(await readEvidence(process.cwd(), args[1]));
  console.log(JSON.stringify(result, null, 2));
  if (result.status !== 'READY_FOR_ASSEMBLY') process.exitCode = 2;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(error => {console.error('SHOT_GATE_FAILED: ' + error.message); process.exitCode = 1;});
}
