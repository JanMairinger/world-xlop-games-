import Phaser from 'phaser';
import { paintSprite, paintWorld, spriteKinds, type SpriteKind } from './art';
import type { Player, Point, World } from './protocol';

type Lore = 'sign' | 'mayor';
type Actor = { actor: Phaser.GameObjects.Container; sprite: Phaser.GameObjects.Image; label: Phaser.GameObjects.Text; gridX: number; gridY: number };
export type Board = { setPlayers(players: Player[], selfId: string): void; destroy(): void };

export function makeBoard(parent: HTMLElement, world: World, showLore: (item: Lore) => void): Board {
  const size = world.tileSize;
  const mapWidth = world.width * size, mapHeight = world.height * size;
  const centerTile = (pt: Point) => ({ x: (pt.x + .5) * size, y: (pt.y + .5) * size });
  let players: Player[] = [], selfId = '';
  class GemmaScene extends Phaser.Scene {
    private rendered = new Map<string, Actor>();
    private own?: Actor;
    private ready = false;
    private tiny = false;

    constructor() { super({ key: 'gemma-village' }); }

    create() {
      const tiles = this.textures.createCanvas('gemma-map', mapWidth, mapHeight);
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
      this.marker(world.sign, 'sign', '1B?', '#ffd88f');
      this.marker(world.mayor, 'mayor', 'Gemma · NPC', '#e3c9ff');
      this.cameras.main.setBackgroundColor('#141a2a').setRoundPixels(true);
      this.scale.on(Phaser.Scale.Events.RESIZE, this.onResize, this);
      this.events.once(Phaser.Scenes.Events.SHUTDOWN, () => {
        this.scale.off(Phaser.Scale.Events.RESIZE, this.onResize, this);
        this.rendered.clear();
        this.own = undefined;
        this.ready = false;
      });
      this.ready = true;
      this.onResize();
      this.refreshActors();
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
    }

    private onResize() {
      const { width, height } = this.scale.gameSize;
      const fit = Math.min(width / (mapWidth + 18), height / (mapHeight + 18));
      this.tiny = width < 640;
      const zoom = this.tiny ? Math.max(fit, Math.min(1.38, width / (size * 8))) : Math.max(.45, fit);
      this.cameras.main.setZoom(zoom);
      this.update();
    }

    update() {
      const camera = this.cameras.main;
      if (!this.own || !this.tiny) {
        camera.centerOn(mapWidth / 2, mapHeight / 2);
        return;
      }
      const halfWidth = camera.width / camera.zoomX / 2;
      const halfHeight = camera.height / camera.zoomY / 2;
      const { x, y } = this.own.actor;
      camera.centerOn(
        halfWidth >= mapWidth / 2 ? mapWidth / 2 : Phaser.Math.Clamp(x, halfWidth, mapWidth - halfWidth),
        halfHeight >= mapHeight / 2 ? mapHeight / 2 : Phaser.Math.Clamp(y, halfHeight, mapHeight - halfHeight)
      );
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
      this.own = undefined;
      for (const player of players) {
        const mine = player.id === selfId;
        const pos = centerTile(player);
        const prefix = player.kind === 'ai' ? 'AI · ' : player.kind === 'npc' ? 'NPC · ' : '';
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
          actor.setDepth((mine ? 10000 : 10) + player.y);
          info = { actor, sprite, label: title, gridX: player.x, gridY: player.y };
          this.rendered.set(player.id, info);
        } else {
          info.label.setText(label);
          if (info.sprite.texture.key !== texture) info.sprite.setTexture(texture);
          if (info.gridX !== player.x || info.gridY !== player.y) {
            this.tweens.killTweensOf(info.actor);
            this.tweens.add({ targets: info.actor, ...pos, duration: 96, ease: 'Linear' });
            info.gridX = player.x; info.gridY = player.y;
            info.actor.setDepth((mine ? 10000 : 10) + player.y);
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
    destroy() { observer.disconnect(); game.destroy(true); }
  };
}
