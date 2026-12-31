// Drop in's sounds: the pack and arena sounds of fps-sm5, Andrew's laser tag shooter, made by its
// `tools/audio/generate.py` (pack style B) and saved as MP3 in `public/sounds/drop-in/`.
import { SoundKind } from './drop-in-game';

const FOLDER = 'sounds/drop-in';
/** Each sound's files, one picked at random, and how loud it is. */
const SOUNDS: Readonly<Record<SoundKind, { files: readonly string[]; volume: number }>> = {
  shot: { files: ['shot'], volume: 0.35 },
  tag: { files: ['tag'], volume: 0.75 },
  shield: { files: ['shield'], volume: 0.7 },
  blocked: { files: ['blocked'], volume: 0.4 },
  dry: { files: ['dry'], volume: 0.6 },
  aim: { files: ['aim'], volume: 0.3 },
  hurt: { files: ['hurt'], volume: 0.7 },
  down: { files: ['down'], volume: 0.5 },
  up: { files: ['up'], volume: 0.6 },
  steps: { files: ['steps1', 'steps2', 'steps3'], volume: 0.35 },
  resupply: { files: ['resupply'], volume: 0.5 },
  special: { files: ['special'], volume: 0.6 },
  locked: { files: ['locked'], volume: 0.5 },
  missile: { files: ['missile'], volume: 0.6 },
  basehit: { files: ['basehit'], volume: 0.6 },
  base: { files: ['base'], volume: 0.6 },
  fuse: { files: ['fuse'], volume: 0.35 },
  nuke: { files: ['nuke'], volume: 1 },
  cancel: { files: ['cancel'], volume: 0.5 },
};

export class DropInSounds {
  private audio: AudioContext | null = null;
  private readonly buffers = new Map<string, AudioBuffer>();
  private fuse: AudioBufferSourceNode | null = null;

  /** `load` fetches one sound file; a page with no server of its own hands them over itself. */
  constructor(
    private readonly load: (name: string) => Promise<ArrayBuffer> = (name) =>
      fetch(`${FOLDER}/${name}.mp3`).then((r) => r.arrayBuffer()),
  ) {}

  /** Call from a click: a browser lets a page make sound only after one. */
  unlock(): void {
    if (this.audio || typeof AudioContext === 'undefined') return;
    const audio = (this.audio = new AudioContext({ latencyHint: 'interactive' }));
    for (const name of Object.values(SOUNDS).flatMap((sound) => sound.files)) {
      this.load(name)
        .then((bytes) => audio.decodeAudioData(bytes))
        .then((buffer) => this.buffers.set(name, buffer))
        .catch(() => undefined); // A sound that does not load stays silent; the game goes on.
    }
  }

  /** `seconds` is how long a fuse still burns: its siren peaks as the nuke goes off. */
  play(kind: SoundKind, loudness: number, pan: number, seconds?: number): void {
    const { audio } = this;
    if (kind === 'nuke' || kind === 'cancel') this.stopFuse();
    if (!audio || loudness <= 0.01) return;
    const { files, volume } = SOUNDS[kind];
    const buffer = this.buffers.get(files[Math.floor(Math.random() * files.length)]);
    if (!buffer) return;
    const source = audio.createBufferSource();
    const gain = audio.createGain();
    const side = audio.createStereoPanner();
    source.buffer = buffer;
    gain.gain.value = loudness * volume;
    side.pan.value = pan;
    source.connect(gain).connect(side).connect(audio.destination);
    if (kind === 'fuse') {
      this.stopFuse();
      this.fuse = source;
    }
    source.start(0, seconds === undefined ? 0 : Math.max(0, buffer.duration - seconds));
  }

  /** Holds every sound while the game is paused. */
  hold(paused: boolean): void {
    void (paused ? this.audio?.suspend() : this.audio?.resume());
  }

  stopFuse(): void {
    this.fuse?.stop();
    this.fuse = null;
  }

  close(): void {
    void this.audio?.close();
    this.audio = null;
  }
}
