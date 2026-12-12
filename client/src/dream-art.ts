import { MOB_ICON } from './adventure-nav';
import type { DreamActorKind, DreamState, Point } from './protocol';

export type DreamMarker = Point & {
  kind: DreamActorKind | 'dream_enter' | 'dream_exit' | 'dream_closed' | 'dream_open' | 'dream_finale' | 'dream_memorial';
  label: string;
};

export function dreamMarkers(state?: DreamState): DreamMarker[] {
  if (!state) return [];
  if (!state.inside) return [{...state.portal,kind:'dream_enter',label:'Vstup do snu'}];
  return [
    ...state.sites.map(s => ({x:s.x,y:s.y,kind:s.actor.kind,
      label:(state.clues.some(c=>c.id===s.id)?'✓ ':MOB_ICON[s.actor.kind]+' ') + s.actor.name})),
    {...state.exit,kind:'dream_exit',label:'Návrat do vesnice'},
    {...state.door,kind:state.open ? 'dream_open' : 'dream_closed',label:state.door.name},
    ...(state.open ? [{...state.finale,kind:state.resolved ? 'dream_memorial' as const : 'dream_finale' as const,
      label:state.resolved ? 'Památka příběhu' : 'Závěr příběhu'}] : []),
  ];
}

export function dreamWall(state: DreamState | undefined, x: number, y: number) {
  if (!state?.inside) return 0;
  const dx = x-state.area.x, dy = y-state.area.y;
  if (dx < 16 || dx > 47 || dy < 10 || dy > 38) return 0;
  return (dx <= 17 || dx >= 46) && (dy <= 11 || dy >= 37) ? 2 : 1;
}

// Draw the small original sprites both in the Phaser map and in the spare
// quadrants of the WebGL texture atlas. No image download or animation loops.
export function paintDreamIcon(ctx: CanvasRenderingContext2D,
                               kind: DreamActorKind | 'spark') {
  function px(c: string, x: number, y: number, w: number, h: number) {
    ctx.fillStyle = c; ctx.fillRect(x,y,w,h);
  }
  if (kind === 'ghost') {
    px('#584b83',3,4,10,9); px('#978cd0',4,3,8,2);
    px('#c9c4fa',5,4,6,9); px('#e3d8ff',4,6,8,4);
    px('#a898eb',3,11,3,3); px('#a898eb',8,12,4,3);
    px('#393159',5,7,2,2); px('#393159',9,7,2,2); px('#725c99',7,10,2,1);
  } else if (kind === 'fairy') {
    px('#71659d',1,5,4,6); px('#71659d',11,5,4,6);
    px('#e4b7f4',2,6,4,3); px('#e4b7f4',10,6,4,3);
    px('#ad74bc',4,9,3,4); px('#ad74bc',9,9,3,4);
    px('#b48e5a',6,4,4,7); px('#ffe69b',7,4,2,7);
    px('#d9ffff',7,1,2,2); px('#f8ebff',1,2,2,2); px('#f8ebff',13,2,2,2);
  } else if (kind === 'animal') {
    px('#70505c',2,8,10,5); px('#957075',3,7,8,5); px('#e2c182',9,5,5,5);
    px('#d3ae79',10,2,2,4); px('#d3ae79',13,3,2,4); px('#352841',12,6,2,1);
    px('#70505c',0,7,3,2); px('#70505c',4,12,2,2); px('#70505c',10,12,2,2);
  } else {
    px('#25213c',5,1,6,14); px('#25213c',1,5,14,6);
    px('#ffda86',7,2,2,12); px('#ffda86',2,7,12,2);
    px('#ffeed1',5,5,6,6); px('#fff9ec',7,7,2,2);
  }
}
