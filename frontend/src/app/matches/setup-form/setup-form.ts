import { Component, computed, inject, signal } from '@angular/core';
import {
  FormControl,
  NonNullableFormBuilder,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatError, MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatOption, MatSelect } from '@angular/material/select';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Observable } from 'rxjs';
import { listAll } from '../../api/list-all';
import { ArenaMap } from '../../api/maps.models';
import { MapsService } from '../../api/maps.service';
import { MatchType } from '../../api/matches.models';
import { MatchesService } from '../../api/matches.service';
import { NewGameParams } from '../../api/rounds.models';
import { RoundsService } from '../../api/rounds.service';
import { TeamListItem } from '../../api/teams.models';
import { TeamsService } from '../../api/teams.service';
import { REQUIRED_MESSAGE, applyApiErrors, clearServerErrors } from '../../shared/form-errors';
import { injectNotify } from '../../shared/notify';
import { SetupKind } from '../shared/setup-kind';

/** `Match.MATCH_TYPE_CHOICES`, as Django's `MatchForm` offers them. */
const MATCH_TYPES: readonly { value: MatchType; label: string }[] = [
  { value: 'friendly', label: 'Friendly' },
  { value: 'tournament', label: 'Tournament' },
];

/**
 * `/matches/new`, `/rounds/new` and `/rounds/new-game`: one setup form, configured by the route's
 * `data.kind`. The last one simulates nothing: it opens the game to play.
 */
@Component({
  selector: 'app-setup-form',
  imports: [
    ReactiveFormsModule,
    RouterLink,
    MatButton,
    MatCheckbox,
    MatError,
    MatFormField,
    MatHint,
    MatLabel,
    MatOption,
    MatSelect,
  ],
  styleUrl: './setup-form.scss',
  templateUrl: './setup-form.html',
})
export class SetupForm {
  private readonly fb = inject(NonNullableFormBuilder);
  private readonly matches = inject(MatchesService);
  private readonly rounds = inject(RoundsService);
  private readonly router = inject(Router);
  private readonly notify = injectNotify();

  private readonly route = inject(ActivatedRoute).snapshot;
  protected readonly kind = this.route.data['kind'] as SetupKind;
  protected readonly heading = {
    match: 'New Match',
    round: 'New Single Round',
    play: 'Play It Yourself',
    host: 'Host a Game',
  }[this.kind];
  /** A person walks around in the game, so it needs a map. */
  protected readonly needsMap = this.kind === 'play' || this.kind === 'host';
  protected readonly submitLabel = {
    match: 'Simulate Match',
    round: 'Simulate Round',
    play: 'Pick a Player',
    host: 'Open the Lobby',
  }[this.kind];

  /** The Account's Teams; null until loaded. */
  protected readonly teams = signal<TeamListItem[] | null>(null);
  protected readonly maps = signal<ArenaMap[]>([]);
  /** Loaded, but no Team can play: the form gives way to a link to Teams. */
  protected readonly noValidTeams = computed(() => {
    const teams = this.teams();
    return teams !== null && !teams.some((team) => team.is_valid_roster);
  });

  /** A game to play needs a map, and the Account has none to offer. */
  protected readonly noMaps = signal(false);

  /** Control names match the API's `MatchForm` / `GameRoundForm`, so field errors map onto them. */
  protected readonly form = this.fb.group({
    // `required` as on Django's `MatchForm` / `GameRoundForm`; cross-field rules stay server-side.
    team_red: new FormControl<number | null>(null, Validators.required),
    team_blue: new FormControl<number | null>(null, Validators.required),
    match_type: ['friendly' as MatchType],
    /** null is the 3-zone fallback, which nobody can walk around in. */
    arena_map: new FormControl<number | null>(null, this.needsMap ? Validators.required : null),
  });

  /** Hosting: whether the game shows in the public list. */
  protected readonly listed = signal(true);

  protected readonly matchTypes = MATCH_TYPES;
  protected readonly requiredMessage = REQUIRED_MESSAGE;
  /** Errors no control owns (`field: null`, e.g. a `MatchSetupError`), shown above the form. */
  protected readonly nonFieldErrors = signal<string[]>([]);
  /** A simulation is running (the create is synchronous and can be slow). */
  protected readonly busy = signal(false);

  constructor() {
    const teams = inject(TeamsService);
    const maps = inject(MapsService);
    listAll((page) => teams.list({ ...page, ordering: 'name' })).subscribe((items) =>
      this.teams.set(items),
    );
    listAll((page) =>
      maps.list({ ...page, has_confirmed_config: true, ordering: 'name' }),
    ).subscribe((items) => {
      this.maps.set(items);
      this.noMaps.set(this.needsMap && items.length === 0);
    });
    // Back from the game's "Change teams or map".
    const asked = this.route.queryParamMap;
    for (const name of ['team_red', 'team_blue', 'arena_map'] as const) {
      if (asked.has(name)) this.form.controls[name].setValue(Number(asked.get(name)) || null);
    }
  }

  /**
   * Posts the setup and opens the result. Only `required` is checked here; cross-field rules
   * (e.g. red !== blue) are the server's.
   */
  protected simulate(): void {
    this.nonFieldErrors.set([]);
    clearServerErrors(this.form);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const { team_red, team_blue, match_type, arena_map } = this.form.getRawValue();
    if (this.kind === 'play') {
      void this.router.navigate(['/rounds/new-game/play'], {
        queryParams: { team_red, team_blue, arena_map },
      });
      return;
    }
    // `required` passed, so both sides are picked.
    const sides = { team_red, team_blue } as { team_red: number; team_blue: number };
    if (this.kind === 'host') return this.openLobby({ ...sides, arena_map: arena_map! });
    const created: Observable<{ id: number; winner_name: string | null }> =
      this.kind === 'match'
        ? this.matches.create({ ...sides, match_type, arena_map })
        : this.rounds.create({ ...sides, arena_map });
    const area = this.kind === 'match' ? '/matches' : '/rounds';
    // Django's success flash (`create_match` / `create_single_round`), but "Tie game." for a tie.
    const headline = this.kind === 'match' ? 'Match simulated!' : 'Round complete!';
    this.busy.set(true);
    created.subscribe({
      next: (result) => {
        void this.router.navigate([area, result.id]);
        const outcome = result.winner_name !== null ? `${result.winner_name} won!` : 'Tie game.';
        this.notify(`${headline} ${outcome}`);
      },
      error: (error: unknown) => {
        this.busy.set(false);
        this.nonFieldErrors.set(applyApiErrors(this.form, error));
      },
    });
  }

  /** The lobby takes the ticket from the navigation state, so it is never in an address. */
  private openLobby(setup: NewGameParams): void {
    this.busy.set(true);
    this.rounds.sharedTicket({ ...setup, public: this.listed() }).subscribe({
      next: (state) => void this.router.navigate(['/play/new'], { state }),
      error: (error: unknown) => {
        this.busy.set(false);
        this.nonFieldErrors.set(applyApiErrors(this.form, error));
      },
    });
  }

  protected teamLabel(team: TeamListItem): string {
    return team.is_valid_roster ? team.name : `${team.name} (invalid roster)`;
  }
}
