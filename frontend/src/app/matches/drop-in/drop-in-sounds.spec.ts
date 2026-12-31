import { DropInSounds } from './drop-in-sounds';

/** An `AudioContext` that records what starts: each file decodes to a 7 s buffer of its name. */
function fakeAudio() {
  const started: { name: string; from: number; stopped: boolean }[] = [];
  class FakeAudio {
    destination = {};
    decodeAudioData = (bytes: ArrayBuffer) =>
      Promise.resolve({ duration: 7, name: new TextDecoder().decode(bytes) });
    createGain = () => node({ gain: { value: 0 } });
    createStereoPanner = () => node({ pan: { value: 0 } });
    createBufferSource = () => {
      const row = { name: '', from: 0, stopped: false };
      return node({
        set buffer(buffer: { name: string }) {
          row.name = buffer.name;
        },
        start: (_when: number, from: number) => started.push(Object.assign(row, { from })),
        stop: () => (row.stopped = true),
      });
    };
    close = () => Promise.resolve();
  }
  const node = <T extends object>(o: T) => Object.assign(o, { connect: (to: unknown) => to });
  vi.stubGlobal('AudioContext', FakeAudio);
  return started;
}

describe('DropInSounds', () => {
  afterEach(() => vi.unstubAllGlobals());

  const ready = async (fail = '') => {
    const started = fakeAudio();
    const sounds = new DropInSounds((name) =>
      name === fail
        ? Promise.reject(new Error('404'))
        : Promise.resolve(new TextEncoder().encode(name).buffer as ArrayBuffer),
    );
    sounds.unlock();
    await new Promise((done) => setTimeout(done));
    return { started, sounds };
  };

  it('starts a fuse so that it ends with the nuke, and the nuke cuts it short', async () => {
    const { started, sounds } = await ready();
    sounds.play('fuse', 1, 0, 5);
    expect(started).toEqual([{ name: 'fuse', from: 2, stopped: false }]);
    sounds.play('nuke', 1, 0);
    expect(started.map((s) => [s.name, s.stopped])).toEqual([
      ['fuse', true],
      ['nuke', false],
    ]);
  });

  it('stays silent before a click, for a faint sound and for a file that did not load', async () => {
    const started = fakeAudio();
    new DropInSounds(() => Promise.reject(new Error('unused'))).play('tag', 1, 0);
    expect(started).toEqual([]);
    const { started: later, sounds } = await ready('tag');
    sounds.play('tag', 1, 0);
    sounds.play('shot', 0.001, 0);
    expect(later).toEqual([]);
  });
});
