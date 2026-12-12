import { dreamMarkers, dreamWall, paintDreamIcon } from './dream-art';
import { gateArrow, nearbyGate, worldGates } from './gates';
import Phaser from 'phaser';
import { adjacent, cardinalStart, walkTravel } from './walk';
import { paintGateway, paintLandmark, paintSprite, paintTerrain, paintWorld, spriteKinds, type SpriteKind } from './art';
import { mapBounds, type Civilization, type DreamCombatState, type DreamState, type Player, type Point, type Region, type World } from './protocol';

type Lore = 'sign' | 'mayor';
type Actor = { actor: Phaser.GameObjects.Container; sprite: Phaser.GameObjects.Image; label: Phaser.GameObjects.Text; gridX: number; gridY: number };
export type Board = { setPlayers(players: Player[], selfId: string): void; follow(id: string): void; setRegion(region: Region): void; removeRegion(id: string): void; setCivilization(next?: Civilization): void; visible(active: boolean): void; setQuest(point?: Point): void; setDream(state?: DreamState): void; setCombat(state?: DreamCombatState): void; destroy(): void };

export function makeBoard(parent: HTMLElement, world: World, showLore: (item: Lore) => void): Board {
  const size = world.tileSize;
  const villageWidth = world.width * size, villageHeight = world.height * size;
  const limits = mapBounds(world);
  const mapWidth = limits.width * size, mapHeight = limits.height * size;
  const minX = limits.minX * size, minY = limits.minY * size;
  const regions = new Map<string, Region>();
  const gates = worldGates(world);
  const centerTile = (pt: Point) => ({ x: (pt.x + .5) * size, y: (pt.y + .5) * size });
  let players: Player[] = [], selfId = '', following = '';
  let civilization: Civilization | undefined, civicSignature = '';
  let questPoint: Point | undefined;
  let dream: DreamState | undefined, dreamSignature = '';
  let combat: DreamCombatState | undefined;
  class GemmaScene extends Phaser.Scene {
    private rendered = new Map<string, Actor>();
    private terrain = new Map<string, Phaser.GameObjects.Image>();
    private own?: Actor;
    private ownWalkAt = -Infinity;
    private ready = false;
    private tiny = false;
    private gateMarks = new Map<string, Phaser.GameObjects.Image>();
    private gateLabel?: Phaser.GameObjects.Text;
    private civic?: Phaser.GameObjects.Graphics;
    private dreamInk?: Phaser.GameObjects.Graphics;
    private combatInk?: Phaser.GameObjects.Graphics;
    private photon?: Phaser.GameObjects.Arc;
    private photonMotion?: Phaser.Tweens.Tween;
    private dreamParts: (Phaser.GameObjects.Image | Phaser.GameObjects.Text)[] = [];
    private questMark?: Phaser.GameObjects.Graphics;
    private scriptedMayor?: (Phaser.GameObjects.Image | Phaser.GameObjects.Text)[];

    constructor() { super({ key: 'gemma-village' }); }

    create() {
      const tiles = this.textures.createCanvas('gemma-map', villageWidth, villageHeight);
      if (!tiles) throw new Error('Nevytvořila se textura mapy.');
      paintWorld(tiles.getContext(), world);
      tiles.refresh();
      this.add.image(0, 0, 'gemma-map').setOrigin(0);
      for (const kind of spriteKinds) {
        const texture = this.textures.createCanvas(kind, 24, 24);
        if (!texture) throw new Error('Nevytvořila se textura postavy.');
        paintSprite(texture.getContext(), kind);
        texture.refresh();
      }
      for (const returning of [false, true]) {
        const texture = this.textures.createCanvas(returning ? 'gate-return' : 'gate-out', size, size);
        if (!texture) continue;
        paintGateway(texture.getContext(), size, returning);
        texture.refresh();
      }
      this.gateLabel = this.add.text(0, 0, '', { fontFamily: 'monospace', fontSize: '10px',
        fontStyle: 'bold', color: '#ffffff', backgroundColor: '#222134', padding: {x: 4, y: 2},
      }).setDepth(11000).setOrigin(.5, 0).setVisible(false);
      this.marker(world.sign, 'sign', '1B?', '#ffd88f');
      this.scriptedMayor = this.marker(world.mayor, 'mayor', 'Gemma · pověst', '#e3c9ff');
      this.cameras.main.setBackgroundColor('#141a2a').setRoundPixels(true);
      this.scale.on(Phaser.Scale.Events.RESIZE, this.onResize, this);
      this.events.once(Phaser.Scenes.Events.SHUTDOWN, () => {
        this.scale.off(Phaser.Scale.Events.RESIZE, this.onResize, this);
        this.rendered.clear();
        this.terrain.clear();
        this.gateMarks.clear();
        delete parent.dataset.gateMarkers;
        this.own = undefined;
        this.ready = false;
      });
      this.civic = this.add.graphics().setDepth(2);
      this.questMark = this.add.graphics().setDepth(5);
      this.dreamInk = this.add.graphics().setDepth(6);
      this.combatInk = this.add.graphics().setDepth(8);
      this.photon = this.add.circle(0,0,size*.14,0xbafcff).setDepth(9).setVisible(false);
      this.drawQuest();
      this.ready = true;
      this.drawCivilization();
      for (const region of regions.values()) this.drawRegion(region);
      this.drawDream();
      this.drawCombat();
      this.refreshGateMarks();
      this.onResize();
      this.refreshActors();
    }

    drawQuest() {
      const graphics = this.questMark;
      graphics?.clear();
      if (!graphics || !questPoint) return;
      graphics.lineStyle(2, 0xffd88f, .95).strokeRect(questPoint.x * size + 2, questPoint.y * size + 2, size - 4, size - 4);
    }

    clearPhoton() {
      this.photonMotion?.remove();
      this.photonMotion=undefined;
      this.photon?.setVisible(false);
    }

    firePhoton(path: readonly Point[]) {
      const first=path[0], last=path.at(-1), bolt=this.photon;
      if (!first || !last || !bolt || !this.game.loop.running) return;
      this.clearPhoton();
      const p=centerTile(first), q=centerTile(last);
      bolt.setPosition(p.x,p.y).setVisible(true).setAlpha(1);
      this.photonMotion=this.tweens.add({targets:bolt,x:q.x,y:q.y,alpha:.3,duration:190,
        onComplete:()=>{bolt.setVisible(false);this.photonMotion=undefined;}});
    }

    drawCombat() {
      const g=this.combatInk;
      g?.clear();
      if (!g || !combat) return;
      const paint=(x:number,y:number,color:number,l:number,t:number,w:number,h:number)=>
        g.fillStyle(color,1).fillRect((x+l)*size,(y+t)*size,w*size,h*size);
      for (const e of combat.enemies) {
        if (e.pose) {
          paint(e.x,e.y,0x26354f,.19,.57,.62,.22);
          paint(e.x,e.y,e.pose==='hit'?0xffaaa1:0x9caec6,.31,.43,.38,.31);
          paint(e.x,e.y,0xc0cddd,.31,.19,.38,.29);
          paint(e.x,e.y,0x202c44,.34,.29,.32,.08);
          paint(e.x,e.y,e.pose==='guard'?0xe2bc72:0xd9edff,e.pose==='guard'?.22:.72,.27,
            e.pose==='guard'?.49:.1,e.pose==='guard'?.10:.38);
          continue;
        }
        paint(e.x,e.y,0x2a2335,.19,.57,.62,.22);
        paint(e.x,e.y,0x745a5e,.31,.43,.38,.31);
        paint(e.x,e.y,0x94ae59,.31,.19,.38,.29);
        paint(e.x,e.y,0xe5f59c,.37,.31,.08,.07);
        paint(e.x,e.y,0xe5f59c,.55,.31,.08,.07);
      }
      const {x,y}=combat.chest;
      if(combat.phase!=='claimed' && !combat.training) {
        paint(x,y,0x4b2c29,.16,.34,.68,.39);
        paint(x,y,0xa46e43,.18,.27,.64,.19);
        paint(x,y,combat.phase==='treasure'?0xffdf83:0xb8a5ba,.43,.40,.15,.18);
      }
    }

    drawDream() {
      const g = this.dreamInk;
      if (!this.ready || !g) return;
      g.clear();
      for (const piece of this.dreamParts) piece.destroy();
      this.dreamParts.length = 0;
      if (!dream) { delete parent.dataset.dreamScene; return; }
      parent.dataset.dreamScene = dream.inside ? 'inside' : 'portal';
      if (dream.inside) for (const r of regions.values()) {
        if (dream.castle && r.heights) {
          for (let j=0;j<r.height;j++) {
            const row = r.heights[j], tiles = r.tiles[j];
            for (let i=0;i<r.width;) {
              const start=i, level = row[i++];
              if (level==='0' || tiles[start]==='#') continue;
              while (i<r.width && row[i]===level && tiles[i]!=='#') i++;
              g.fillStyle(0xd0b8d5,+level*.026).fillRect((r.x+start)*size,(r.y+j)*size,(i-start)*size,size);
            }
          }
        }
        const minX = Math.max(r.x,dream.area.x+16), maxX = Math.min(r.x+r.width,dream.area.x+48);
        const minY = Math.max(r.y,dream.area.y+10), maxY = Math.min(r.y+r.height,dream.area.y+39);
        for (let y=minY; y<maxY; y++) for (let x=minX; x<maxX; x++) {
          const wall = dreamWall(dream,x,y);
          if (!wall || r.tiles[y-r.y][x-r.x] !== '#') continue;
          const l=x*size, t=y*size;
          g.fillStyle(wall === 2 ? 0x9181ac : 0x5d5576,1).fillRect(l,t,size,size);
          g.lineStyle(Math.max(1,size*.08),0xb2a0cb,.9).strokeRect(l+1,t+1,size-2,size-2);
          g.fillStyle(0x30293e,1).fillRect(l+size*.12,t+size*.54,size*.76,size*.1);
        }
      }
      for (const marker of dreamMarkers(dream)) {
        const p = centerTile(marker);
        const known = (marker.x >= 0 && marker.x < world.width && marker.y >= 0 && marker.y < world.height) ||
          [...regions.values()].some(r => this.terrain.has(r.id) &&
            marker.x >= r.x && marker.y >= r.y && marker.x < r.x+r.width && marker.y < r.y+r.height);
        if (!known) continue;
        if (marker.kind === 'dream_closed' || marker.kind === 'dream_open') {
          const open = marker.kind === 'dream_open';
          g.lineStyle(size*.19,open ? 0x87ddae : 0xc892ff,1)
            .lineBetween(p.x-size*.48,p.y,p.x+size*.48,p.y);
          if (!open) for (const offset of [-.3,-.15,0,.15,.3]) {
            g.lineStyle(Math.max(1,size*.05),0xffcf91,1)
              .lineBetween(p.x+offset*size,p.y-size*.28,p.x+offset*size,p.y+size*.28);
          }
        } else {
          const icon = marker.kind === 'ghost' || marker.kind === 'fairy' || marker.kind === 'animal' ? marker.kind : 'spark';
          const key = 'dream-icon-' + icon;
          if (!this.textures.exists(key)) {
            const texture = this.textures.createCanvas(key,16,16);
            if (!texture) continue;
            paintDreamIcon(texture.getContext(),icon); texture.refresh();
          }
          this.dreamParts.push(this.add.image(p.x,p.y,key).setDepth(7).setDisplaySize(size*.83,size*.83));
          this.dreamParts.push(this.add.text(p.x,p.y-size*.55,marker.label,{
            fontFamily:'monospace',fontSize:'9px',color:'#fce5ff',backgroundColor:'#221c38',
            padding:{x:3,y:2},
          }).setOrigin(.5,1).setDepth(8));
        }
      }
    }

    removeRegion(id: string) {
      this.terrain.get(id)?.destroy();
      this.terrain.delete(id);
      if (this.ready && this.textures.exists('region-' + id)) this.textures.remove('region-' + id);
      this.refreshGateMarks();
    }

    drawRegion(region: Region) {
      if (!this.ready || this.terrain.has(region.id)) return;
      const key = 'region-' + region.id;
      const texture = this.textures.createCanvas(key, region.width * size, region.height * size);
      if (!texture) return;
      paintTerrain(texture.getContext(), region, size, region, region.biome);
      const landmark = region.landmark;
      if (landmark) paintLandmark(texture.getContext(), size, landmark.x - region.x, landmark.y - region.y, landmark.kind);
      texture.refresh();
      this.terrain.set(region.id, this.add.image(region.x * size, region.y * size, key).setOrigin(0));
      this.refreshGateMarks();
    }

    private refreshGateMarks() {
      if (!this.ready) return;
      const visible = new Set<string>();
      for (const gate of gates) {
        const onBase = gate.x >= 0 && gate.x < world.width && gate.y >= 0 && gate.y < world.height;
        if (!onBase && ![...regions.values()].some(r => this.terrain.has(r.id) &&
          gate.x >= r.x && gate.x < r.x + r.width && gate.y >= r.y && gate.y < r.y + r.height)) continue;
        const key = `${gate.x},${gate.y}:${gateArrow(gate)}`;
        const texture = gate.returning ? 'gate-return' : 'gate-out';
        if (!this.textures.exists(texture)) continue;
        visible.add(key);
        if (this.gateMarks.has(key)) continue;
        const pos = centerTile(gate);
        this.gateMarks.set(key, this.add.image(pos.x, pos.y, texture).setDepth(4)
          .setRotation(Math.atan2(gate.dy, gate.dx)));
      }
      for (const [key, marker] of this.gateMarks) {
        if (visible.has(key)) continue;
        marker.destroy();
        this.gateMarks.delete(key);
      }
      parent.dataset.gateMarkers = [...visible].join(' ');
      this.refreshGateLabel();
    }

    private refreshGateLabel() {
      const me = players.find(p => p.id === selfId);
      const gate = !following && nearbyGate(world, me);
      if (gate && this.gateLabel && this.gateMarks.has(`${gate.x},${gate.y}:${gateArrow(gate)}`)) {
        const pos = centerTile(gate);
        const label = `${gateArrow(gate)} ${gate.returning ? 'NÁVRAT' : 'BRÁNA'}`;
        if (this.gateLabel.text !== label) this.gateLabel.setText(label);
        this.gateLabel.setPosition(pos.x, pos.y + size * .5).setVisible(true);
      } else this.gateLabel?.setVisible(false);
    }

    drawCivilization() {
      const g = this.civic;
      if (!this.ready || !g) return;
      g.clear();
      if (!civilization) return;
      const pixel = size / 24;
      const draw = (at: Point, color: number, x: number, y: number, w: number, h: number, alpha = 1) =>
        g.fillStyle(color, alpha).fillRect((at.x * size) + x * pixel, (at.y * size) + y * pixel,
          w * pixel, h * pixel);
      for (const tile of civilization.settlement?.paths ?? []) {
        // Paths indicate the settlement plan without hiding the older terrain.
        draw(tile, 0xdbc29c, 1, 1, 22, 22, .21);
        draw(tile, 0xefdcb4, 6, 8, 4, 2, .47);
        draw(tile, 0xefdcb4, 15, 17, 3, 2, .47);
      }
      for (const tile of civilization.settlement?.buildings ?? []) {
        draw(tile, 0x211c2c, 2, 19, 20, 3, .7);
        switch (tile.kind) {
          case 'house':
            draw(tile, 0xbd905b, 5, 10, 14, 11);
            draw(tile, 0x71404f, 4, 7, 16, 5); draw(tile, 0xaa5662, 7, 4, 10, 5);
            draw(tile, 0x39283f, 10, 14, 4, 7); draw(tile, 0xffd697, 15, 13, 3, 3); break;
          case 'well':
            draw(tile, 0xb7b9cc, 5, 10, 14, 11); draw(tile, 0x625e7b, 7, 9, 10, 10);
            draw(tile, 0x6ab5cd, 9, 12, 6, 5); draw(tile, 0xc3ebee, 10, 12, 4, 1); break;
          case 'market':
            draw(tile, 0xb69460, 4, 9, 2, 12); draw(tile, 0xb69460, 18, 9, 2, 12);
            draw(tile, 0x9457a3, 3, 6, 18, 6); draw(tile, 0xecd995, 6, 6, 3, 6);
            draw(tile, 0xecd995, 13, 6, 3, 6); draw(tile, 0xa86f4a, 5, 16, 14, 3); break;
          case 'ruins':
            draw(tile, 0x817c98, 4, 8, 5, 12); draw(tile, 0x65617c, 15, 11, 5, 9);
            draw(tile, 0xc7bace, 5, 8, 3, 2); draw(tile, 0xa69ab3, 11, 17, 7, 3); break;
        }
      }
      const shades = { snow_bloom:0x9fe0fa, river_stone:0x9db0d1, sun_seed:0xffcc75 };
      for (const item of civilization.objects) {
        draw(item, 0x2a2335, 8, 16, 8, 2, .75);
        draw(item, shades[item.kind], 10, 10, 5, 5);
        draw(item, 0xfff3dd, 11, 9, 3, 2);
      }
    }

    private marker(at: Point, key: Lore, label: string, color: string) {
      const pos = centerTile(at);
      const sprite = this.add.image(pos.x, pos.y, key).setDepth(2)
        .setDisplaySize(size, size).setInteractive({ useHandCursor: true });
      const activate = (pointer: Phaser.Input.Pointer) => {
        // Phaser's input capture also observes events outside the canvas.
        // HUD buttons above the canvas must not open the thing beneath them.
        if (pointer.event?.target === this.game.canvas) showLore(key);
      };
      sprite.on('pointerdown', activate);
      const tag = this.add.text(pos.x, pos.y - size * .5, label, {
        fontFamily: 'monospace', fontSize: '9px', fontStyle: 'bold',
        color, backgroundColor: '#222134', padding: { x: 2, y: 1 }
      }).setDepth(3).setOrigin(.5, 1).setInteractive({ useHandCursor: true });
      tag.on('pointerdown', activate);
      return [sprite, tag];
    }

    private fullView = false;

    private onResize() {
      const { width, height } = this.scale.gameSize;
      const fit = Math.min(width / (villageWidth + 18), height / (villageHeight + 18));
      this.fullView = document.documentElement.hasAttribute('data-game-mode');
      this.tiny = width < 640;
      const zoom = this.fullView ? (width >= 1000 && height >= 540 ? 2 : 1) : (this.tiny || following) ? Math.max(fit, Math.min(1.38, width / (size * 8))) : Math.max(.45, fit);
      this.cameras.main.setZoom(zoom);
      this.update();
    }

    update() {
      const camera = this.cameras.main;
      const target = (following && this.rendered.get(following)) || ((this.fullView || this.tiny || world.genesis) && this.own);
      let x = villageWidth / 2, y = villageHeight / 2;
      if (target && this.fullView) {
        x = target.actor.x; y = target.actor.y;
      } else if (target) {
        const halfWidth = camera.width / camera.zoomX / 2, halfHeight = camera.height / camera.zoomY / 2;
        x = halfWidth < mapWidth / 2 ? Phaser.Math.Clamp(target.actor.x, minX + halfWidth, minX + mapWidth - halfWidth) : minX + mapWidth / 2;
        if (halfHeight < mapHeight / 2) y = Phaser.Math.Clamp(target.actor.y, minY + halfHeight, minY + mapHeight - halfHeight);
      }
      camera.centerOn(x, y);
      const screenX = String(Math.round(x)), screenY = String(Math.round(y));
      if (parent.dataset.cameraX !== screenX) parent.dataset.cameraX = screenX;
      if (parent.dataset.cameraY !== screenY) parent.dataset.cameraY = screenY;
    }

    refreshCamera() { if (this.ready) { this.onResize(); this.refreshGateLabel(); } }

    snapActors() {
      if (!this.ready) return;
      this.ownWalkAt = -Infinity;
      for (const info of this.rendered.values()) {
        this.tweens.killTweensOf(info.actor);
        const pos = centerTile({ x: info.gridX, y: info.gridY });
        info.actor.setPosition(pos.x, pos.y);
      }
      this.refreshCamera();
    }

    refreshActors() {
      if (!this.ready) return;
      for (const [id, info] of this.rendered) {
        if (!players.some(player => player.id === id)) {
          this.tweens.killTweensOf(info.actor);
          info.actor.destroy();
          this.rendered.delete(id);
        }
      }
      const liveMayor = players.some(p => p.kind === 'ai' && p.role === 'mayor' && p.life_state !== 'offline');
      for (const part of this.scriptedMayor ?? []) part.setVisible(!liveMayor);
      this.own = undefined;
      for (const player of players) {
        const mine = player.id === selfId;
        const pos = centerTile(player);
        const prefix = player.kind === 'ai' ? player.role === 'mayor' ? 'AI starostka · ' : 'AI · ' : player.kind === 'npc' ? 'NPC · ' : '';
        const label = prefix + [...player.nickname].slice(0, 15).join('') + ([...player.nickname].length > 15 ? '…' : '');
        const avatar = player.avatar === 'ember' || player.avatar === 'moss' || player.avatar === 'moon' ? player.avatar : undefined;
        const texture: SpriteKind = player.kind === 'ai' ? ('ai-' + (avatar ?? 'moon')) as SpriteKind
          : avatar ?? (mine ? 'you' : 'guest');
        let info = this.rendered.get(player.id);
        if (!info) {
          const sprite = this.add.image(0, 0, texture).setDisplaySize(size, size);
          const title = this.add.text(0, -size * .5, label, {
            fontFamily: 'monospace', fontSize: '9px', fontStyle: 'bold',
            color: player.kind === 'ai' ? '#80e7d8' : mine ? '#ffe4b2' : '#e8f7ff', backgroundColor: '#202338',
            padding: { x: 3, y: 1 }
          }).setOrigin(.5, 1);
          const actor = this.add.container(pos.x, pos.y, [sprite, title]);
          actor.setDepth((mine ? 10000 : 10) + player.y - limits.minY);
          info = { actor, sprite, label: title, gridX: player.x, gridY: player.y };
          if (mine) this.ownWalkAt = -Infinity;
          this.rendered.set(player.id, info);
        } else {
          info.label.setText(label);
          if (info.sprite.texture.key !== texture) info.sprite.setTexture(texture);
          if (info.gridX !== player.x || info.gridY !== player.y) {
            this.tweens.killTweensOf(info.actor);
            if (adjacent({ x: info.gridX, y: info.gridY }, player)) {
              const start = cardinalStart(info.actor, centerTile({ x: info.gridX, y: info.gridY }), pos);
              info.actor.setPosition(start.x, start.y);
              const now = performance.now();
              const duration = mine ? walkTravel(this.ownWalkAt, now) : 96;
              if (mine) this.ownWalkAt = now;
              this.tweens.add({ targets: info.actor, ...pos, duration, ease: 'Linear' });
            } else {
              // Teleports and gates are not traversable intermediate tiles.
              if (mine) this.ownWalkAt = -Infinity;
              info.actor.setPosition(pos.x, pos.y);
            }
            info.gridX = player.x; info.gridY = player.y;
            info.actor.setDepth((mine ? 10000 : 10) + player.y - limits.minY);
          }
        }
        if (mine) this.own = info;
      }
      this.refreshGateLabel();
    }
  }

  const scene = new GemmaScene();
  const game = new Phaser.Game({
    type: Phaser.CANVAS, parent, scene: [scene], backgroundColor: '#141a2a',
    width: Math.max(1, parent.clientWidth), height: Math.max(1, parent.clientHeight),
    // Canvas size follows the container, never the other way round.
    canvasStyle: 'position:absolute;inset:0;display:block;',
    scale: { mode: Phaser.Scale.RESIZE },
    antialias: false, pixelArt: true, roundPixels: true,
    audio: { noAudio: true },
    banner: false
  });
  const observer = new ResizeObserver(() => {
    const { clientWidth: width, clientHeight: height } = parent;
    if (width > 0 && height > 0 && (width !== game.scale.width || height !== game.scale.height)) {
      game.scale.setParentSize(width, height);
    }
  });
  observer.observe(parent);
  return {
    setPlayers(next, id) { players = next; selfId = id; scene.refreshActors(); },
    follow(id) { following = id; scene.refreshCamera(); },
    setRegion(region) {
      const current = regions.get(region.id);
      if (current && current.x === region.x && current.y === region.y &&
          current.width === region.width && current.height === region.height && current.biome === region.biome &&
          current.landmark?.kind === region.landmark?.kind && current.landmark?.x === region.landmark?.x &&
          current.landmark?.y === region.landmark?.y &&
          current.tiles.every((row, i) => row === region.tiles[i])) return;
      if (current) scene.removeRegion(current.id);
      regions.set(region.id, region);
      scene.drawRegion(region);
      if (dream?.inside) scene.drawDream();
    },
    removeRegion(id) { regions.delete(id); scene.removeRegion(id); if (dream) scene.drawDream(); },
    setCivilization(next) {
      const signature = JSON.stringify([next?.settlement, next?.objects]);
      if (signature === civicSignature) return;
      civicSignature = signature;
      civilization = next;
      scene.drawCivilization();
    },
    setQuest(point) { questPoint = point; scene.drawQuest(); },
    setCombat(next) {
      if (!next) scene.clearPhoton();
      else if (next.trail?.length && next.seq!==combat?.seq) scene.firePhoton(next.trail);
      combat=next; scene.drawCombat();
    },
    setDream(next) {
      const signature = JSON.stringify([next?.area,next?.castle,dreamMarkers(next)]);
      if (signature === dreamSignature) return;
      dreamSignature = signature; dream = next; scene.drawDream();
    },
    visible(active) {
      if (!game.isBooted) return;
      game.input.enabled = active;
      if (active) { scene.snapActors(); game.loop.wake(); }
      else { scene.clearPhoton(); game.loop.sleep(); }
    },
    destroy() {
      observer.disconnect();
      // Phaser processes destroy from its next frame.
      if (game.isBooted && !game.loop.running) game.loop.wake();
      game.destroy(true);
    }
  };
}
