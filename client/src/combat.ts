import type { DreamCombatEvent, DreamCombatState, Point } from './protocol';

type CombatOptions = {
  send: (packet: object) => void;
  swing: () => void;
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
};

const maxHp = 6;

export function mountCombat(host: HTMLElement, options: CombatOptions) {
  const box = document.createElement('section');
  box.className = 'combat-hud';
  box.dataset.testid = 'combat-hud';
  box.setAttribute('aria-label', 'Boj v hradu');
  box.hidden = true;
  box.innerHTML = `
    <div class="combat-stats">
      <span class="combat-life">Životy <strong data-testid="combat-hp"></strong></span>
      <span>Zombíci <strong data-testid="combat-kills"></strong></span>
    </div>
    <p class="combat-objective" data-testid="combat-objective"></p>
    <p class="combat-feedback" data-testid="combat-feedback" role="status" aria-atomic="true"></p>`;
  host.append(box);

  const hp = box.querySelector<HTMLElement>('[data-testid=combat-hp]')!;
  const kills = box.querySelector<HTMLElement>('[data-testid=combat-kills]')!;
  const objective = box.querySelector<HTMLElement>('[data-testid=combat-objective]')!;
  const status = box.querySelector<HTMLElement>('[data-testid=combat-feedback]')!;
  let state: DreamCombatState | undefined;
  let player: Point | undefined;
  let lastEvent: string | undefined;

  function setText(node: HTMLElement, value: string) {
    if (node.textContent !== value) node.textContent = value;
  }

  function canClaim() {
    return state?.phase === 'treasure' && !!player &&
      Math.abs(player.x - state.chest.x) + Math.abs(player.y - state.chest.y) <= 1;
  }

  function nearby(): CombatAction | undefined {
    if (state?.phase === 'fight') return {
      label: 'Útok',
      run() {
        if (state?.phase !== 'fight') return;
        options.swing();
        options.send({ type: 'dream_strike' });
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
    nearby,
    position(next?: Point) {
      const wasNear = canClaim();
      player = next;
      if (canClaim() !== wasNear) options.changed();
    },
    apply(next?: DreamCombatState) {
      const previousPhase = state?.phase;
      const wasNear = canClaim();
      state = next;
      box.hidden = !next;
      if (!next) {
        lastEvent = undefined;
        setText(status, '');
        delete box.dataset.event;
      } else {
        box.dataset.phase = next.phase;
        setText(hp, `${next.hp}/${maxHp}`);
        setText(kills, `${next.kills}/${next.total}`);
        setText(objective, next.phase === 'fight' ? 'Poraz v hradu 10 zombíků.' :
          next.phase === 'treasure' ? 'Najdi truhlu ve věži.' : (next.message || 'Poklad získán!'));
        const signature = next.event ? `${next.seq ?? next.kills}:${next.event}` : undefined;
        if (signature !== undefined && signature !== lastEvent) {
          lastEvent = signature;
          box.dataset.event = next.event!;
          const message = feedback[next.event!];
          // Repeated strikes with the same result are still discrete events.
          status.replaceChildren(document.createTextNode(message));
        }
      }
      if (state?.phase !== previousPhase || canClaim() !== wasNear) options.changed();
    },
  };
}
