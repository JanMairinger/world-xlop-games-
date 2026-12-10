import type { Biome, LandmarkKind, Point, World } from './protocol';

type Context = CanvasRenderingContext2D;

function rect(c: Context, color: string, x: number, y: number, w: number, h: number) {
  c.fillStyle = color;
  c.fillRect(x, y, w, h);
}

function tile(c: Context, type: string, x: number, y: number, tileAt: (x: number, y: number) => string | undefined) {
  const n = (x * 53 + y * 31 + x * y * 17) >>> 0;
  const near = (dx: number, dy: number) => tileAt(x + dx, y + dy);
  rect(c, ['#253c3d', '#263e40', '#283e3d', '#294341'][n % 4], 0, 0, 24, 24);
  for (let i = 0; i < 4; i++) {
    const gx = (n * (i + 11) + 9) % 21, gy = (n * (i + 7) + 7) % 21;
    rect(c, i % 2 ? '#365651' : '#1f343f', gx, gy, 2, 1);
    if (i % 2) rect(c, '#385c53', gx + 1, gy - 1, 1, 1);
  }
  if (n % 8 === 0 && type === '.') {
    const colors = ['#d3b2fb', '#f4cc8c', '#9ddcb4'];
    rect(c, '#46685a', 14, 14, 1, 4);
    rect(c, colors[n % 3], 13, 13, 3, 2);
    rect(c, '#fff0d6', 14, 13, 1, 1);
  }
  if (type === '#') {
    rect(c, '#1a2435', 0, 0, 24, 24);
    rect(c, '#273242', 1, 4, 22, 17);
    rect(c, '#374458', 4, 3, 15, 5);
    rect(c, '#46536a', 6, 3, 9, 2);
    rect(c, '#202a3d', 4, 15, 13, 8);
    rect(c, '#333e54', 7, 12, 14, 6);
    if (n % 3 === 0) rect(c, '#5e5878', 11, 12, 4, 1);
  }
  if (type === '=') {
    rect(c, '#635449', 0, 0, 24, 24);
    rect(c, ['#76634f', '#776650', '#715c4c'][n % 3], 1, 1, 23, 23);
    if (near(0, -1) !== '=') rect(c, '#927a5c', 0, 0, 24, 2);
    if (near(0, 1) !== '=') rect(c, '#4d4942', 0, 22, 24, 2);
    if (near(-1, 0) !== '=') rect(c, '#89765a', 0, 0, 2, 24);
    if (near(1, 0) !== '=') rect(c, '#4d4942', 22, 0, 2, 24);
    for (let i = 0; i < 6; i++) {
      const px = (n * (13 + i) + 5) % 20 + 2;
      const py = (n * (17 - i) + i * 3) % 20 + 2;
      rect(c, i % 2 ? '#8a755e' : '#665347', px, py, i % 3 + 1, 1);
    }
  }
  if (type === '~') {
    rect(c, '#204050', 0, 0, 24, 24);
    rect(c, ['#245a68', '#265e6b', '#28616d'][n % 3], 1, 1, 23, 23);
    if (near(0, -1) !== '~') rect(c, '#457c77', 0, 0, 24, 2);
    if (near(0, 1) !== '~') rect(c, '#438177', 0, 22, 24, 2);
    if (near(-1, 0) !== '~') rect(c, '#498074', 0, 0, 2, 24);
    if (near(1, 0) !== '~') rect(c, '#39756f', 22, 0, 2, 24);
    rect(c, '#397c83', n % 15, (n + 11) % 20 + 1, 8, 1);
    rect(c, '#326d7b', (n + 9) % 16, (n + 9) % 19, 5, 1);
    if (n % 4 === 0) {
      rect(c, '#539c96', (n + 6) % 18, (n + 11) % 20, 2, 1);
      rect(c, '#4f927a', 12, 17, 7, 2); rect(c, '#75a690', 14, 16, 3, 1);
    }
  }
  if (type === 'T') {
    const top = n % 3 === 0 ? '#486e66' : '#397467', high = n % 3 === 0 ? '#62867e' : '#56927d';
    rect(c, '#192c37', 4, 19, 18, 4);
    rect(c, '#514f50', 10, 15, 5, 8);
    rect(c, '#8a715e', 11, 18, 2, 4);
    for (const [tx, ty, tw, th] of [[11, 1, 3, 3], [9, 4, 7, 3], [7, 7, 11, 3], [5, 10, 15, 4], [3, 14, 19, 5]]) {
      rect(c, '#234a50', tx + 1, ty + 1, tw + 1, th);
      rect(c, top, tx, ty, tw, th);
      rect(c, high, tx, ty, Math.ceil(tw / 2), 1);
    }
    rect(c, '#263f48', 7, 15, 10, 2);
  }
}

type TerrainPalette = readonly [string, string, string, string, string, string, string];
const biomes: Record<Biome, TerrainPalette> = {
  forest: ['#244c40','#38634d','#79af72','#183b38','#61946f','#244b61','#8f9a77'],
  meadow: ['#637e4c','#7a9358','#e3c88a','#385644','#6e9962','#2f6d79','#a1a279'],
  mountain: ['#53646a','#66787b','#c4b391','#414957','#959e9f','#335970','#b0aaa3'],
  wetland: ['#3d6251','#547664','#b0c386','#264847','#8cb277','#276176','#94a286'],
  desert: ['#a77a4b','#b88b55','#e4c383','#794b3a','#b37e55','#298287','#e0a764'],
  snow: ['#9bb5c3','#bdcfd5','#eafffd','#536c82','#d7edf0','#507b9a','#d7e2e4'],
  mystic: ['#5b4577','#6d598d','#e3a8ee','#332d55','#bf84d3','#344f8a','#c39de9'],
};
function evolutionTile(c: Context, type: string, x: number, y: number, biome: Biome) {
  const [ground, shade, sparkle, dark, vegetation, water, rock] = biomes[biome];
  const n = (x * 53 + y * 31 + x * y * 17) >>> 0;
  rect(c, n % 5 === 0 ? shade : ground, 0, 0, 24, 24);
  if (type === '~') {
    rect(c, water, 0, 0, 24, 24);
    rect(c, shade, n % 14, n % 19 + 3, 5, 1);
    rect(c, sparkle, (n + 7) % 17, (n + 5) % 19 + 1, 3, 1);
  } else if (type === '=') {
    rect(c, shade, 0, 0, 24, 24);
    for (let i=0; i<5; i++)
      rect(c, i % 2 ? rock : ground, (n+i*9)%21, (n+i*17)%22, 3, 1);
  } else if (type === '#') {
    rect(c, dark, 2, 13, 20, 9);
    rect(c, dark, 6, 8, 13, 13);
    rect(c, rock, 9, 3, 6, 7);
    rect(c, rock, 6, 8, 5, 7);
    rect(c, shade, 13, 10, 4, 8);
    rect(c, sparkle, 10, 4, 3, 3);
  } else if (type === 'T') {
    rect(c, dark, 10, 6, 4, 15);
    if (biome === 'desert') {
      rect(c, dark, 5, 7, 4, 9); rect(c, dark, 14, 8, 5, 5);
      rect(c, vegetation, 11, 5, 2, 13); rect(c, sparkle, 12, 4, 2, 2);
    } else {
      for (let j = 0;j<4;j++) {
        rect(c, dark, 10-j*2, 3+j*3, 5+j*4, 4);
        rect(c, vegetation, 10-j*2, 3+j*3, Math.min(7, 4+j), 2);
      }
      if (biome === 'mystic' || biome === 'snow') rect(c, sparkle, 11, 2, 3, 2);
    }
  } else {
    for (let i=0; i<3; i++)
      rect(c, i % 2 ? shade : dark, (n*(i+5)+6)%21, (n*(i+9)+11)%22, 2, 1);
    if (n % 11 === 0) rect(c, sparkle, 13, 8, 2, 2);
  }
}

export function paintLandmark(c: Context, size: number, x: number, y: number, kind: LandmarkKind) {
  c.save();
  c.translate(x * size, y * size); c.scale(size / 24, size / 24);
  if (kind === 'spring' || kind === 'oasis') {
    rect(c, '#70baa7', 5, 8, 14, 12); rect(c, '#296a80', 7, 9, 10, 9);
    rect(c, '#95dbd4', 9, 10, 6, 2); rect(c, '#e1f4dd', 10, 8, 2, 4);
  } else if (kind === 'grove') {
    rect(c, '#254447', 5, 12, 14, 7); rect(c, '#93bb77', 7, 7, 10, 9);
    rect(c, '#d4d699', 9, 6, 5, 3); rect(c, '#4b6552', 10, 15, 3, 5);
  } else if (kind === 'peak') {
    rect(c, '#3c415a', 5, 15, 15, 5); rect(c, '#7787a7', 8, 10, 9, 8);
    rect(c, '#eaede1', 10, 5, 5, 7);
  } else {
    rect(c, '#3a3654', 6, 16, 13, 5); rect(c, '#9482aa', 8, 5, 9, 12);
    rect(c, '#dfc6e8', 10, 7, 2, 6); rect(c, '#654b84', 14, 9, 3, 7);
  }
  c.restore();
}

export function paintGateway(c: Context, size: number, returning: boolean) {
  c.save();
  c.scale(size / 24, size / 24);
  const rim = returning ? '#ffdb91' : '#ddbbff';
  // Squared outline leaves the terrain edge visible; the pixel arrow is
  // painted facing east and rotated to the server's actual movement edge.
  rect(c, '#211c32', 1, 1, 22, 22);
  rect(c, rim, 2, 2, 20, 20);
  rect(c, returning ? '#453526' : '#46365e', 4, 4, 16, 16);
  rect(c, '#151625', 7, 9, 10, 6);
  rect(c, rim, 6, 11, 12, 2);
  rect(c, rim, 13, 7, 2, 2);
  rect(c, rim, 15, 9, 2, 2);
  rect(c, rim, 15, 13, 2, 2);
  rect(c, rim, 13, 15, 2, 2);
  c.restore();
}

export function paintTerrain(
  c: Context, world: Pick<World, 'tiles' | 'width' | 'height'>, size: number, origin: Point = { x: 0, y: 0 }, biome?: Biome,
) {
  const tileAt = (x: number, y: number) => world.tiles[y - origin.y]?.[x - origin.x];
  for (let y = 0; y < world.height; y++) {
    for (let x = 0; x < world.width; x++) {
      c.save();
      c.translate(x * size, y * size);
      c.scale(size / 24, size / 24);
      if (biome) evolutionTile(c, world.tiles[y]?.[x] ?? '#', origin.x + x, origin.y + y, biome);
      else tile(c, world.tiles[y]?.[x] ?? '#', origin.x + x, origin.y + y, tileAt);
      c.restore();
    }
  }
}

export function paintWorld(c: Context, world: World) {
  const size = world.tileSize;
  paintTerrain(c, world, size);
  c.save();
  c.translate(world.spawn.x * size, world.spawn.y * size);
  c.scale(size / 24, size / 24);
  rect(c, '#8b766b', 5, 6, 14, 12);
  rect(c, '#aba1b2', 7, 4, 10, 16);
  rect(c, '#524967', 3, 8, 18, 8);
  rect(c, '#655983', 6, 6, 12, 12);
  rect(c, '#a08be2', 8, 8, 8, 8);
  rect(c, '#d6beff', 10, 10, 4, 4);
  rect(c, '#ffefd4', 11, 11, 2, 2);
  c.restore();
}

export const spriteKinds = ['you', 'guest', 'mayor', 'sign', 'ember', 'moss', 'moon', 'ai-ember', 'ai-moss', 'ai-moon'] as const;
export type SpriteKind = typeof spriteKinds[number];

export function paintSprite(c: Context, kind: SpriteKind) {
  if (kind === 'sign') {
    rect(c, '#182932', 3, 18, 16, 3);
    rect(c, '#3a2932', 9, 7, 5, 13);
    rect(c, '#ca9361', 10, 9, 2, 10);
    rect(c, '#3a2932', 2, 3, 19, 11);
    rect(c, '#dba971', 3, 4, 17, 8);
    rect(c, '#96634d', 4, 10, 15, 2);
    rect(c, '#4c343b', 6, 6, 11, 1);
    rect(c, '#4c343b', 7, 8, 8, 1);
    return;
  }
  const palette = kind.endsWith('ember') || kind === 'you' ? ['#f0b765', '#fbd89b', '#9a6249']
    : kind.endsWith('moss') ? ['#83c796', '#b8f1ba', '#4b796c']
    : kind === 'mayor' || kind.endsWith('moon') ? ['#a981e1', '#ddbcff', '#624c91']
    : ['#7cbbdd', '#abe2f7', '#425989'];
  const [main, light, dark] = palette;
  if (kind.startsWith('ai-')) {
    rect(c, '#192934', 4, 21, 16, 3);
    rect(c, dark, 11, 3, 2, 4);
    rect(c, '#80e7d8', 10, 1, 4, 2);
    rect(c, '#252534', 5, 6, 14, 14);
    rect(c, main, 6, 7, 12, 12);
    rect(c, light, 7, 8, 10, 2);
    rect(c, '#162836', 7, 11, 10, 5);
    rect(c, '#80e7d8', 8, 12, 2, 2);
    rect(c, '#80e7d8', 14, 12, 2, 2);
    rect(c, dark, 4, 17, 3, 3);
    rect(c, dark, 17, 17, 3, 3);
    rect(c, light, 7, 20, 3, 2);
    rect(c, light, 14, 20, 3, 2);
    return;
  }
  rect(c, '#192934', 4, 21, 16, 3);
  rect(c, '#252534', 7, 6, 10, 14);
  rect(c, '#272635', 7, 20, 10, 3);
  rect(c, dark, 6, 14, 12, 6);
  rect(c, main, 8, 13, 8, 8);
  rect(c, light, 8, 14, 2, 5);
  rect(c, '#efbc9a', 7, 8, 10, 6);
  rect(c, '#ffd4ad', 8, 7, 8, 5);
  rect(c, '#3b3544', 9, 10, 1, 2);
  rect(c, '#3b3544', 14, 10, 1, 2);
  if (kind === 'mayor') {
    rect(c, dark, 5, 5, 14, 3);
    rect(c, main, 8, 3, 8, 3);
    rect(c, light, 10, 1, 4, 3);
    rect(c, '#ffce80', 11, 3, 2, 2);
  } else {
    rect(c, dark, 6, 4, 12, 4);
    rect(c, main, 7, 3, 10, 4);
    rect(c, light, 8, 4, 4, 1);
    rect(c, dark, 15, 7, 4, 2);
  }
}
