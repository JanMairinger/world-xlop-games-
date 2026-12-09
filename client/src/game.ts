import Phaser from 'phaser';
import { paintGateway, paintLandmark, paintSprite, paintTerrain, paintWorld, spriteKinds, type SpriteKind } from './art';
import { mapBounds, type Player, type Point, type Region, type World } from './protocol';

type Lore = 'sign' | 'mayor';
type Actor = { actor: Phaser.GameObjects.Container; sprite: Phaser.GameObjects.Image; label: Phaser.GameObjects.Text; gridX: number; gridY: number };
export type Board = { setPlayers(players: Player[], selfId: string): void; follow(id: string): void; setRegion(region: Region): void; removeRegion(id: string): void; destroy(): void };

export function makeBoard(parent: HTMLElement, world: World, showLore: (item: Lore) => void): Board {
  const size = world.tileSize;
  const villageWidth = world.width * size, villageHeight = world.height * size;
  const limits = mapBounds(world);
  const mapWidth = limits.width * size, mapHeight = limits.height * size;
  const minX = limits.minX * size, minY = limits.minY * size;
  const regions = new Map<string, Region>();
  const centerTile = (pt: Point) => ({ x: (pt.x + .5) * size, y: (pt.y + .5) * size });
  let players: Player[] = [], selfId = '', following = '';
  class GemmaScene extends Phaser.Scene {
    private rendered = new Map<string, Actor>();
    private terrain = new Map<string, Phaser.GameObjects.Image>();
    private own?: Actor;
    private ready = false;
    private tiny = false;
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
      if (world.gateways?.length) {
        const texture = this.textures.createCanvas('frontier-gate', size, size);
        if (texture) {
          paintGateway(texture.getContext(), size, 0, 0);
          texture.refresh();
          for (const gate of world.gateways) {
            const pos = centerTile(gate);
            this.add.image(pos.x, pos.y, 'frontier-gate').setDepth(1)
              .setRotation(Math.atan2(gate.dy, gate.dx));
          }
        }
      }
      this.marker(world.sign, 'sign', '1B?', '#ffd88f');
      this.scriptedMayor = this.marker(world.mayor, 'mayor', 'Gemma · pověst', '#e3c9ff');
      this.cameras.main.setBackgroundColor('#141a2a').setRoundPixels(true);
      this.scale.on(Phaser.Scale.Events.RESIZE, this.onResize, this);
      this.events.once(Phaser.Scenes.Events.SHUTDOWN, () => {
        this.scale.off(Phaser.Scale.Events.RESIZE, this.onResize, this);
        this.rendered.clear();
        this.terrain.clear();
        this.own = undefined;
        this.ready = false;
      });
      this.ready = true;
      for (const region of regions.values()) this.drawRegion(region);
      this.onResize();
      this.refreshActors();
    }

    removeRegion(id: string) {
      this.terrain.get(id)?.destroy();
      this.terrain.delete(id);
      if (this.ready && this.textures.exists('region-' + id)) this.textures.remove('region-' + id);
    }

    drawRegion(region: Region) {
      if (!this.ready || this.terrain.has(region.id)) return;
      const key = 'region-' + region.id;
      const texture = this.textures.createCanvas(key, region.width * size, region.height * size);
      if (!texture) return;
      paintTerrain(texture.getContext(), region, size, region, region.biome);
      const landmark = region.landmark;
      if (landmark) paintLandmark(texture.getContext(), size, landmark.x - region.x, landmark.y - region.y, landmark.kind);
      const gate = world.gateway;
      if (gate && gate.x >= region.x && gate.x < region.x + region.width &&
          gate.y >= region.y && gate.y < region.y + region.height)
        paintGateway(texture.getContext(), size, gate.x - region.x, gate.y - region.y);
      texture.refresh();
      this.terrain.set(region.id, this.add.image(region.x * size, region.y * size, key).setOrigin(0));
    }

    private marker(at: Point, key: Lore, label: string, color: string) {
      const pos = centerTile(at);
      const sprite = this.add.image(pos.x, pos.y, key).setDepth(2)
        .setDisplaySize(size, size).setInteractive({ useHandCursor: true });
      sprite.on('pointerdown', () => showLore(key));
      const tag = this.add.text(pos.x, pos.y - size * .5, label, {
        fontFamily: 'monospace', fontSize: '9px', fontStyle: 'bold',
        color, backgroundColor: '#222134', padding: { x: 2, y: 1 }
      }).setDepth(3).setOrigin(.5, 1).setInteractive({ useHandCursor: true });
      tag.on('pointerdown', () => showLore(key));
      return [sprite, tag];
    }

    private onResize() {
      const { width, height } = this.scale.gameSize;
      const fit = Math.min(width / (villageWidth + 18), height / (villageHeight + 18));
      this.tiny = width < 640;
      const zoom = (this.tiny || following) ? Math.max(fit, Math.min(1.38, width / (size * 8))) : Math.max(.45, fit);
      this.cameras.main.setZoom(zoom);
      this.update();
    }

    update() {
      const camera = this.cameras.main;
      const target = (following && this.rendered.get(following)) || ((this.tiny || world.genesis) && this.own);
      let x = villageWidth / 2, y = villageHeight / 2;
      if (target) {
        const halfWidth = camera.width / camera.zoomX / 2, halfHeight = camera.height / camera.zoomY / 2;
        x = halfWidth < mapWidth / 2 ? Phaser.Math.Clamp(target.actor.x, minX + halfWidth, minX + mapWidth - halfWidth) : minX + mapWidth / 2;
        if (halfHeight < mapHeight / 2) y = Phaser.Math.Clamp(target.actor.y, minY + halfHeight, minY + mapHeight - halfHeight);
      }
      camera.centerOn(x, y);
      const screenX = String(Math.round(x)), screenY = String(Math.round(y));
      if (parent.dataset.cameraX !== screenX) parent.dataset.cameraX = screenX;
      if (parent.dataset.cameraY !== screenY) parent.dataset.cameraY = screenY;
    }

    refreshCamera() { if (this.ready) this.onResize(); }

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
          this.rendered.set(player.id, info);
        } else {
          info.label.setText(label);
          if (info.sprite.texture.key !== texture) info.sprite.setTexture(texture);
          if (info.gridX !== player.x || info.gridY !== player.y) {
            this.tweens.killTweensOf(info.actor);
            this.tweens.add({ targets: info.actor, ...pos, duration: 96, ease: 'Linear' });
            info.gridX = player.x; info.gridY = player.y;
            info.actor.setDepth((mine ? 10000 : 10) + player.y - limits.minY);
          }
        }
        if (mine) this.own = info;
      }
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
      game.scale.resize(width, height);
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
    },
    removeRegion(id) { regions.delete(id); scene.removeRegion(id); },
    destroy() { observer.disconnect(); game.destroy(true); }
  };
}
