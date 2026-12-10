import assert from 'node:assert/strict';
import test from 'node:test';
import { bufferSize, inVillage, relativeDirection } from '../src/retro-model.ts';

test('3D camera-relative inputs still map to exactly one server cardinal step', () => {
  for (const [heading, expected] of [[0,'up'], [90,'right'], [180,'down'], [270,'left'], [360,'up'], [-90,'left']]) {
    assert.equal(relativeDirection('up', heading * Math.PI / 180), expected);
  }
  assert.equal(relativeDirection('right', Math.PI / 2), 'down');
  assert.equal(relativeDirection('down', Math.PI), 'up');
  assert.equal(relativeDirection('left', -Math.PI / 2), 'down');
  assert.equal(relativeDirection('up', 44 * Math.PI / 180), 'up');
});

test('Phase A admits only authoritative Gemma Village coordinates', () => {
  const village = { id: 'gemma-village', width: 30, height: 20 };
  assert.ok(inVillage(village, { x: 0, y: 0 }));
  assert.ok(inVillage(village, { x: 29, y: 19 }));
  for (const [x,y] of [[30, 11], [14, -1], [-1, 11], [14, 20], [1.5, 0], [NaN, 0]]) {
    assert.equal(inVillage(village, { x, y }), false);
  }
  assert.equal(inVillage({ ...village, id: 'other' }, { x: 0, y: 0 }), false);
});

test('3D back buffers are capped without device-pixel multiplication', () => {
  assert.deepEqual(bufferSize(3840, 2160, 'low'), [640, 360]);
  assert.deepEqual(bufferSize(3840, 2160, 'normal'), [960, 540]);
  assert.deepEqual(bufferSize(360, 800, 'low'), [162, 360]);
  assert.deepEqual(bufferSize(320, 220, 'low'), [320, 220]);
});
