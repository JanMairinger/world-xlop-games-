import type { Point, QuestStage } from './protocol';

const POND = { x: 8, y: 15 };
const instructions = [
  '01 / 03 · Přečti vzkaz na ceduli uprostřed vesnice.',
  '02 / 03 · Na východním břehu rybníka najdi stopu dávného průzkumníka.',
  '03 / 03 · Vrať se k ceduli a zapiš svůj objev.',
  '03 / 03 · Získáváš odznak Průzkumník Echa!',
];
const actions = ['Přečíst vzkaz', 'Prozkoumat stopu', 'Zapsat objev'];

export function mountExplorer(send: (message: object) => boolean, marker: (p?: Point) => void,
    focusWorld: () => void, refreshAction: () => void) {
  function find<T extends HTMLElement>(id: string) {
    return document.querySelector<T>('[data-testid=' + id + ']')!;
  }
  const panel = find('quest-panel'), open = find<HTMLButtonElement>('open-explorer');
  const fullscreen = find<HTMLButtonElement>('mode-quest');
  const task = find('quest-task'), direction = find('quest-direction'), scope = find('quest-scope');
  const interact = find<HTMLButtonElement>('quest-interact');
  let stage: QuestStage | undefined, me: Point | undefined, sign: Point | undefined;
  let shown = false, online = false, guest = false;
  let renderedMarker = '';
  function target() {
    return stage === 3 || stage === undefined ? undefined : stage === 1 ? POND : sign;
  }
  function nearby() {
    const point = target();
    if (!shown || !online || !point || !me || Math.abs(me.x-point.x) + Math.abs(me.y-point.y) > 1) return;
    return { label: actions[stage!], run: () => { send({ type: 'quest_step' }); focusWorld(); } };
  }
  function setText(el: HTMLElement, value: string) {
    if (el.textContent !== value) el.textContent = value;
  }
  function update() {
    const supported = online && stage !== undefined;
    panel.hidden = !supported || !shown;
    open.hidden = fullscreen.hidden = !supported;
    open.setAttribute('aria-expanded', String(!panel.hidden));
    fullscreen.setAttribute('aria-expanded', String(!panel.hidden));
    const point = panel.hidden ? undefined : target();
    const key = point ? point.x + ',' + point.y : '';
    if (key !== renderedMarker) { renderedMarker = key; marker(point); }
    if (!panel.hidden) {
      const current = stage!;
      setText(task, instructions[current]);
      setText(scope, guest ? 'Host: dočasný postup v této relaci.' : 'Postup i odznak se ukládají do profilu.');
      interact.hidden = current === 3;
      interact.disabled = !nearby();
      setText(interact, actions[current] ?? '');
      if (!point || !me || nearby()) setText(direction, '');
      else {
        const dx = point.x - me.x, dy = point.y - me.y;
        const arrow = [dx < 0 ? '← západ' : dx > 0 ? 'východ →' : '',
          dy < 0 ? '↑ sever' : dy > 0 ? '↓ jih' : ''].filter(Boolean).join(' · ');
        setText(direction, arrow + ' · X ' + point.x + ' / Y ' + point.y);
      }
    }
    refreshAction();
  }
  open.addEventListener('click', () => { shown = !shown; update(); focusWorld(); });
  find('quest-close').addEventListener('click', () => { shown = false; update(); focusWorld(); });
  interact.addEventListener('click', () => nearby()?.run());
  return {
    nearby,
    position(p?: Point) { me = p; update(); },
    status(on: boolean) { online = on; update(); },
    connect(value: QuestStage | undefined, asGuest: boolean, signPosition: Point) {
      stage = value; guest = asGuest; sign = signPosition;
      renderedMarker = 'reset';
      update();
    },
    progress(value: QuestStage) { stage = value; update(); },
    reset() { stage = undefined; me = sign = undefined; shown = false; update(); },
  };
}
