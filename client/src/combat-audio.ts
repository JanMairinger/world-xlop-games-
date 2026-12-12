import type { CombatWeapon } from './protocol';

/** Tiny synthesized arcade effects. One shared graph, no downloads or idle work. */
export function combatAudio() {
  let audio: AudioContext | undefined;
  let muted = false;
  return {
    toggle() { muted = !muted; return muted; },
    unlock() {
      if (muted || !globalThis.AudioContext) return;
      try {
        audio ??= new AudioContext();
        if (audio.state === 'suspended') void audio.resume().catch(() => {});
      } catch { /* Audio is optional. */ }
    },
    play(variant: CombatWeapon | 'clank' | 'reload') {
      if (muted || audio?.state !== 'running') return;
      const voice=audio.createOscillator(), gain=audio.createGain(), now=audio.currentTime;
      const [start,end,length] = variant==='photon' ? [900,180,.21] :
        variant==='auto' ? [120,40,.09] : variant==='reload' ? [260,105,.10] :
          variant==='clank' ? [440,135,.13] : [210,65,.14];
      voice.type=variant==='photon'?'sine':variant==='auto'?'sawtooth':'triangle';
      voice.frequency.setValueAtTime(start,now);
      voice.frequency.exponentialRampToValueAtTime(end,now+length);
      gain.gain.setValueAtTime(.035,now);
      gain.gain.exponentialRampToValueAtTime(.001,now+length);
      voice.connect(gain); gain.connect(audio.destination);
      voice.onended=()=>{voice.disconnect();gain.disconnect();};
      voice.start(now); voice.stop(now+length);
    },
  };
}
