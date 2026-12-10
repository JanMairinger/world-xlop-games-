import { paintGateway, paintSprite, type SpriteKind } from './art';
import { worldGates } from './gates';
import type { Player, Point, World } from './protocol';
import { bufferSize, clipDepth, inVillage, pitchBasis, settings, type Quality } from './retro-model';

const atlasSize = 128, cell = 32, stride = 6;
const textureNames = ['grass', 'path', 'water', 'stone', 'timber', 'roof', 'tree', 'gate',
  'guest', 'mayor', 'sign', 'ember', 'moss', 'moon', 'ai-ember', 'ai-moon', 'ai-moss'] as const;
// 8 atlas columns × 4 rows, including spare cells. WebGL 1 power-of-two.
const atlasWidth = 256;
type Texture = typeof textureNames[number];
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
varying mediump vec2 v_uv;
varying mediump float v_light;
varying mediump float v_distance;
void main() {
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
}
`;
const fragment = `
precision mediump float;
uniform sampler2D u_texture;
uniform vec3 u_fog;
uniform mediump float u_far;
varying mediump vec2 v_uv;
varying mediump float v_light;
varying mediump float v_distance;
void main() {
  vec4 texel = texture2D(u_texture, v_uv);
  if (texel.a < 0.5) discard;
  float fog = clamp((v_distance - 3.0) / (u_far - 2.0), 0.0, 1.0);
  gl_FragColor = vec4(mix(texel.rgb * v_light, u_fog, fog * fog), 1.0);
}
`;

function atlasCanvas() {
  const sheet = document.createElement('canvas');
  sheet.width = atlasWidth; sheet.height = atlasSize;
  const g = sheet.getContext('2d')!;
  const themes = {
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
      if (name === 'grass') pixel(sparkle, 22, 9, 2, 1);
    } else if (name === 'tree') {
      pixel('#392d35', 14, 17, 5, 15); pixel('#836951', 14, 22, 2, 10);
      for (let i = 0; i < 6; i++) {
        const start = 13 - i * 2, width = 6 + i * 4;
        pixel('#234e46', start, 1 + i * 4, width, 7);
        pixel('#507d63', start + 1, 1 + i * 4, width - 3, 3);
        pixel('#6b9375', start + 2, 2 + i * 4, Math.ceil(width / 2), 1);
      }
    } else if (name === 'gate') {
      g.translate(0, 32); g.rotate(-Math.PI / 2);
      paintGateway(g, 32, false);
    } else {
      painter.clearRect(0, 0, 24, 24);
      paintSprite(painter, name as SpriteKind);
      g.drawImage(sprite, 0, 0, 32, 32);
    }
    g.restore();
  });
  return sheet;
}

const uv = new Map(textureNames.map((name, i) => {
  const x = i % 8 * cell, y = Math.floor(i / 8) * cell, edge = .5;
  return [name, [(x + edge) / atlasWidth, (y + edge) / atlasSize,
    (x + cell - edge) / atlasWidth, (y + cell - edge) / atlasSize] as const];
}));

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
function actorSprite(w: Writer, x: number, z: number, size: number, name: Texture) {
  const [u0, v0, u1, v1] = uv.get(name)!;
  const bottom: P = [x, 0, z], top: P = [x, size, z], half = size / 2;
  point(w, bottom, u0, v1, -half); point(w, bottom, u1, v1, half); point(w, top, u1, v0, half);
  point(w, bottom, u0, v1, -half); point(w, top, u1, v0, half); point(w, top, u0, v0, -half);
}

function buildVillage(world: World) {
  const w: Writer = { data: [], offset: 0 };
  const rooms = new Set(['9:0','18:0','23:0','29:6','29:15','0:6','0:15']);
  const gates = worldGates(world).filter(g => !g.returning && inVillage(world, g));
  const open = new Set(gates.map(g => `${g.x}:${g.y}`));
  for (let z = 0; z < world.height; z++) {
    for (let x = 0; x < world.width; x++) {
      const tile = world.tiles[z][x], code = `${x}:${z}`;
      const ground = tile === '=' ? 'path' : tile === '~' ? 'water' : 'grass';
      const floor = tile === '~' ? -.11 : 0;
      quad(w, [x,floor,z+1],[x+1,floor,z+1],[x+1,floor,z],[x,floor,z],ground,
        .86 + (x * 53 + z * 31 + x * z * 17) % 4 * .04);
      if (tile === '#' && !open.has(code)) {
        const isHut = rooms.has(code);
        box(w, x+.5, z+.5, 1, 1, isHut ? 1.37 : 1.04, isHut ? 'timber' : 'stone');
        // Original decorative guardhouses on already-impassable wall tiles.
        if (isHut) {
          const a = x-.07, b = x+1.07, n = z-.06, s = z+1.06, h = 1.3, ridge = 1.82;
          quad(w, [a,h,n],[b,h,n],[b,ridge,z+.5],[a,ridge,z+.5],'roof',.78);
          quad(w, [a,ridge,z+.5],[b,ridge,z+.5],[b,h,s],[a,h,s],'roof',1);
          quad(w, [a,h,s],[a,h,n],[a,ridge,z+.5],[a,ridge,z+.5],'timber',.83);
          quad(w, [b,h,n],[b,h,s],[b,ridge,z+.5],[b,ridge,z+.5],'timber',.68);
        }
      } else if (tile === 'T') {
        const h = 1.49 + ((x * 29 + z * 17) % 5) * .12;
        billboard(w, x+.5, z+.5, 1, 0, 1.12, h, 'tree');
        billboard(w, x+.5, z+.5, 0, 1, 1.12, h, 'tree');
      }
    }
  }
  billboard(w, world.sign.x+.5, world.sign.y+.5, 1, 0, .68, .68, 'sign');
  billboard(w, world.sign.x+.5, world.sign.y+.5, 0, 1, .68, .68, 'sign');
  for (const gate of gates) {
    const x = gate.x+.5, z = gate.y+.5, rx = -gate.dy, rz = gate.dx;
    for (const side of [-.42,.42]) box(w, x + rx * side,z + rz * side,.13,.13,1.58,'roof');
    billboard(w, x, z, rx, rz, .46, .45, 'gate', 1.28);
  }
  return new Float32Array(w.data);
}

export type RetroRenderer = ReturnType<typeof makeRetroRenderer>;

export function makeRetroRenderer(parent: HTMLElement, world: World, onLoss: () => void) {
  const canvas = document.createElement('canvas');
  canvas.className = 'retro-canvas';
  canvas.dataset.testid = 'retro-canvas';
  canvas.setAttribute('aria-label', '3D pohled na Gemma Village');
  const gl = canvas.getContext('webgl', { alpha: false, antialias: false, depth: true,
    powerPreference: 'low-power', preserveDrawingBuffer: false });
  if (!gl) throw new Error('WebGL unavailable');

  const shaders: WebGLShader[] = [], buffers: WebGLBuffer[] = [];
  let program: WebGLProgram | null = null, sheet: WebGLTexture | null = null, disposed = false;
  function cleanup() {
    if (disposed) return;
    disposed = true;
    for (const buffer of buffers) gl!.deleteBuffer(buffer);
    for (const shader of shaders) gl!.deleteShader(shader);
    gl!.deleteProgram(program); gl!.deleteTexture(sheet);
    gl!.getExtension('WEBGL_lose_context')?.loseContext();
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
    gl.uniform3f(gl.getUniformLocation(program, 'u_fog'), .17,.17,.25);
    const pos = gl.getAttribLocation(program, 'a_pos'), tex = gl.getAttribLocation(program, 'a_uv');
    const dim = gl.getAttribLocation(program, 'a_light');
    for (const a of [pos, tex, dim]) gl.enableVertexAttribArray(a);
    const map = buffer(), actors = buffer();
    const geometry = buildVillage(world);
    gl.bindBuffer(gl.ARRAY_BUFFER, map);
    gl.bufferData(gl.ARRAY_BUFFER, geometry, gl.STATIC_DRAW);
    const dynamic = new Float32Array(6 * stride * (settings.normal.actors + 1));
    const dst = { data: dynamic, offset: 0 };
    gl.bindBuffer(gl.ARRAY_BUFFER, actors);
    gl.bufferData(gl.ARRAY_BUFFER, dynamic.byteLength, gl.DYNAMIC_DRAW);
    const staticVertices = geometry.length / stride;
    let width = 0, height = 0, actorVertices = 0;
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
    return {
      canvas,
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
        if (previousPlayers !== players || previousQuality !== quality ||
            previousX !== Math.round(position.x) || previousY !== Math.round(position.y)) {
          previousPlayers = players; previousQuality = quality;
          previousX = Math.round(position.x); previousY = Math.round(position.y);
          dst.offset = 0;
          const local = players.filter(p => p.id !== self && inVillage(world, p) &&
            (p.x-position.x) ** 2 + (p.y-position.y) ** 2 <= cap.distance ** 2)
            .sort((a,b) => ((a.x-position.x)**2+(a.y-position.y)**2) - ((b.x-position.x)**2+(b.y-position.y)**2));
          if (!local.some(p => p.kind === 'ai' && p.role === 'mayor' && p.life_state !== 'offline')) {
            actorSprite(dst,world.mayor.x+.5,world.mayor.y+.5,.94,'mayor');
          }
          for (let i=0; i<Math.min(cap.actors,local.length); i++) {
            const p = local[i];
            const avatar = p.avatar === 'ember' || p.avatar === 'moss' || p.avatar === 'moon' ? p.avatar : undefined;
            const kind = p.kind === 'ai' ? 'ai-' + (avatar ?? 'moon') : (avatar ?? 'guest');
            actorSprite(dst,p.x+.5,p.y+.5,.92,kind as Texture);
          }
          actorVertices = dst.offset / stride;
          gl!.bindBuffer(gl!.ARRAY_BUFFER, actors);
          gl!.bufferSubData(gl!.ARRAY_BUFFER, 0, dynamic.subarray(0,dst.offset));
          canvas.dataset.retroActors = String(Math.min(cap.actors,local.length));
        }
        gl!.uniform3f(eye,position.x+.5,.71,position.y+.5);
        gl!.uniform2f(angle,Math.sin(heading),Math.cos(heading));
        gl!.uniform2f(vertical,...pitchBasis(pitch));
        gl!.clear(gl!.COLOR_BUFFER_BIT | gl!.DEPTH_BUFFER_BIT);
        gl!.uniform1f(actorBatch,0);
        bind(map); gl!.drawArrays(gl!.TRIANGLES,0,staticVertices);
        if (actorVertices) {
          gl!.uniform1f(actorBatch,1);
          bind(actors); gl!.drawArrays(gl!.TRIANGLES,0,actorVertices);
        }
        const degrees = String(Math.round(pitch * 1800 / Math.PI) / 10);
        if (canvas.dataset.retroPitch !== degrees) canvas.dataset.retroPitch = degrees;
        canvas.dataset.retroDraws = actorVertices ? '2' : '1';
        canvas.dataset.retroVertices = String(staticVertices + actorVertices);
      },
      destroy() { canvas.removeEventListener('webglcontextlost',onLoss); cleanup(); },
    };
  } catch (error) {
    cleanup();
    throw error;
  }
}
