import assert from 'node:assert/strict';
import test from 'node:test';
import { adjacent, cardinalStart, WalkClock, walkTravel } from '../src/walk.ts';

test('movement cadence is shared, based on a single outstanding server step', () => {
  const walk = new WalkClock();
  assert.equal(walk.remaining(0), 0);
  walk.sent(0, { x: 14, y: 1 });
  assert.equal(walk.remaining(180), 70);
  assert.equal(walk.observe({ x: 14, y: 1 }), false); // another actor's broadcast
  assert.ok(walk.awaiting);
  assert.equal(walk.observe({ x: 14, y: -1 }), true); // authoritative portal
  assert.equal(walk.remaining(251), 0);
  assert.ok(!walk.awaiting);
  walk.sent(251, { x: 14, y: -1 });
  walk.reject();
  assert.equal(walk.remaining(300), 201);
  walk.reset();
  assert.equal(walk.remaining(300), 0);
});

test('confirmed cardinal moves interpolate most of the cadence, portals snap', () => {
  assert.ok(adjacent({ x: 14, y: 14 }, { x: 14, y: 13 }));
  assert.ok(!adjacent({ x: 14, y: 1 }, { x: 14, y: -1 }));
  assert.ok(!adjacent({ x: 14, y: 1 }, { x: 15, y: 2 }));
  assert.equal(walkTravel(-Infinity, 0), 235);
  assert.equal(walkTravel(0, 250), 235);
  assert.equal(walkTravel(0, 300), 285);
  assert.equal(walkTravel(0, 355), 315);
  assert.equal(walkTravel(0, 5000), 235);
});

test('late confirmations cannot make the camera cut a corner through a wall', () => {
  assert.deepEqual(cardinalStart({ x: 14.7, y: 1 }, { x: 15, y: 1 }, { x: 15, y: 2 }), { x: 15, y: 1 });
  assert.deepEqual(cardinalStart({ x: 14.7, y: 1 }, { x: 15, y: 1 }, { x: 16, y: 1 }), { x: 14.7, y: 1 });
});
