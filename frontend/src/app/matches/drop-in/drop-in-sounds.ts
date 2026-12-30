// Drop in's sounds: short synthesised tones, so there is no audio file to fetch.
import { SoundKind } from './drop-in-game';

/** From this pitch to that one in Hz, over so many seconds, as this wave. */
const TONES: Readonly<Record<SoundKind, readonly [number, number, number, OscillatorType]>> = {
  shot: [1500, 260, 0.11, 'sawtooth'],
  down: [520, 90, 0.45, 'square'],
  steps: [95, 60, 0.05, 'triangle'],
  resupply: [440, 880, 0.16, 'sine'],
  missile: [180, 1200, 0.5, 'sawtooth'],
  base: [660, 990, 0.4, 'triangle'],
  hurt: [240, 60, 0.3, 'sawtooth'],
  hit: [900, 1800, 0.09, 'square'],
  dry: [200, 180, 0.04, 'square'],
};
const VOLUME = 0.12;

export class DropInSounds {
  private audio: AudioContext | null = null;

  /** Call from a click: a browser lets a page make sound only after one. */
  unlock(): void {
    if (this.audio || typeof AudioContext === 'undefined') return;
    this.audio = new AudioContext();
  }

  play(kind: SoundKind, loudness: number, pan: number): void {
    const { audio } = this;
    if (!audio || loudness <= 0.01) return;
    const [from, to, seconds, wave] = TONES[kind];
    const now = audio.currentTime;
    const tone = audio.createOscillator();
    const volume = audio.createGain();
    const side = audio.createStereoPanner();
    tone.type = wave;
    tone.frequency.setValueAtTime(from, now);
    tone.frequency.exponentialRampToValueAtTime(to, now + seconds);
    volume.gain.setValueAtTime(loudness * VOLUME, now);
    volume.gain.exponentialRampToValueAtTime(0.0001, now + seconds);
    side.pan.value = pan;
    tone.connect(volume).connect(side).connect(audio.destination);
    tone.start();
    tone.stop(now + seconds);
  }

  close(): void {
    void this.audio?.close();
    this.audio = null;
  }
}
