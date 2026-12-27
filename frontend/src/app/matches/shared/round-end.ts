// When a Round really ended (HX-05): the charts stop there instead of at 15:00.
import { GameRoundListItem, RoundPlayback } from '../../api/rounds.models';

/** `playback`, its length cut to the team elimination that ended the Round, if one did. */
export function endedPlayback(
  round: Pick<GameRoundListItem, 'eliminated_at'>,
  playback: RoundPlayback,
): RoundPlayback {
  const out = round.eliminated_at;
  if (!(out > 0 && out < playback.duration_ticks)) return playback;
  return { ...playback, duration_ticks: out };
}
