import type { Point } from './protocol';

export const WALK_INTERVAL = 250;
export const MOVE_ACK_DEADLINE = 2200;
export const WALK_TRAVEL = 235;

export function adjacent(from: Point, next: Point) {
  return Math.abs(from.x - next.x) + Math.abs(from.y - next.y) === 1;
}

// If acknowledgments bunch up at a corner, finish the previous axis
// before turning; interpolating diagonally could cut through a solid tile.
export function cardinalStart(rendered: Point, from: Point, to: Point): Point {
  return { x: from.x === to.x ? from.x : rendered.x, y: from.y === to.y ? from.y : rendered.y };
}

// Use a recent confirmed cadence, not client-side prediction. Long idle
// gaps leave the first step at normal duration; caps absorb delayed acks.
export function walkTravel(previousMs: number, now: number) {
  const gap = now - previousMs;
  return gap <= 365 ? Math.max(WALK_TRAVEL, Math.min(315, gap - 15)) : WALK_TRAVEL;
}

export class WalkClock {
  private sentAt = -Infinity;
  private start?: Point;
  get awaiting() { return this.start !== undefined; }
  remaining(now: number) { return Math.max(0, WALK_INTERVAL - (now - this.sentAt)); }
  sent(now: number, from: Point) {
    this.sentAt = now;
    this.start = { x: from.x, y: from.y };
  }
  observe(at: Point) {
    if (!this.start || (at.x === this.start.x && at.y === this.start.y)) return false;
    this.reject();
    return true;
  }
  reject() { this.start = undefined; }
  reset() { this.sentAt = -Infinity; this.reject(); }
}
