import { combatWeapons, type CombatWeapon, type DreamCombatEvent, type DreamCombatState, type Point } from './protocol.ts';
import { combatAudio } from './combat-audio.ts';

type CombatOptions = {
  send: (packet: object) => boolean | void;
  confirmTraining?: () => boolean;
  swing: () => void;
  canFire?: () => boolean;
  facing?: () => 'up'|'down'|'left'|'right';
  changed: () => void;
};
type CombatAction = { label: string; run: () => void };

const feedback: Record<DreamCombatEvent, string> = {
  hit: 'Zásah!',
  kill: 'Zombík poražen.',
  miss: 'Mimo dosah. Přibliž se k zombíkovi.',
  hurt: 'Zombík tě zasáhl.',
  ko: 'Vracíš se k bráně, poražení zůstávají.',
  claim: 'Poklad získán!',
  equip: 'Zbraň připravena.', guard: 'Kryt!', parry: 'Vykryl jsi úder.',
  blocked: 'Strážce vykryl sek.', empty: 'Prázdný zásobník.',
  reload: 'Přebíjím…', loaded: 'Přebito.',
};

const maxHp = 6;
const weaponNames: Record<CombatWeapon,string> = {sword:'Královský meč',auto:'Samopal',photon:'Photon X'};

export function mountCombat(host: HTMLElement, options: CombatOptions) {
  const box = document.createElement('section');
  box.className = 'combat-hud';
  box.dataset.testid = 'combat-hud';
  box.setAttribute('aria-label', 'Boj v hradu');
  box.hidden = true;
  box.innerHTML = `
    <div class="combat-stats">
      <span class="combat-life">Životy <strong data-testid="combat-hp"></strong></span>
      <span><span data-testid="combat-enemy-label">Zombíci</span> <strong data-testid="combat-kills"></strong></span>
    </div>
    <div class="combat-toolbar" data-testid="combat-toolbar" hidden>
      <div role="group" aria-label="Volba zbraně">
        <button type="button" data-weapon="sword" aria-keyshortcuts="1">Meč</button>
        <button type="button" data-weapon="auto" aria-keyshortcuts="2">Samopal</button>
        <button type="button" data-weapon="photon" aria-keyshortcuts="3">Photon X</button>
        <button type="button" data-testid="combat-alt" aria-keyshortcuts="F">Kryt</button>
        <button type="button" data-testid="combat-audio" aria-pressed="false" aria-label="Ztlumit zvuk">♫</button>
      </div>
      <span data-testid="combat-loadout"></span>
    </div>
    <div class="combat-training" data-testid="combat-training-controls" hidden>
      <button type="button" data-testid="combat-training"></button>
    </div>
    <p class="combat-objective" data-testid="combat-objective"></p>
    <p class="combat-feedback" data-testid="combat-feedback" role="status" aria-atomic="true"></p>`;
  host.append(box);

  const hp = box.querySelector<HTMLElement>('[data-testid=combat-hp]')!;
  const kills = box.querySelector<HTMLElement>('[data-testid=combat-kills]')!;
  const objective = box.querySelector<HTMLElement>('[data-testid=combat-objective]')!;
  const status = box.querySelector<HTMLElement>('[data-testid=combat-feedback]')!;
  const trainingControls=box.querySelector<HTMLElement>('[data-testid=combat-training-controls]')!;
  const training=box.querySelector<HTMLButtonElement>('[data-testid=combat-training]')!;
  const toolbar=box.querySelector<HTMLElement>('[data-testid=combat-toolbar]')!;
  const loadout=box.querySelector<HTMLElement>('[data-testid=combat-loadout]')!;
  const enemyLabel=box.querySelector<HTMLElement>('[data-testid=combat-enemy-label]')!;
  const alt=box.querySelector<HTMLButtonElement>('[data-testid=combat-alt]')!;
  const mute=box.querySelector<HTMLButtonElement>('[data-testid=combat-audio]')!;
  const choices=combatWeapons.map(weapon=>box.querySelector<HTMLButtonElement>(`[data-weapon=${weapon}]`)!);
  const audio=combatAudio();
  let fireTimer: ReturnType<typeof setInterval> | undefined;
  let state: DreamCombatState | undefined;
  let player: Point | undefined;
  let lastEvent: string | undefined;

  function setText(node: HTMLElement, value: string) {
    if (node.textContent !== value) node.textContent = value;
  }

  function stopFire() {
    clearInterval(fireTimer);
    fireTimer=undefined;
  }
  function equip(weapon: CombatWeapon) {
    if (!state?.loadout || state.phase!=='fight') return false;
    audio.unlock(); stopFire(); options.send({type:'dream_equip',weapon}); return true;
  }
  function secondary() {
    if (!state?.loadout || state.phase!=='fight' || state.loadout.weapon==='photon') return false;
    audio.unlock(); options.send({type:state.loadout.weapon==='sword'?'dream_guard':'dream_reload'});
    return true;
  }
  choices.forEach((button,id)=>button.addEventListener('click',()=>equip(combatWeapons[id])));
  alt.addEventListener('click',secondary);
  mute.addEventListener('click',()=>{
    const muted=audio.toggle();
    mute.setAttribute('aria-pressed',String(muted));
    mute.setAttribute('aria-label',muted?'Zapnout zvuk':'Ztlumit zvuk');
  });

  function useTraining() {
    if (!state?.training) return false;
    if (state.training==='active') {
      stopFire();
      return options.send({type:'dream_training_stop'})!==false;
    }
    if (!options.confirmTraining?.()) return false;
    return options.send({type:'dream_training_start',confirmed:true})!==false;
  }
  training.addEventListener('click',useTraining);

  function canClaim() {
    return state?.phase === 'treasure' && !!player &&
      Math.abs(player.x - state.chest.x) + Math.abs(player.y - state.chest.y) <= 1;
  }

  function nearby(): CombatAction | undefined {
    if (state?.phase === 'fight') return {
      label: state.loadout && state.loadout.weapon!=='sword' ? 'Střelba' : 'Útok',
      run() {
        if (state?.phase !== 'fight') return;
        if (state.loadout) {
          audio.unlock();
          if (state.loadout.reloading) return;
          const facing=state.loadout.weapon==='sword'?undefined:options.facing?.();
          options.send({type:'dream_strike',...(facing ? {facing} : {})});
        } else {
          options.swing();
          options.send({ type: 'dream_strike' });
        }
      },
    };
    if (canClaim()) return {
      label: 'Poklad',
      run() {
        if (canClaim()) options.send({ type: 'dream_claim' });
      },
    };
  }

  return {
    nearby, stopFire, useTraining,
    startFire() {
      if (state?.phase!=='fight' || state.loadout?.weapon!=='auto' || options.canFire?.()===false) return false;
      if (fireTimer===undefined) {
        nearby()?.run();
        fireTimer=setInterval(()=>{
          if (state?.phase!=='fight' || state.loadout?.weapon!=='auto' || !state.loadout.ammo || options.canFire?.()===false) stopFire();
          else nearby()?.run();
        },350);
      }
      return true;
    },
    key(code: string) {
      if (/^Digit[123]$/.test(code)) return equip(combatWeapons[Number(code.at(-1))-1]);
      return code==='KeyF' && secondary();
    },
    position(next?: Point) {
      const wasNear = canClaim();
      player = next;
      if (canClaim() !== wasNear) options.changed();
    },
    apply(next?: DreamCombatState) {
      const previousPhase = state?.phase, previousWeapon=state?.loadout?.weapon;
      const wasNear = canClaim();
      const lastTraining=state?.training;
      state = next;
      trainingControls.hidden=!next?.training;
      if (next?.training) setText(training,next.training==='active'?'Ukončit trénink':
        next.training==='complete'?'Znovu bojovat':'Tréninková aréna');
      if (lastTraining!==next?.training && !(lastTraining==='active' && next?.training==='complete')) {
        lastEvent=undefined;
        setText(status,'');
        delete box.dataset.event;
      }
      box.hidden = !next;
      toolbar.hidden = !next?.loadout || next.phase!=='fight';
      if (next?.phase!=='fight' || next.loadout?.weapon!=='auto' || !next.loadout.ammo) stopFire();
      if (!next) {
        lastEvent = undefined;
        setText(status, '');
        delete box.dataset.event;
      } else {
        box.dataset.phase = next.phase;
        if (next.training) box.dataset.training=next.training;
        else delete box.dataset.training;
        setText(hp, `${next.hp}/${maxHp}`);
        setText(kills, `${next.kills}/${next.total}`);
        const kit=next.loadout;
        setText(enemyLabel, kit?'Strážci':'Zombíci');
        if (kit) {
          choices.forEach((button,id)=>button.setAttribute('aria-pressed',String(combatWeapons[id]===kit.weapon)));
          alt.hidden=kit.weapon==='photon'; alt.disabled=kit.reloading || (kit.weapon==='auto' && (!kit.reserve || kit.ammo===12));
          setText(alt,kit.weapon==='sword'?'Kryt':kit.reloading?'Přebíjím…':'Přebít');
          setText(loadout,kit.weapon==='auto'?`${kit.ammo}/12 · rezerva ${kit.reserve}`:weaponNames[kit.weapon]);
        }
        setText(objective,next.training==='active'?'Trénink: poraz deset strážců. Bez odměny.':
          next.training==='ready'?'Relikvii máš. Trénink je volitelný.':
          next.phase === 'fight' ? (kit?'Poraz deset hradních strážců.':'Poraz v hradu 10 zombíků.') :
          next.phase === 'treasure' ? 'Najdi truhlu ve věži.' : (next.message || 'Poklad získán!'));
        const signature = next.event ? `${next.seq ?? next.kills}:${next.event}` : undefined;
        if (signature !== undefined && signature !== lastEvent) {
          lastEvent = signature;
          box.dataset.event = next.event!;
          const event=next.event!;
          const attack=['hit','kill','miss','blocked'].includes(event);
          if (kit && attack) { options.swing(); audio.play(event==='blocked'?'clank':kit.weapon); }
          if (kit && event==='parry') audio.play('clank');
          if (kit && (event==='reload'||event==='loaded')) audio.play('reload');
          const message = kit && event==='kill' ? 'Strážce poražen.' :
            kit && event==='miss' ? 'Mimo. Namiř na strážce.' :
            kit && event==='hurt' ? 'Strážce tě zasáhl.' :
            next.training==='active' && event==='ko' ? 'Stráž se obnovila. Pokračuješ na místě.' : feedback[event];
          // Repeated strikes with the same result are still discrete events.
          status.replaceChildren(document.createTextNode(message));
        }
      }
      if (state?.phase !== previousPhase || state?.loadout?.weapon !== previousWeapon || canClaim() !== wasNear) options.changed();
    },
  };
}
