import { paintGateway, paintSprite, type SpriteKind } from './art';
import { dreamMarkers, dreamWall, paintDreamIcon, type DreamMarker } from './dream-art';
import { castlePaving, castleSkyline, castleTile, type CastleEmit, type CastleLayout } from './castle-modules';
import { ROYAL_ATLAS, ROYAL_TEXTURES, paintRoyalSky, paintRoyalTile } from './royal-atlas';
import { royalRoad, oldApproach } from './royal-road';
import { COMBAT_TEXTURES, guardTexture, makeCombatSword, paintCombatTile } from './combat-art';
import { worldGates } from './gates';
import type { BuildingKind, Civilization, DreamActorKind, DreamCombatState, DreamState, ObjectKind, Player, Point, Region, World } from './protocol';
import { bufferSize, clipDepth, pitchBasis, settings, type Quality } from './retro-model';

import { CHUNK, chunkOf, MAX_GPU_CHUNKS, nearbyChunks, RetroTerrain, UPLOADS_PER_FRAME, type ChunkPoint } from './retro-terrain';

const atlasSize = ROYAL_ATLAS.height, cell = 32, stride = 6;
const textureNames = ['grass', 'path', 'water', 'stone', 'timber', 'roof', 'tree', 'gate',
  'guest', 'mayor', 'sign', 'ember', 'moss', 'moon', 'ai-ember', 'ai-moon', 'ai-moss',
  'forest','meadow','gravel','marsh','sand','snow','mystic','snowtree','fog','return',
  'spring','bloom','pebble','seed','quest','crest',...ROYAL_TEXTURES,...COMBAT_TEXTURES] as const;
// 8 columns × 7 material rows; a small horizon texture shares the same sampler.
const atlasWidth = ROYAL_ATLAS.width;
if (Math.ceil(textureNames.length/8)*cell>ROYAL_ATLAS.skyTop) throw Error('Castle atlas capacity');
type Texture = typeof textureNames[number] | DreamActorKind;
const smallIcons = ['quest', 'ghost', 'fairy', 'animal'] as const;
type P = readonly [number, number, number];
type Writer = { data: number[] | Float32Array; offset: number };

const vertex = `
attribute vec3 a_pos;
attribute vec2 a_uv;
attribute float a_light;
uniform vec3 u_eye;
uniform vec2 u_angle;
uniform vec2 u_scale;
uniform vec2 u_pitch;
uniform vec2 u_clipZ;
uniform float u_actor_batch;
uniform mediump float u_background;
varying mediump vec2 v_screen;
varying mediump vec2 v_uv;
varying mediump float v_light;
varying mediump float v_distance;
varying mediump float v_range;
void main() {
  if (u_background > .5) {
    gl_Position=vec4(a_pos.xy,1.0,1.0);
    v_screen=a_pos.xy;
    v_uv=vec2(0.0); v_light=1.0; v_distance=0.0; v_range=0.0;
    return;
  }
  v_screen=vec2(0.0);
  vec3 p = a_pos - u_eye;
  float forward = dot(p.xz, vec2(u_angle.x, -u_angle.y));
  // Actors store their center in X/Z and a screen-horizontal offset, so
  // yaw changes face them toward the camera without uploading geometry.
  float across = dot(p.xz, vec2(u_angle.y, u_angle.x)) + a_light * u_actor_batch;
  float up = p.y * u_pitch.y - forward * u_pitch.x;
  float depth = forward * u_pitch.y + p.y * u_pitch.x;
  float clipZ = u_clipZ.x * depth + u_clipZ.y;
  gl_Position = vec4(across * u_scale.x, up * u_scale.y, clipZ, depth);
  v_uv = a_uv;
  v_light = mix(a_light, 1.0, u_actor_batch);
  v_distance = depth;
  v_range = length(p.xz);
}
`;
const fragment = `
precision mediump float;
uniform sampler2D u_texture;
uniform vec3 u_fog;
uniform mediump float u_far;
uniform mediump float u_skyline;
uniform mediump float u_background;
uniform mediump float u_royal;
uniform mediump vec3 u_sky_view;
varying mediump vec2 v_screen;
varying mediump vec2 v_uv;
varying mediump float v_light;
varying mediump float v_distance;
varying mediump float v_range;
void main() {
  if (u_background > .5) {
    float x=fract(.5+u_sky_view.x+v_screen.x*u_sky_view.z);
    float y=clamp(.65-v_screen.y*.43-u_sky_view.y*.55,.008,.992);
    gl_FragColor=texture2D(u_texture,vec2((.5+x*255.0)/256.0,(${ROYAL_ATLAS.skyTop}.5+y*${ROYAL_ATLAS.height-ROYAL_ATLAS.skyTop-1}.0)/${ROYAL_ATLAS.height}.0));
    return;
  }
  vec4 texel = texture2D(u_texture, v_uv);
  if (texel.a < 0.5 || v_distance > u_far || (u_skyline > .5 && v_range < 8.0)) discard;
  float fog = clamp((v_distance - 3.0) / (u_far - 2.0), 0.0, 1.0);
  vec3 local = texel.rgb * v_light;
  // Baked orientation tint. No per-fragment rays or dynamic lights.
  local=mix(local,local*vec3(1.09,1.01,.92)+vec3(.044,.018,.012),u_royal);
  vec3 lit = mix(local, mix(u_fog, vec3(.28,.26,.34), .6), u_skyline * .24);
  float veil=mix(fog*fog, fog*fog*.68+fog*.15,u_royal);
  if (u_royal>.5 && v_uv.x>.125 && v_uv.x<.25 && v_uv.y>.375 && v_uv.y<.500) {
    // Received terrain edge curtains use the atlas fog cell (row 3, column 1).
    lit=u_fog;
  }
  gl_FragColor = vec4(mix(lit, u_fog, veil), 1.0);
}
`;

function atlasCanvas() {
  const sheet = document.createElement('canvas');
  sheet.width = atlasWidth; sheet.height = atlasSize;
  const g = sheet.getContext('2d')!;
  const themes = {
    forest: ['#344b38','#455f3c','#263e35','#6d8260'],
    meadow: ['#5b7046','#75844c','#475f3e','#96a55c'],
    gravel: ['#64616b','#837e87','#525360','#aaa1a0'],
    marsh: ['#3b5f51','#4a7062','#2a5049','#8b9b69'],
    sand: ['#95774c','#ab8955','#806043','#cbab6b'],
    snow: ['#929fb2','#b1becd','#6d839c','#dbe7ee'],
    mystic: ['#4e466d','#6a577b','#3c3657','#996b9e'],
    grass: ['#455b4d', '#506b52', '#354c47', '#809169'],
    path: ['#84705e', '#a88d6f', '#6c584e', '#b69b74'],
    water: ['#285767', '#3d7c85', '#224858', '#79a7a5'],
    stone: ['#50576a', '#77798a', '#35394d', '#9291a0'],
    timber: ['#9e7a5b', '#c4a079', '#6a4e42', '#ddbc92'],
    roof: ['#594969', '#8e6290', '#3c304c', '#ad7aa5'],
  } as const;
  const pixel = (color: string, x: number, y: number, w: number, h: number) => {
    g.fillStyle = color; g.fillRect(x, y, w, h);
  };
  const sprite = document.createElement('canvas');
  sprite.width = sprite.height = 24;
  const painter = sprite.getContext('2d')!;
  textureNames.forEach((name, i) => {
    g.save();
    g.translate(i % 8 * cell, Math.floor(i / 8) * cell);
    g.imageSmoothingEnabled = false;
    g.beginPath(); g.rect(0,0,cell,cell); g.clip();
    if (paintRoyalTile(g,name) || paintCombatTile(g,name)) { g.restore(); return; }
    if (name in themes) {
      const [base, light, shade, sparkle] = themes[name as keyof typeof themes];
      pixel(base, 0, 0, cell, cell);
      for (let n = 0; n < 36; n++) {
        const x = (n * 17 + Math.floor(n / 4) * 3) % 32, y = (n * 11 + n * n * 3) % 32;
        pixel(n % 3 === 0 ? shade : light, x, y, name === 'water' ? n % 7 + 3 : n % 3 + 1, n % 2 + 1);
      }
      if (name === 'stone' || name === 'roof' || name === 'timber') {
        for (let y = 0; y < 32; y += 8) {
          pixel(shade, 0, y + 7, 32, 1); pixel(light, 0, y, 32, 1);
          if (name !== 'timber') for (let x = (y % 16 ? 0 : 7); x < 32; x += 16) pixel(shade, x, y, 1, 7);
        }
      }
      if (name === 'water') { pixel(sparkle, 9, 19, 9, 1); pixel(light, 18, 22, 8, 1); }
      if (name === 'grass' || i >= 17) pixel(sparkle, 22, 9, 2, 1);
    } else if (name === 'tree' || name === 'snowtree') {
      pixel('#392d35', 14, 17, 5, 15); pixel('#836951', 14, 22, 2, 10);
      for (let i = 0; i < 6; i++) {
        const start = 13 - i * 2, width = 6 + i * 4;
        pixel('#234e46', start, 1 + i * 4, width, 7);
        pixel('#507d63', start + 1, 1 + i * 4, width - 3, 3);
        pixel(name === 'snowtree' ? '#b5c7d7' : '#6b9375', start + 2, 2 + i * 4, Math.ceil(width / 2), 1);
      }
    } else if (name === 'gate' || name === 'return') {
      g.translate(0, 32); g.rotate(-Math.PI / 2);
      paintGateway(g, 32, name === 'return');
    } else if (name === 'fog') {
      pixel('#2b2b40',0,0,32,32);
    } else if (name === 'crest') {
      // Woven violet cloth with a gold moon and a silver tower. The last
      // unused atlas cell keeps the original texture allocation unchanged.
      pixel('#392945',0,0,32,32); pixel('#59395c',2,1,28,30);
      pixel('#a77c52',2,1,2,30); pixel('#a77c52',28,1,2,30);
      for (let x=6;x<28;x+=5) pixel('#644566',x,1,1,30);
      pixel('#deb471',12,4,9,2); pixel('#deb471',9,6,6,2);
      pixel('#deb471',8,8,4,4); pixel('#deb471',10,12,5,2);
      pixel('#deb471',13,14,9,2);
      pixel('#b8a4c6',11,20,10,8);
      for (const x of [10,15,20]) pixel('#e8d8e9',x,18,3,3);
      pixel('#57435f',15,24,2,4); pixel('#a77c52',6,29,20,1);
    } else if (name === 'quest') {
      smallIcons.forEach((icon, j) => {
        g.save(); g.translate((j%2)*16,Math.floor(j/2)*16);
        paintDreamIcon(g, icon === 'quest' ? 'spark' : icon);
        g.restore();
      });
    } else if (name === 'spring' || name === 'bloom' || name === 'pebble' || name === 'seed') {
      const color = {spring:'#85ced6',bloom:'#b0edff',pebble:'#a0afd4',seed:'#ffc45d'}[name];
      pixel('#272137',11,4,10,24); pixel('#272137',6,10,20,12);
      pixel(color,13,6,6,20); pixel(color,8,12,16,8);
      pixel('#fff5d5',12,12,4,4);
    } else {
      painter.clearRect(0, 0, 24, 24);
      paintSprite(painter, name as SpriteKind);
      g.drawImage(sprite, 0, 0, 32, 32);
    }
    g.restore();
  });
  paintRoyalSky(g);
  return sheet;
}

const uv = new Map<Texture, readonly [number, number, number, number]>(textureNames.map((name, i) => {
  const x = i % 8 * cell, y = Math.floor(i / 8) * cell, edge = .5;
  return [name, [(x + edge) / atlasWidth, (y + edge) / atlasSize,
    (x + cell - edge) / atlasWidth, (y + cell - edge) / atlasSize] as const];
}));

const iconCell = textureNames.indexOf('quest');
smallIcons.forEach((icon, i) => {
  const x = iconCell % 8 * cell + (i % 2)*16;
  const y = Math.floor(iconCell / 8) * cell + Math.floor(i / 2)*16;
  uv.set(icon,[(x+.5)/atlasWidth,(y+.5)/atlasSize,(x+15.5)/atlasWidth,(y+15.5)/atlasSize]);
});

function point(w: Writer, p: P, u: number, v: number, light: number) {
  const i = w.offset, a = w.data;
  a[i] = p[0]; a[i+1] = p[1]; a[i+2] = p[2];
  a[i+3] = u; a[i+4] = v; a[i+5] = light;
  w.offset += stride;
}

function quad(w: Writer, a: P, b: P, c: P, d: P, name: Texture, light = 1) {
  const [u0, v0, u1, v1] = uv.get(name)!;
  point(w, a, u0, v1, light); point(w, b, u1, v1, light); point(w, c, u1, v0, light);
  point(w, a, u0, v1, light); point(w, c, u1, v0, light); point(w, d, u0, v0, light);
}

function box(w: Writer, x: number, z: number, width: number, depth: number, height: number,
             material: Texture, top: Texture = material, floor = 0) {
  const l = x - width / 2, r = x + width / 2, n = z - depth / 2, s = z + depth / 2;
  const a: P = [l,floor,n], b: P = [r,floor,n], c: P = [r,floor,s], d: P = [l,floor,s];
  const A: P = [l,height,n], B: P = [r,height,n], C: P = [r,height,s], D: P = [l,height,s];
  quad(w, a,b,B,A,material,.69); quad(w, b,c,C,B,material,.84);
  quad(w, c,d,D,C,material,1); quad(w, d,a,A,D,material,.76); quad(w, A,B,C,D,top,1);
}

function billboard(w: Writer, x: number, z: number, rx: number, rz: number, width: number,
                   height: number, name: Texture, lift = 0) {
  const a = rx * width / 2, b = rz * width / 2;
  quad(w, [x-a,lift,z-b],[x+a,lift,z+b],[x+a,lift+height,z+b],[x-a,lift+height,z-b],name);
}

// Dynamic actor quads are upright in world Y; only their lateral offsets
// face the camera. The third vertex attribute is offset, not lighting.
function actorSprite(w: Writer, x: number, z: number, size: number, name: Texture, lift = 0) {
  const [u0, v0, u1, v1] = uv.get(name)!;
  const bottom: P = [x, lift, z], top: P = [x, size+lift, z], half = size / 2;
  point(w, bottom, u0, v1, -half); point(w, bottom, u1, v1, half); point(w, top, u1, v0, half);
  point(w, bottom, u0, v1, -half); point(w, top, u1, v0, half); point(w, top, u0, v0, -half);
}

/** A small open treasury alcove at the foot of the tower. Jambs stay at
 * the edges of the chest tile; nothing modifies terrain or collision. */
function treasuryArch(w: Writer, x: number,z: number,floor: number) {
  const cz=z+.11, n=cz-.09, s=cz+.09;
  for (const dx of [-.454,.454]) {
    box(w,x+dx,cz,.092,.18,floor+1.30,'royalStone','royalTrim',floor);
  }
  const ridge=[[-.408,1.30],[-.29,1.52],[0,1.77],[.29,1.52],[.408,1.30]];
  for (let i=1;i<ridge.length;i++) {
    const [a,y]=ridge[i-1],[b,h]=ridge[i], A=x+a,B=x+b,Y=floor+y,H=floor+h;
    quad(w,[B,H,s],[A,Y,s],[A,Y+.16,s],[B,H+.16,s],'royalTrim');
    quad(w,[A,Y,n],[B,H,n],[B,H+.16,n],[A,Y+.16,n],'royalStone',.73);
    quad(w,[A,Y,n],[B,H,n],[B,H,s],[A,Y,s],'royalTrim',.81);
    quad(w,[A,Y+.16,s],[B,H+.16,s],[B,H+.16,n],[A,Y+.16,n],'royalStone',.94);
  }
  box(w,x,cz,.142,.205,floor+1.98,'royalTrim','royalTrim',floor+1.76);
}

function treasureChest(w: Writer, x: number,z: number,floor: number, phase: DreamCombatState['phase']) {
  const boxAt=(dx:number,dz:number,width:number,depth:number,high:number,low:number,mat:Texture) =>
    box(w,x+dx,z+dz,width,depth,floor+high,mat,mat,floor+low);
  boxAt(0,0,.65,.42,.29,0,'chestWood');
  for (const dx of [-.22,.22]) boxAt(dx,0,.065,.431,.295,.035,'chestGold');
  boxAt(0,0,.665,.433,.075,.035,'chestGold');
  if (phase==='fight') {
    boxAt(0,0,.69,.455,.415,.285,'chestWood');
    for (const dx of [-.22,.22]) boxAt(dx,0,.069,.461,.423,.285,'chestGold');
    boxAt(0,.229,.115,.033,.356,.203,'chestGold');
    return;
  }
  // Lid hinged at the back, clearing the mouth rather than levitating.
  const lid=(left:number,right:number,mat:Texture,slide=0) => {
    const a:P=[x+left,floor+.29+slide,z-.212], b:P=[x+right,floor+.29+slide,z-.212];
    const c:P=[x+right,floor+.64+slide,z-.301], d:P=[x+left,floor+.64+slide,z-.301];
    quad(w,a,b,c,d,mat,.84);
  };
  lid(-.34,.34,'chestWood');
  lid(-.25,-.186,'chestGold',.006); lid(.186,.25,'chestGold',.006);
  if (phase==='treasure') {
    boxAt(-.11,.013,.21,.23,.342,.285,'chestGold');
    boxAt(.122,.032,.17,.22,.37,.285,'chestGold');
  }
}

const rooms = new Set(['9:0','18:0','23:0','29:6','29:15','0:6','0:15']);
const grounds = {forest:'forest', meadow:'meadow', mountain:'gravel', wetland:'marsh',
  desert:'sand', snow:'snow', mystic:'mystic'} as const;
const objects = { snow_bloom:'bloom', river_stone:'pebble', sun_seed:'seed' } as const;
type Feature = { type: 'path' | 'quest' | BuildingKind | ObjectKind; x: number; y: number };

function features(state?: Civilization, quest?: Point) {
  const result = new Map<string, Feature[]>();
  function add(p: Point, type: Feature['type']) {
    const key = chunkOf(p.x,p.y);
    const list = result.get(key) ?? [];
    list.push({x:p.x,y:p.y,type}); result.set(key,list);
  }
  for (const p of state?.settlement?.paths ?? []) add(p,'path');
  for (const b of state?.settlement?.buildings ?? []) add(b,b.kind);
  for (const item of state?.objects ?? []) add(item,item.kind);
  if (quest) add(quest,'quest');
  return result;
}

function crossed(w: Writer, x: number, z: number, width: number, h: number, texture: Texture, lift = 0) {
  billboard(w,x,z,1,0,width,h,texture,lift);
  billboard(w,x,z,0,1,width,h,texture,lift);
}

function hut(w: Writer, x: number, z: number, width: number, depth: number, h: number) {
  box(w, x,z,width,depth,h,'timber');
  const a = x-width*.58, b = x+width*.58, n = z-depth*.58, s = z+depth*.58, ridge = h+.34;
  quad(w,[a,h,n],[b,h,n],[b,ridge,z],[a,ridge,z],'roof',.78);
  quad(w,[a,ridge,z],[b,ridge,z],[b,h,s],[a,h,s],'roof',1);
  quad(w,[a,h,s],[a,h,n],[a,ridge,z],[a,ridge,z],'timber',.83);
  quad(w,[b,h,n],[b,h,s],[b,ridge,z],[b,ridge,z],'timber',.68);
}

function castleEmitter(w: Writer): CastleEmit {
  return {
    box(x,z,width,depth,top,material,cap,base) {
      box(w,x,z,width,depth,top,material,cap,base);
      if (base !== undefined && material==='timber' && width>=1 && depth>=.15) {
        // Only the hall ceiling and its crossbeams need a visible underside.
        const l=x-width/2,r=x+width/2,n=z-depth/2,s=z+depth/2;
        quad(w,[l,base,n],[r,base,n],[r,base,s],[l,base,s],material,.56);
      }
    },
    face(a:P,b:P,c:P,d:P,material:Texture,light?:number) { quad(w,a,b,c,d,material,light); },
    roof(x,z,width,depth,base,peak,material) {
      const l=x-width/2, r=x+width/2, n=z-depth/2, t=z+depth/2;
      const a: P=[l,base,n], b: P=[r,base,n], c: P=[r,base,t], d: P=[l,base,t];
      const e: P=[x-width*.23,peak,z], f: P=[x+width*.23,peak,z];
      quad(w,a,b,f,e,material,.69); quad(w,b,c,f,f,material,.83);
      quad(w,c,d,e,f,material,1); quad(w,d,a,e,e,material,.78);
    },
  };
}

function castleLayout(dream?: DreamState): CastleLayout | undefined {
  return dream?.inside && dream.castle ? {x:dream.area.x,y:dream.area.y,style:dream.castle.style,open:dream.open,
    datum:{citadel:2.88,spire:3.24,bastion:2.52}[dream.castle.style]} : undefined;
}

function slopes(w: Writer, terrain: RetroTerrain, x: number, z: number, floor: number, road: boolean, royal: boolean) {
  const edges = [
    [x-1,z,x,z+1,x,z],
    [x+1,z,x+1,z,x+1,z+1],
    [x,z-1,x,z,x+1,z],
    [x,z+1,x+1,z+1,x,z+1],
  ];
  for (const [nx,nz,ax,az,bx,bz] of edges) {
    const neighbor = terrain.sample(nx,nz);
    if (!neighbor) continue;
    const low = neighbor.relief + (neighbor.tile === '~' ? -.11 : 0);
    if (low >= floor) continue; // Just the upper tile owns the stone riser.
    quad(w,[ax,low,az],[bx,low,bz],[bx,floor,bz],[ax,floor,az],royal ? (road ? 'royalPaving' : 'gravel') : road && neighbor.tile==='=' ? 'path' : 'gravel',.82);
  }
}

function royalRock(w:Writer,x:number,z:number,floor:number,hash:number) {
  const h=.68+(hash%5)*.24, side=.47;
  const a:P=[x-side,floor,z-side],b:P=[x+side,floor,z-side],c:P=[x+side,floor,z+side],d:P=[x-side,floor,z+side];
  const lean=(hash%3-1)*.075;
  const A:P=[x-.25+lean,floor+h*.79,z-.26],B:P=[x+.29+lean,floor+h,z-.21],
    C:P=[x+.24+lean,floor+h*.88,z+.30],D:P=[x-.32+lean,floor+h*.99,z+.22];
  quad(w,a,b,B,A,'royalStone',.69);quad(w,b,c,C,B,'royalStone',.86);
  quad(w,c,d,D,C,'royalStone',1);quad(w,d,a,A,D,'royalStone',.76);
  quad(w,A,B,C,D,'royalTrim',.9);
}

/** A visual skirt below the silhouette's plinth. It has no cap / floor
 * and leaves the road and gate unobstructed. Detailed terrain still wins. */
function royalCliffLod(w:Writer,layout:CastleLayout) {
  const {x,y}=layout, rim=layout.datum??3.24;
  const shoulders=[[15.8,19.1,23.2,27.0,29.3],[33.7,36.5,40.5,44.1,48.2]];
  for(const band of shoulders) for(let i=1;i<band.length;i++) {
    const a=band[i-1],b=band[i],j=i%2 ? .27 : 0;
    const A:P=[x+a,rim-.08,y+38.62],B:P=[x+b,rim-.07,y+38.62],
      C:P=[x+b+.21,rim*.44+j,y+40.16+j],D:P=[x+a-.04,rim*.45-j,y+40.22-j],
      E:P=[x+a-.26,.05,y+41.6],F:P=[x+b+.34,.06,y+41.61+j];
    quad(w,A,B,C,D,'gravel',i%2?.99:.84);
    quad(w,D,C,F,E,'gravel',i%2?.71:.8);
  }
}

function buildChunk(terrain: RetroTerrain, chunk: ChunkPoint, world: World, gates: ReturnType<typeof worldGates>,
                    overlays: readonly Feature[], dream: DreamState | undefined, markers: readonly DreamMarker[]) {
  const w: Writer = { data: [], offset: 0 };
  const x0 = chunk.x*CHUNK, z0 = chunk.y*CHUNK;
  const layout = castleLayout(dream), emit = layout ? castleEmitter(w) : undefined;
  const localGates = gates.filter(g => chunkOf(g.x,g.y) === chunk.key);
  let tiles = 0, visibleGates = 0, buildings = 0, items = 0;
  let dreamWallCount = 0, dreamMarkerCount = 0;
  let biome: string | undefined;
  for (let z=z0; z<z0+CHUNK; z++) {
    for (let x=x0; x<x0+CHUNK; x++) {
      const sample = terrain.sample(x,z,chunk.key);
      if (!sample) continue;
      tiles++;
      const {tile, village, landmark} = sample;
      biome ??= sample.biome;
      const gate = localGates.find(g => g.x === x && g.y === z);
      const royal = !!layout && sample.raised;
      const walkable=tile==='.'||tile==='=';
      const royalLane=layout&&royal&&walkable&&royalRoad(x,z,layout.x,layout.y);
      const oldLane=layout&&royal&&oldApproach(x,z,layout.x,layout.y);
      const paved=royalLane ? 'royalPaving' : layout&&royal&&walkable ? castlePaving(x,z,layout) : undefined;
      const ground = paved ?? (royal ? (
        tile==='=' ? (oldLane ? 'path' : 'royalPaving') : tile==='~' ? 'water' :
        tile==='#' || (sample.relief>1.8 && (x*7+z*13)%7===0) ? 'gravel' : tile==='T'?'forest':'meadow')
        : tile === '=' ? 'path' : tile === '~' ? 'water' : sample.biome ? grounds[sample.biome] : 'grass');
      const floor = sample.relief + (tile === '~' ? -.11 : 0);
      const hash = (x*53 + z*31 + x*z*17) >>> 0;
      quad(w,[x,floor,z+1],[x+1,floor,z+1],[x+1,floor,z],[x,floor,z],ground,.86+(hash%4)*.04);
      if (royalLane && layout && ((x+z)&3)===0 && z>layout.y+41) {
        // Put short stone curb accents only on the visual lane's edges.
        for(const dx of [-1,1]) {
          if(!royalRoad(x+dx,z,layout.x,layout.y)&&royalRoad(x,z-1,layout.x,layout.y)&&royalRoad(x,z+1,layout.x,layout.y))
            box(w,x+.5+dx*.44,z+.5,.12,.87,floor+.14,'royalTrim','royalStone',floor);
        }
      }
      if (sample.raised) slopes(w,terrain,x,z,floor,tile==='='||paved==='royalPaving',royal);
      const built = layout && emit && sample.raised && castleTile(emit,x,z,floor,tile,layout);
      if (built) dreamWallCount++;
      if (tile === '#' && !gate && !built) {
        const castle = layout ? 0 : dreamWall(dream,x,z);
        if (castle) {
          dreamWallCount++;
          const h = castle === 2 ? 2.25 : 1.65;
          box(w,x+.5,z+.5,1,1,h,'stone');
          for (const [dx,dz] of [[.25,.25],[.75,.75]]) box(w,x+dx,z+dz,.26,.26,h+.25,'stone', 'stone',h);
        } else if (village && rooms.has(x+':'+z)) hut(w,x+.5,z+.5,1,1,1.30);
        else if (village) box(w,x+.5,z+.5,1,1,1.04,'stone');
        else if (layout && sample.raised) {
          royalRock(w,x+.5,z+.5,floor,hash);
        } else box(w,x+.5,z+.5,1,1,.76+hash%5*.105,
                 sample.biome === 'desert' ? 'sand' : sample.biome === 'mystic' ? 'mystic' : 'gravel',
                 sample.biome === 'snow' ? 'snow' : undefined);
      } else if (tile === 'T') {
        const large = layout && sample.raised;
        crossed(w,x+.5,z+.5,large ? 1.3 : 1.12,large ? 2+(hash%5)*.29 : 1.49+(hash%5)*.12,
          large ? 'royalPine' : sample.biome === 'snow' ? 'snowtree' : 'tree',floor);
      }
      // A few low off-center props leave every existing walking tile clear.
      if (layout && sample.raised && tile==='.' && !paved && z>layout.y+39 && Math.abs(x-layout.x-31)>2) {
        if (hash%23===0) box(w,x+.24,z+.27,.31,.23,floor+.19,'gravel','stone',floor);
        else if (hash%17===0) crossed(w,x+.73,z+.22,.31,.32,'tree',floor);
      }
      // Never paint a speculative floor. A fog curtain masks the exposed
      // edge of a received passable tile until the adjacent chunk arrives.
      if (tile !== '#') {
        const low=floor-.15, high=floor+(layout ? .42 : 2.4);
        if (!terrain.sample(x-1,z)) quad(w,[x,low,z+1],[x,low,z],[x,high,z],[x,high,z+1],'fog');
        if (!terrain.sample(x+1,z)) quad(w,[x+1,low,z],[x+1,low,z+1],[x+1,high,z+1],[x+1,high,z],'fog');
        if (!terrain.sample(x,z-1)) quad(w,[x,low,z],[x+1,low,z],[x+1,high,z],[x,high,z],'fog');
        if (!terrain.sample(x,z+1)) quad(w,[x+1,low,z+1],[x,low,z+1],[x,high,z+1],[x+1,high,z+1],'fog');
      }
      if (village && x === world.sign.x && z === world.sign.y) crossed(w,x+.5,z+.5,.68,.68,'sign');
      if (landmark) {
        // Props reflect the landmark packet, not a local terrain reroll.
        if (landmark.kind === 'spring' || landmark.kind === 'oasis') {
          crossed(w,x+.73,z+.73,.46,.39,'spring',.01);
        } else if (landmark.kind === 'grove') {
          crossed(w,x+.77,z+.73,.39,.61,'tree');
        } else {
          const h = landmark.kind === 'obelisk' ? 1.25 : landmark.kind === 'peak' ? 1.03 : .48;
          box(w,x+.76,z+.76,.26,.26,h,landmark.kind === 'obelisk' ? 'mystic' : 'stone');
        }
      }
      if (gate) {
        visibleGates++;
        const rx = -gate.dy, rz = gate.dx;
        for (const side of [-.42,.42]) box(w,x+.5+rx*side,z+.5+rz*side,.13,.13,1.58,'roof');
        billboard(w,x+.5,z+.5,rx,rz,.49,.43,gate.returning ? 'return' : 'gate',1.25);
      }
    }
  }
  for (const p of overlays) {
    if (!terrain.sample(p.x,p.y,chunk.key)) continue;
    const x = p.x+.5, z = p.y+.5;
    if (p.type === 'path') {
      quad(w,[x-.4,.009,z+.4],[x+.4,.009,z+.4],[x+.4,.009,z-.4],[x-.4,.009,z-.4],'path',.9);
    } else if (p.type === 'quest') {
      crossed(w,x,z,.40,.40,'quest',.83);
    } else if (p.type in objects) {
      items++;
      crossed(w,x,z,.28,.28,objects[p.type as ObjectKind],.04);
    } else {
      buildings++;
      // These are view-only; shift props away from tile centre rather
      // than hiding the camera in them on server-walkable squares.
      if (p.type === 'house') hut(w,x+.22,z+.20,.49,.49,.89);
      else if (p.type === 'well') box(w,x+.21,z+.18,.48,.48,.34,'stone','water');
      else if (p.type === 'market') {
        for (const d of [-.18,.18]) box(w,x+.21+d,z+.23,.07,.07,.85,'timber');
        box(w,x+.21,z+.23,.50,.40,.9,'roof','roof',.79);
      } else {
        box(w,x+.26,z+.23,.24,.31,.71,'stone');
        box(w,x-.04,z+.29,.20,.16,.28,'stone');
      }
    }
  }
  for (const marker of markers) {
    const sample = terrain.sample(marker.x,marker.y,chunk.key);
    if (!sample) continue;
    dreamMarkerCount++;
    const x = marker.x+.5, z = marker.y+.5, floor = sample.relief;
    switch (marker.kind) {
      case 'ghost': crossed(w,x+.16,z,.82,1.05,'ghost',floor+.2); break;
      case 'fairy': crossed(w,x+.22,z,.62,.7,'fairy',floor+.5); break;
      case 'animal': crossed(w,x+.27,z,.72,.69,'animal',floor+.02); break;
      case 'dream_closed':
      case 'dream_open':
        if (layout && sample.raised) { crossed(w,x,z,.45,.39,'quest',floor+2.35); break; }
        // The server alone determines whether the player may cross the tile.
        for (const offset of [-.47,.47]) box(w,x+offset,z,.12,.34,1.8,'stone');
        box(w,x,z,1.05,.34,1.96,'stone','stone',1.8);
        if (marker.kind === 'dream_closed') {
          for (const offset of [-.36,-.18,0,.18,.36]) box(w,x+offset,z,.08,.08,1.8,'mystic');
          for (const y of [.48,1.25]) box(w,x,z,.94,.13,y+.09,'timber','timber',y);
        }
        crossed(w,x,z,.46,.39,'quest',1.62); break;
      case 'dream_enter':
      case 'dream_exit': {
        const c = marker.kind === 'dream_enter' ? x+.35 : x;
        for (const offset of [-.37,.37]) box(w,c+offset,z,.13,.23,floor+1.5,'mystic','mystic',floor);
        box(w,c,z,.87,.23,floor+1.65,'stone','mystic',floor+1.5);
        crossed(w,c,z,.52,.52,'quest',floor+.76); break;
      }
      default:
        box(w,x+.17,z+.2,.44,.47,floor+.45,'stone','stone',floor);
        crossed(w,x+.17,z+.2,.51,.51, marker.kind === 'dream_memorial' ? 'quest' : 'spring',floor+.46); break;
    }
  }
  return { geometry:new Float32Array(w.data), tiles, visibleGates, buildings, items, biome, dreamWallCount, dreamMarkerCount };
}

export type RetroRenderer = ReturnType<typeof makeRetroRenderer>;

export function makeRetroRenderer(parent: HTMLElement, world: World, onLoss: () => void) {
  const canvas = document.createElement('canvas');
  canvas.className = 'retro-canvas';
  canvas.dataset.testid = 'retro-canvas';
  canvas.setAttribute('aria-label', '3D pohled na svět Echo');
  const gl = canvas.getContext('webgl', { alpha: false, antialias: false, depth: true,
    powerPreference: 'low-power', preserveDrawingBuffer: false });
  if (!gl) throw new Error('WebGL unavailable');

  const shaders: WebGLShader[] = [], buffers: WebGLBuffer[] = [];
  const terrain = new RetroTerrain(world), gates = worldGates(world);
  type Mesh = Omit<ReturnType<typeof buildChunk>,'geometry'> & { buffer: WebGLBuffer; count: number };
  const meshes = new Map<string, Mesh>();
  let overlays = new Map<string, Feature[]>();
  let dream: DreamState | undefined, dreamArea = '';
  let combat: DreamCombatState | undefined, sword: ReturnType<typeof makeCombatSword> | undefined;
  let bolt: { points: readonly Point[]; start: number } | undefined;
  let guardSlides = new Map<number, {from: Point; start:number}>();
  let markers = new Map<string, DreamMarker[]>();
  let uploads = 0, meshBytes = 0, evictions = 0;
  function invalidate(keys: Iterable<string>) {
    for (const key of keys) {
      const mesh = meshes.get(key);
      if (mesh) { gl!.deleteBuffer(mesh.buffer); meshes.delete(key); meshBytes -= mesh.count*stride*4; }
    }
  }
  let program: WebGLProgram | null = null, sheet: WebGLTexture | null = null, disposed = false;
  function cleanup() {
    if (disposed) return;
    disposed = true;
    invalidate(meshes.keys());
    for (const buffer of buffers) gl!.deleteBuffer(buffer);
    for (const shader of shaders) gl!.deleteShader(shader);
    gl!.deleteProgram(program); gl!.deleteTexture(sheet);
    gl!.getExtension('WEBGL_lose_context')?.loseContext();
    sword?.destroy();
    canvas.remove();
  }
  function compile(kind: number, source: string) {
    const shader = gl!.createShader(kind);
    if (!shader) throw Error('Shader allocation');
    shaders.push(shader);
    gl!.shaderSource(shader, source);
    gl!.compileShader(shader);
    if (!gl!.getShaderParameter(shader, gl!.COMPILE_STATUS)) throw Error('Shader compilation: ' + gl!.getShaderInfoLog(shader));
    return shader;
  }
  function buffer() {
    const value = gl!.createBuffer();
    if (!value) throw Error('Buffer allocation');
    buffers.push(value);
    return value;
  }

  try {
    program = gl.createProgram();
    if (!program) throw Error('Program allocation');
    gl.attachShader(program, compile(gl.VERTEX_SHADER, vertex));
    gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fragment));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error('Shader link: ' + gl.getProgramInfoLog(program));
    gl.useProgram(program);
    sheet = gl.createTexture();
    if (!sheet) throw Error('Texture allocation');
    gl.bindTexture(gl.TEXTURE_2D, sheet);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, atlasCanvas());
    for (const option of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, option, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.clearColor(.17,.17,.25,1);
    gl.enable(gl.DEPTH_TEST);
    const eye = gl.getUniformLocation(program, 'u_eye'), angle = gl.getUniformLocation(program, 'u_angle');
    const scale = gl.getUniformLocation(program, 'u_scale'), far = gl.getUniformLocation(program, 'u_far');
    const vertical = gl.getUniformLocation(program, 'u_pitch'), clip = gl.getUniformLocation(program, 'u_clipZ');
    const actorBatch = gl.getUniformLocation(program, 'u_actor_batch');
    const fog = gl.getUniformLocation(program, 'u_fog');
    const skylineMode = gl.getUniformLocation(program,'u_skyline');
    const backgroundMode=gl.getUniformLocation(program,'u_background');
    const skyView=gl.getUniformLocation(program,'u_sky_view');
    const royalMode=gl.getUniformLocation(program,'u_royal');
    let climate: string | undefined;
    const pos = gl.getAttribLocation(program, 'a_pos'), tex = gl.getAttribLocation(program, 'a_uv');
    const dim = gl.getAttribLocation(program, 'a_light');
    for (const a of [pos, tex, dim]) gl.enableVertexAttribArray(a);
    const actors = buffer(), skyline = buffer(), sky=buffer(), loot=buffer();
    const screen:Writer={data:[],offset:0};
    quad(screen,[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0],'fog');
    gl.bindBuffer(gl.ARRAY_BUFFER,sky);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(screen.data),gl.STATIC_DRAW);
    let skylineCount=0;
    const dynamic = new Float32Array(6 * stride * (settings.normal.actors + 14));
    const dst = { data: dynamic, offset: 0 };
    gl.bindBuffer(gl.ARRAY_BUFFER, actors);
    gl.bufferData(gl.ARRAY_BUFFER, dynamic.byteLength, gl.DYNAMIC_DRAW);
    // Maximum: 40 closed-chest quads + 31 alcove quads in one batch.
    const chest = new Float32Array(71 * 6 * stride);
    const chestWriter = {data:chest,offset:0};
    gl.bindBuffer(gl.ARRAY_BUFFER,loot);
    gl.bufferData(gl.ARRAY_BUFFER,chest.byteLength,gl.DYNAMIC_DRAW);
    let width = 0, height = 0, actorVertices = 0, lootVertices = 0, drawnEnemies = 0;
    let actorsDirty = true;
    let previousPlayers: readonly Player[] | undefined;
    let previousX = -1, previousY = -1, previousQuality = '';
    function bind(source: WebGLBuffer) {
      gl!.bindBuffer(gl!.ARRAY_BUFFER, source);
      gl!.vertexAttribPointer(pos,3,gl!.FLOAT,false,24,0);
      gl!.vertexAttribPointer(tex,2,gl!.FLOAT,false,24,12);
      gl!.vertexAttribPointer(dim,1,gl!.FLOAT,false,24,20);
    }

    canvas.addEventListener('webglcontextlost', onLoss, { once: true });
    parent.append(canvas);
    function mark(key: string, value: string | number) {
      const label = String(value);
      if (canvas.dataset[key] !== label) canvas.dataset[key] = label;
    }
    return {
      canvas,
      setRegion(region: Region) {
        const dirty = terrain.set(region); invalidate(dirty);
        if (dirty.length) actorsDirty = true;
      },
      removeRegion(id: string) {
        const dirty = terrain.remove(id); invalidate(dirty);
        if (dirty.length) actorsDirty = true;
      },
      clearRegions() { terrain.clear(); invalidate(meshes.keys()); actorsDirty = true; },
      setOverlays(state?: Civilization, quest?: Point) {
        const updated = features(state,quest);
        for (const key of new Set([...overlays.keys(), ...updated.keys()])) {
          if (JSON.stringify(overlays.get(key)) !== JSON.stringify(updated.get(key))) invalidate([key]);
        }
        overlays = updated;
      },
      setCombat(next?: DreamCombatState) {
        if (next === combat) return;
        const now=performance.now();
        if (!next) { bolt=undefined; guardSlides.clear(); }
        else if (next.loadout) {
          const prior=new Map(combat?.enemies.map(e=>[e.id,e]));
          const active=new Map<number,{from:Point;start:number}>();
          for (const e of next.enemies) {
            const old=prior.get(e.id), slide=guardSlides.get(e.id);
            if (old && Math.abs(old.x-e.x)+Math.abs(old.y-e.y)===1)
              active.set(e.id,{from:old,start:now});
            else if (slide && now-slide.start<210) active.set(e.id,slide);
          }
          guardSlides=active;
          if (next.trail?.length && next.seq!==combat?.seq) bolt={points:next.trail,start:now};
        }
        combat=next; actorsDirty=true;
        if (next && !sword) sword=makeCombatSword(parent);
        sword?.equip(next?.loadout?.weapon ?? 'sword');
        sword?.guard(!!next?.loadout?.guarding);
        sword?.show(!!next && (!next.loadout || next.phase==='fight'));
      },
      swingCombat() { if (combat?.phase==='fight') sword?.swing(); },
      combatMotion() { return !!bolt || guardSlides.size>0; },
      setDream(next?: DreamState) {
        const layout = castleLayout(next);
        const area = next?.inside ? next.area.x+':'+next.area.y+':'+(layout?.style ?? '') : '';
        if (area !== dreamArea) {
          // A modest one-time cache refresh when the player crosses the portal.
          dreamArea = area; actorsDirty = true; invalidate(meshes.keys());
          const writer: Writer = { data:[],offset:0 };
          if (layout) {
            royalCliffLod(writer,layout);
            castleSkyline(castleEmitter(writer),layout);
          }
          skylineCount=writer.offset/stride;
          gl!.bindBuffer(gl!.ARRAY_BUFFER,skyline);
          gl!.bufferData(gl!.ARRAY_BUFFER,new Float32Array(writer.data),gl!.STATIC_DRAW);
        }
        dream = next;
        const updated = new Map<string, DreamMarker[]>();
        for (const marker of dreamMarkers(next)) {
          const key = chunkOf(marker.x,marker.y);
          const list = updated.get(key) ?? [];
          list.push(marker); updated.set(key,list);
        }
        for (const key of new Set([...markers.keys(),...updated.keys()])) {
          if (JSON.stringify(markers.get(key)) !== JSON.stringify(updated.get(key))) invalidate([key]);
        }
        markers = updated;
      },
      render(position: Point, heading: number, pitch: number, players: readonly Player[], self: string, quality: Quality) {
        if (disposed) return;
        const w = parent.clientWidth, h = parent.clientHeight;
        if (!w || !h) return;
        const cap = settings[quality];
        if (width !== w || height !== h || previousQuality !== quality) {
          width = w; height = h;
          const [bw, bh] = bufferSize(w, h, quality);
          if (canvas.width !== bw || canvas.height !== bh) { canvas.width = bw; canvas.height = bh; }
          gl!.viewport(0,0,bw,bh);
          // Fixed vertical FOV with a wider horizontal view in landscape.
          gl!.uniform2f(scale, 1.47 * h / w, 1.47);
          gl!.uniform1f(far, cap.distance);
          gl!.uniform2f(clip, ...clipDepth(cap.distance));
        }
        const layout = castleLayout(dream);
        const combatTime=performance.now();
        if (actorsDirty || bolt || guardSlides.size || previousPlayers !== players || previousQuality !== quality ||
            previousX !== Math.round(position.x) || previousY !== Math.round(position.y)) {
          actorsDirty = false; previousPlayers = players; previousQuality = quality;
          previousX = Math.round(position.x); previousY = Math.round(position.y);
          dst.offset = 0;
          const local = players.filter(p => p.id !== self && terrain.sample(p.x,p.y) &&
            (p.x-position.x) ** 2 + (p.y-position.y) ** 2 <= cap.distance ** 2)
            .sort((a,b) => ((a.x-position.x)**2+(a.y-position.y)**2) - ((b.x-position.x)**2+(b.y-position.y)**2));
          if ((world.mayor.x-position.x)**2 + (world.mayor.y-position.y)**2 <= cap.distance**2 &&
              !players.some(p => p.kind === 'ai' && p.role === 'mayor' && p.life_state !== 'offline')) {
            actorSprite(dst,world.mayor.x+.5,world.mayor.y+.5,.94,'mayor');
          }
          for (let i=0; i<Math.min(cap.actors,local.length); i++) {
            const p = local[i];
            const avatar = p.avatar === 'ember' || p.avatar === 'moss' || p.avatar === 'moon' ? p.avatar : undefined;
            const kind = p.kind === 'ai' ? 'ai-' + (avatar ?? 'moon') : (avatar ?? 'guest');
            actorSprite(dst,p.x+.5,p.y+.5,.92,kind as Texture,terrain.elevation(p.x,p.y));
          }
          drawnEnemies=0; chestWriter.offset=0;
          if (combat) {
            for (const mob of combat.enemies.slice(0,10)) {
              if (mob.hp<=0 || !terrain.sample(mob.x,mob.y) ||
                  (mob.x-position.x)**2+(mob.y-position.y)**2>cap.distance**2) continue;
              const slide=guardSlides.get(mob.id);
              const t=slide?Math.min(1,(combatTime-slide.start)/210):1;
              if (slide && t===1) guardSlides.delete(mob.id);
              const dx=slide?(slide.from.x-mob.x)*(1-t):0, dz=slide?(slide.from.y-mob.y)*(1-t):0;
              const floor=terrain.elevation(mob.x,mob.y);
              const height=slide ? floor+(terrain.elevation(slide.from.x,slide.from.y)-floor)*(1-t) : floor;
              actorSprite(dst,mob.x+.5+dx,mob.y+.5+dz,1.14,
                mob.pose?guardTexture(mob.pose,mob.x,mob.y):mob.hp===1?'zombieWounded':'zombie',height);
              drawnEnemies++;
            }
            for (const [id,slide] of guardSlides) if (combatTime-slide.start>=210) guardSlides.delete(id);
            if (bolt) {
              const t=(combatTime-bolt.start)/190;
              if (t>=1) bolt=undefined;
              else for (let streak=0; streak<2; streak++) {
                const f=Math.max(0,Math.min(bolt.points.length-1, t*bolt.points.length-streak*.65));
                const a=bolt.points[Math.floor(f)], b=bolt.points[Math.ceil(f)], blend=f%1;
                if (terrain.sample(a.x,a.y))
                  actorSprite(dst,a.x+.5+(b.x-a.x)*blend,a.y+.5+(b.y-a.y)*blend,
                    streak?.23:.38,'photonBolt',terrain.elevation(a.x,a.y)+.68);
              }
            }
            const p=combat.chest, sample=terrain.sample(p.x,p.y);
            if (combat.training!=='active' && combat.training!=='complete' && sample && (p.x-position.x)**2+(p.y-position.y)**2<=cap.distance**2) {
              if (layout && sample.raised) treasuryArch(chestWriter,p.x+.5,p.y+.5,sample.relief);
              treasureChest(chestWriter,p.x+.5,p.y+.5,sample.relief,combat.phase);
              if (combat.phase==='fight') actorSprite(dst,p.x+.5,p.y+.5,.4,'combatLock',sample.relief+.53);
            }
          }
          lootVertices=chestWriter.offset/stride;
          if (lootVertices) {
            gl!.bindBuffer(gl!.ARRAY_BUFFER,loot);
            gl!.bufferSubData(gl!.ARRAY_BUFFER,0,chest.subarray(0,chestWriter.offset));
          }
          actorVertices = dst.offset / stride;
          gl!.bindBuffer(gl!.ARRAY_BUFFER, actors);
          gl!.bufferSubData(gl!.ARRAY_BUFFER, 0, dynamic.subarray(0,dst.offset));
          mark('retroActors', Math.min(cap.actors,local.length));
        }
        const mood = layout?.style ?? '';
        if (climate !== mood) {
          climate = mood;
          const backdrop: [number,number,number] = mood ? [.57,.43,.49] : [.17,.17,.25];
          gl!.uniform1f(royalMode,Number(!!mood));
          gl!.uniform3f(fog,...backdrop);
          gl!.clearColor(...backdrop,1);
        }
        const eyeHeight = .71+terrain.elevation(position.x,position.y);
        gl!.uniform3f(eye,position.x+.5,eyeHeight,position.y+.5);
        gl!.uniform2f(angle,Math.sin(heading),Math.cos(heading));
        gl!.uniform2f(vertical,...pitchBasis(pitch));
        gl!.clear(gl!.COLOR_BUFFER_BIT | gl!.DEPTH_BUFFER_BIT);
        gl!.uniform1f(actorBatch,0);
        const chunks = nearbyChunks(terrain,position,heading,pitch,cap.distance,w/h,!!layout,eyeHeight);
        const wanted = new Set(chunks.map(chunk => chunk.key));
        let draws = 0, vertices = 0, tiles = 0, visibleGates = 0, buildings = 0, items = 0, dreamWalls = 0, dreamProps = 0;
        let built = 0, pending = false;
        if (layout) {
          gl!.uniform1f(backgroundMode,1);
          gl!.uniform3f(skyView,heading/(2*Math.PI),pitch,.060*Math.min(3,w/h));
          // Depth 1 is the clear value: draw it without depth writes.
          gl!.disable(gl!.DEPTH_TEST);
          bind(sky); gl!.drawArrays(gl!.TRIANGLES,0,6);
          gl!.enable(gl!.DEPTH_TEST);
          gl!.uniform1f(backgroundMode,0);
          draws++; vertices+=6;
        }
        const ax = Math.floor(position.x+.5), az = Math.floor(position.y+.5);
        // Chunks share the current finite Echo chart's small signed coordinates
        // (currently -128..255); these integers remain exact in float32.
        const missing = !terrain.sample(ax,az);
        // A single cheap, authorised structure silhouette (no invented tiles)
        // is visible beyond the existing local terrain stream during approach.
        const skylineVisible = !!layout && !missing && skylineCount > 0 &&
          position.x >= layout.x && position.x < layout.x+64 &&
          position.y >= layout.y && position.y < layout.y+64;
        gl!.uniform2f(clip,...clipDepth(skylineVisible ? 62 : cap.distance));
        gl!.uniform1f(far,cap.distance);
        if (skylineVisible) {
          gl!.uniform1f(skylineMode,1); gl!.uniform1f(far,62);
          bind(skyline); gl!.drawArrays(gl!.TRIANGLES,0,skylineCount);
          // Keep the coarse building in the background where detail streams
          // in. Clearing only depth avoids overlapping near-coplanar meshes.
          gl!.clear(gl!.DEPTH_BUFFER_BIT);
          draws++; vertices += skylineCount;
        }
        gl!.uniform1f(skylineMode,0); gl!.uniform1f(far,cap.distance);
        if (!missing) for (const chunk of chunks) {
          let mesh = meshes.get(chunk.key);
          if (!mesh) {
            if (built >= UPLOADS_PER_FRAME) { pending = true; continue; }
            if (meshes.size >= MAX_GPU_CHUNKS) {
              const stale = [...meshes.keys()].find(key => !wanted.has(key));
              if (stale === undefined) { pending = true; continue; }
              invalidate([stale]); evictions++;
            }
            const { geometry, ...counts } = buildChunk(terrain,chunk,world,gates,overlays.get(chunk.key) ?? [],dream,markers.get(chunk.key) ?? []);
            const buffer = gl!.createBuffer();
            if (!buffer) throw Error('Chunk allocation');
            mesh = {...counts, buffer, count:geometry.length/stride};
            meshes.set(chunk.key,mesh);
            gl!.bindBuffer(gl!.ARRAY_BUFFER,buffer);
            gl!.bufferData(gl!.ARRAY_BUFFER,geometry,gl!.STATIC_DRAW);
            built++; uploads++; meshBytes += geometry.byteLength;
          } else {
            // LRU order only: no reallocation when merely turning or moving.
            meshes.delete(chunk.key); meshes.set(chunk.key,mesh);
          }
          bind(mesh.buffer); gl!.drawArrays(gl!.TRIANGLES,0,mesh.count);
          draws++; vertices += mesh.count; tiles += mesh.tiles;
          visibleGates += mesh.visibleGates; buildings += mesh.buildings; items += mesh.items;
          dreamWalls += mesh.dreamWallCount; dreamProps += mesh.dreamMarkerCount;
        }
        if (!missing && lootVertices) {
          bind(loot); gl!.drawArrays(gl!.TRIANGLES,0,lootVertices);
          draws++; vertices += lootVertices;
        }
        if (!missing && actorVertices) {
          gl!.uniform1f(actorBatch,1);
          bind(actors); gl!.drawArrays(gl!.TRIANGLES,0,actorVertices);
          draws++; vertices += actorVertices;
        }
        const degrees = String(Math.round(pitch * 1800 / Math.PI) / 10);
        if (canvas.dataset.retroPitch !== degrees) canvas.dataset.retroPitch = degrees;
        mark('retroDraws',draws); mark('retroVertices',vertices); mark('retroTiles',tiles);
        mark('retroMeshes',meshes.size); mark('retroUploads',uploads);
        mark('retroMeshBytes',meshBytes); mark('retroEvictions',evictions);
        mark('retroGates',visibleGates); mark('retroBuildings',buildings); mark('retroItems',items);
        mark('retroTerrain',terrain.sample(ax,az)?.biome ?? (missing ? 'pending' : 'legacy'));
        mark('retroPending',Number(pending));
        mark('retroDreamWalls',dreamWalls); mark('retroDreamProps',dreamProps);
        mark('retroCastleSkyline', Number(skylineVisible));
        mark('retroRoyalSky',Number(!!layout)); mark('retroRoyalLodBytes',layout ? skylineCount*stride*4 : 0);
        if (combat || canvas.dataset.retroCombatEnemies !== undefined) {
          mark('retroCombatEnemies',drawnEnemies); mark('retroCombatLoot',Number(lootVertices>0));
          mark('retroCombatPhase',combat?.phase ?? '');
        }
        mark('retroFloor', Math.round((eyeHeight-.71)*100)/100);
        return { missing, pending };
      },
      destroy() { canvas.removeEventListener('webglcontextlost',onLoss); cleanup(); },
    };
  } catch (error) {
    cleanup();
    throw error;
  }
}
