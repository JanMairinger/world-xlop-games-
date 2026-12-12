import test from 'node:test';
import assert from 'node:assert/strict';
import { mountCombat } from '../src/combat.ts';

class Element {
  dataset = {};
  nodes = new Map();
  children = [];
  textContent = '';
  updates = 0;
  setAttribute() {}
  addEventListener() {}
  append(node) { this.children.push(node); }
  querySelector(selector) {
    if (!this.nodes.has(selector)) this.nodes.set(selector, new Element());
    return this.nodes.get(selector);
  }
  replaceChildren(text) { this.textContent = text; this.updates++; }
}

function setup(t,confirmTraining) {
  globalThis.document = {
    createElement: () => new Element(),
    createTextNode: (text) => text,
  };
  t.after(() => { delete globalThis.document; });
  const host = new Element(), sent = [];
  let changes = 0, swings = 0;
  const hud = mountCombat(host, {
    send: packet => { sent.push(packet); },
    confirmTraining,
    swing: () => { swings++; },
    changed: () => { changes++; },
  });
  const box = host.children[0];
  const contents = name => box.querySelector(`[data-testid=combat-${name}]`);
  return { hud, box, sent, contents, swings: () => swings, changes: () => changes };
}

const start = {
  type: 'dream_combat', phase: 'fight', hp: 6, kills: 0, total: 10,
  enemies: [], chest: { x: 7, y: -2 }, seq: 0,
};

test('HUD follows authoritative HP/kills and announces each fresh combat result once', t => {
  const {hud, box, sent, contents, swings, changes} = setup(t);
  assert.equal(box.hidden, true);
  assert.equal(changes(), 0);
  hud.apply(start);
  assert.equal(box.hidden, false);
  assert.equal(contents('hp').textContent, '6/6');
  assert.equal(contents('kills').textContent, '0/10');
  hud.nearby().run();
  assert.deepEqual(sent, [{ type: 'dream_strike' }]);
  assert.equal(swings(), 1);
  assert.equal(contents('kills').textContent, '0/10');

  const hit = {...start, hp: 4, kills: 2, event: 'ko', seq: 3};
  hud.apply(hit);
  assert.equal(contents('hp').textContent, '4/6');
  assert.equal(contents('kills').textContent, '2/10');
  assert.match(contents('feedback').textContent, /k bráně.*poražení zůstávají/);
  hud.apply({...hit, enemies: [{id: 4, x: 0, y: 1, hp: 2}]});
  assert.equal(contents('feedback').updates, 1);
  assert.equal(changes(), 1);
  hud.apply({...hit, seq: 4});
  assert.equal(contents('feedback').updates, 2);
});

test('Chest is actionable only at orthogonal reach and claimed HUD releases Action', t => {
  const {hud, box, sent, contents} = setup(t);
  hud.apply({...start, phase: 'treasure', kills: 10});
  assert.equal(hud.nearby(), undefined);
  hud.position({x: 8, y: -1});
  assert.equal(hud.nearby(), undefined);
  hud.position({x: 7, y: -1});
  assert.equal(hud.nearby().label, 'Poklad');
  const stale = hud.nearby();
  hud.position({x: 0, y: 0});
  stale.run();
  assert.deepEqual(sent, []);
  hud.position({x: 6, y: -2});
  hud.nearby().run();
  assert.deepEqual(sent, [{ type: 'dream_claim' }]);
  hud.apply({...start, phase: 'claimed', kills: 10, event: 'claim', seq: 7});
  assert.equal(contents('objective').textContent, 'Poklad získán!');
  assert.equal(hud.nearby(), undefined);
  hud.apply(undefined);
  assert.equal(box.hidden, true);
  assert.equal(contents('feedback').textContent, '');
});

test('engine loadout switches by key, key F is contextual and accepted hits drive animation', t => {
  const {hud, sent, contents, swings} = setup(t);
  const loadout = {weapon:'sword',ammo:12,reserve:72,reloading:false,guarding:false};
  hud.apply({...start,loadout});
  assert.equal(hud.key('Digit2'),true);
  assert.equal(hud.key('KeyF'),true);
  assert.deepEqual(sent,[{type:'dream_equip',weapon:'auto'},{type:'dream_guard'}]);
  hud.apply({...start,loadout:{...loadout,weapon:'auto',ammo:8},event:'equip',seq:1});
  assert.equal(hud.key('KeyF'),true);
  assert.deepEqual(sent.at(-1),{type:'dream_reload'});
  assert.equal(contents('loadout').textContent,'8/12 · rezerva 72');
  hud.apply({...start,loadout:{...loadout,weapon:'auto',ammo:7},event:'hit',seq:2});
  assert.equal(swings(),1);
  hud.apply({...start,loadout:{...loadout,weapon:'auto',ammo:7},event:'hit',seq:2});
  assert.equal(swings(),1);
});

test('training is optional, requires confirmation, and does not offer treasure', t => {
  let confirmed=false;
  const {hud, sent, contents} = setup(t,()=>confirmed);
  const loadout = {weapon:'sword',ammo:12,reserve:72,reloading:false,guarding:false};
  hud.apply({...start,loadout});
  assert.equal(hud.useTraining(),false);
  hud.apply({...start,loadout,phase:'claimed',kills:10,training:'ready'});
  assert.equal(hud.useTraining(),false);
  assert.deepEqual(sent,[]);
  confirmed=true;
  assert.equal(hud.useTraining(),true);
  assert.deepEqual(sent,[{type:'dream_training_start',confirmed:true}]);
  hud.apply({...start,loadout,training:'active'});
  assert.match(contents('objective').textContent,/Bez odměny/);
  assert.equal(hud.useTraining(),true);
  assert.deepEqual(sent.at(-1),{type:'dream_training_stop'});
  hud.apply({...start,loadout,phase:'claimed',kills:10,training:'complete',message:'Trénink dokončen.'});
  hud.position(start.chest);
  assert.equal(hud.nearby(),undefined);
  assert.match(contents('objective').textContent,/Trénink dokončen/);
});
