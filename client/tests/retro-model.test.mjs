import assert from 'node:assert/strict';
import test from 'node:test';
import { bufferSize, clampPitch, clipDepth, inVillage, MAX_PITCH, pitchBasis, relativeDirection, RETRO_NEAR } from '../src/retro-model.ts';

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

test('pitch clamp is symmetric and handles invalid input', () => {
  assert.equal(clampPitch(0), 0);
  assert.equal(clampPitch(Math.PI), MAX_PITCH);
  assert.equal(clampPitch(-Math.PI), -MAX_PITCH);
  assert.equal(clampPitch(NaN), 0);
  assert.equal(clampPitch(Infinity), 0);
});

test('level and vertical view preserve camera-space depth and clipping', () => {
  const [a, b] = clipDepth(18);
  const close = (x, y) => assert.ok(Math.abs(x-y) < 1e-10, `${x} instead of ${y}`);
  const projected = (forward, y, angle) => {
    const [sin, cos] = pitchBasis(angle);
    const depth = forward*cos + y*sin;
    return { y: y*cos-forward*sin, depth, clipZ: a*depth+b };
  };
  assert.deepEqual(projected(0, 0, 0), { y: 0, depth: 0, clipZ: b });
  close(projected(2, 1, 0).y, 1);
  close(projected(1, 0, Math.PI/4).y, -Math.SQRT1_2);
  close(projected(1, 0, -Math.PI/4).y, Math.SQRT1_2);
  for (const pitch of [-MAX_PITCH, 0, MAX_PITCH]) {
    const [sin, cos] = pitchBasis(pitch);
    const near = projected(RETRO_NEAR*cos, RETRO_NEAR*sin, pitch);
    const far = projected(18*cos, 18*sin, pitch);
    close(near.y, 0);
    close(near.depth, RETRO_NEAR);
    close(near.clipZ/near.depth, -1);
    close(far.clipZ/far.depth, 1);
    const behind = projected(-cos, -sin, pitch);
    assert.ok(behind.depth < 0 && Number.isFinite(behind.clipZ));
  }
});
