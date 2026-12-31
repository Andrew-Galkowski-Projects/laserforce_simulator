/// <reference lib="webworker" />
// LIVE-03: the real simulator (Python, run by Pyodide), one tick at a time, off the page's thread.
import type { PyodideInterface } from 'pyodide';
import { FromWorker, ToWorker } from './live-protocol';

/** Holds the untouched Round at the moment to join, and the one being played. A setup with no
 * seed (LIVE-07) is a new game at every join. */
const DRIVER = `
import json, random, sys
sys.path.insert(0, '/simulator')
from matches.live_round import LiveRound, unpack_map

data = json.loads(ROUND)
arena = unpack_map(data['map'])

def deal(seed):
    return LiveRound(data['red'], data['blue'], arena, seed)

untouched = deal(int(data['seed'] or 0))
moment = game = None

def advance(tick):
    global moment
    untouched.run_to(min(tick, untouched.tick + 20))
    if untouched.tick >= tick or untouched.over:
        moment = untouched.save()
    return untouched.tick

def join(player_id):
    global game
    if data['seed'] is None:
        game = deal(random.SystemRandom().getrandbits(63))
    else:
        game = LiveRound.load(moment)
    game.take_over(next(p.tag_id for p in game.players if p.player_id == player_id))
    return json.dumps(game.frame())

def step(action):
    return json.dumps(game.step(json.loads(action)))
`;

/** The part of the progress bar the download and start-up take. */
const START_PART = 0.4;

let python: PyodideInterface | null = null;

const say = (message: FromWorker): void => postMessage(message);
const call = <T>(name: string, argument: unknown): T =>
  (python!.globals.get(name) as (argument: unknown) => T)(argument);

async function load(message: Extract<ToWorker, { type: 'load' }>): Promise<void> {
  say({ type: 'progress', part: 0.05 });
  // From a URL the bundler cannot see: Pyodide loads its own files beside itself.
  const runtime = (await import(/* @vite-ignore */ `${message.runtimeUrl}pyodide.mjs`)) as {
    loadPyodide: (options: { indexURL: string }) => Promise<PyodideInterface>;
  };
  python = await runtime.loadPyodide({ indexURL: message.runtimeUrl });
  say({ type: 'progress', part: START_PART });
  for (const [path, source] of Object.entries(message.files)) {
    const full = `/simulator/${path}`;
    python.FS.mkdirTree(full.slice(0, full.lastIndexOf('/')));
    python.FS.writeFile(full, source);
  }
  python.globals.set('ROUND', JSON.stringify(message.round));
  python.runPython(DRIVER);
  let tick = call<number>('advance', message.tick);
  for (let last = -1; tick < message.tick && tick !== last;) {
    say({ type: 'progress', part: START_PART + (1 - START_PART) * (tick / message.tick) });
    last = tick;
    tick = call<number>('advance', message.tick);
  }
  say({ type: 'ready' });
}

addEventListener('message', ({ data }: MessageEvent<ToWorker>) => {
  void (async () => {
    try {
      if (data.type === 'load') await load(data);
      else if (data.type === 'join') {
        const frame = JSON.parse(call<string>('join', data.playerId));
        say({ type: 'joined', frame, game: data.game });
      } else {
        const frame = JSON.parse(call<string>('step', JSON.stringify(data.action)));
        say({ type: 'frame', frame, game: data.game });
      }
    } catch (error) {
      say({ type: 'error', message: String(error).trim().split('\n').at(-1) ?? '' });
    }
  })();
});
