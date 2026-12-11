import type { Direction } from './game-mode';
import type { Point, World } from './protocol';

const ring = ['up', 'right', 'down', 'left'] as const;
export const TAU = Math.PI * 2;
export const MAX_PITCH = 85 * Math.PI / 180;
export const RETRO_NEAR = .045;

export function clampPitch(angle: number) {
  return Number.isFinite(angle) ? Math.min(MAX_PITCH, Math.max(-MAX_PITCH, angle)) : 0;
}

// Positive pitch lifts the view. The shader receives the same orthonormal pair.
export function pitchBasis(pitch: number) {
  return [Math.sin(pitch), Math.cos(pitch)] as const;
}

export function clipDepth(far: number) {
  return [(far + RETRO_NEAR) / (far - RETRO_NEAR), -2 * far * RETRO_NEAR / (far - RETRO_NEAR)] as const;
}


export function wrapHeading(angle: number) {
  return ((angle % TAU) + TAU) % TAU;
}

// Scene x is east and z is south. Yaw 0 looks north. Exactly one
// existing server cardinal step is sent, regardless of camera angle.
export function relativeDirection(input: Direction, heading: number): Direction {
  const facing = Math.round(wrapHeading(heading) / (Math.PI / 2));
  return ring[(ring.indexOf(input) + facing) % 4];
}

export function inVillage(world: World | undefined, point: Point | undefined): boolean {
  return !!(point && world && world.id === 'gemma-village' && world.width === 30 && world.height === 20 &&
    Number.isInteger(point.x) && Number.isInteger(point.y) &&
    point.x >= 0 && point.x < world.width && point.y >= 0 && point.y < world.height);
}

export type Quality = 'low' | 'normal';
export const settings = {
  low: { width: 640, height: 360, distance: 18, fps: 30, actors: 24 },
  normal: { width: 960, height: 540, distance: 27, fps: 60, actors: 48 },
} as const;

export function bufferSize(width: number, height: number, quality: Quality) {
  const cap = settings[quality];
  const scale = Math.min(1, cap.width / width, cap.height / height);
  return [Math.max(1, Math.round(width * scale)), Math.max(1, Math.round(height * scale))] as const;
}
