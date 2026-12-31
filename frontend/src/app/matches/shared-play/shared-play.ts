import {
  Component,
  DOCUMENT,
  DestroyRef,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatAnchor, MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { Location } from '@angular/common';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { APP_TITLE } from '../../app-title';
import { AuthService } from '../../auth/auth.service';
import { DropInGame, TICK_SECONDS } from '../drop-in/drop-in-game';
import { Result, cardsOf, keyHelp, resultOf } from '../drop-in/drop-in-play';
import {
  DEFAULT_SETTINGS,
  DropInSettings,
  loadSettings,
  saveSettings,
} from '../drop-in/drop-in-settings';
import { DropInSettingsPanel } from '../drop-in/drop-in-settings-panel';
import { DropInSounds } from '../drop-in/drop-in-sounds';
import { DropInStage } from '../drop-in/drop-in-stage';
import { SlotPicker, SlotSide } from '../drop-in/slot-picker';
import { injectPlayerName } from './player-name';
import { SharedLine } from './shared-line';
import { FromServer } from './shared-protocol';

/** What the setup form hands over in the navigation state, to host the game. */
export interface HostState {
  ticket: string;
}

/**
 * `/play/:code` (LIVE-08): one shared game, from its lobby to its end, for Accounts and guests.
 * `/play/new` hosts the game whose ticket is in the navigation state, then takes its code.
 */
@Component({
  selector: 'app-shared-play',
  imports: [
    DropInSettingsPanel,
    DropInStage,
    FormsModule,
    MatAnchor,
    MatButton,
    MatFormField,
    MatInput,
    MatLabel,
    RouterLink,
    SlotPicker,
  ],
  providers: [SharedLine],
  templateUrl: './shared-play.html',
  styleUrls: ['../drop-in/drop-in.scss', './shared.scss'],
})
export class SharedPlay {
  protected readonly line = inject(SharedLine);
  private readonly location = inject(Location);
  private readonly document = inject(DOCUMENT);
  private readonly names = injectPlayerName();
  private readonly sounds = new DropInSounds();
  private readonly ticket = (
    inject(Router).currentNavigation()?.extras.state as HostState | undefined
  )?.ticket;
  protected readonly code = (
    inject(ActivatedRoute).snapshot.paramMap.get('code') ?? ''
  ).toUpperCase();

  protected readonly title = APP_TITLE;
  protected readonly signedIn = inject(AuthService).isSignedIn();
  protected readonly name = signal(this.names.get());
  protected readonly settings = signal<DropInSettings>(loadSettings());
  protected readonly showSettings = signal(false);
  protected readonly game = signal<DropInGame | null>(null);
  protected readonly result = signal<Result | null>(null);
  protected readonly copied = signal(false);
  private joinedAt = 0;

  /** Hosting was asked for, but the ticket is gone (a reload). */
  protected readonly nothingToHost = this.code === 'NEW' && !this.ticket;
  protected readonly me = computed(() => {
    const id = this.line.welcome()?.member;
    return this.line.lobby()?.members.find((m) => m.id === id) ?? null;
  });
  protected readonly isHost = computed(() => {
    const lobby = this.line.lobby();
    return lobby !== null && lobby.host === this.line.welcome()?.member;
  });
  protected readonly hostName = computed(() => {
    const lobby = this.line.lobby();
    return lobby?.members.find((m) => m.id === lobby.host)?.name ?? 'the host';
  });
  /** The id of the player the person has. */
  protected readonly picked = computed(() => {
    const slot = this.me()?.slot;
    return (slot && this.line.lobby()?.slots[slot]) || null;
  });
  protected readonly link = computed(() => {
    const code = this.line.welcome()?.code;
    return code ? `${this.document.location.origin}/play/${code}` : '';
  });
  /** Those here without a player. */
  protected readonly watching = computed(() =>
    (this.line.lobby()?.members ?? []).filter((m) => m.slot === null).map((m) => m.name),
  );

  protected readonly sides = computed<SlotSide[]>(() => {
    const setup = this.line.welcome()?.setup;
    const lobby = this.line.lobby();
    if (!setup || !lobby) return [];
    const mine = this.me()?.id;
    return (['red', 'blue'] as const).map((side) => ({
      side,
      name: side === 'red' ? setup.team_red_name : setup.team_blue_name,
      slots: setup.players
        .filter((p) => p.team === side)
        .map((p) => {
          const has = lobby.members.find((m) => m.slot !== null && lobby.slots[m.slot] === p.id);
          const note = !has ? 'Simulator' : has.id === mine ? 'You' : has.name;
          const disabled = has !== undefined && has.id !== mine;
          return { id: p.id, name: p.name, role: p.role, note, disabled };
        }),
    }));
  });
  protected readonly help = computed(() => {
    const player = this.line.welcome()?.setup.players.find((p) => p.id === this.picked());
    return player ? keyHelp(this.settings().keys, player.role, false) : [];
  });

  constructor() {
    this.line.onPlay = (message) => this.hear(message);
    // A tab that was in the game goes straight back in.
    if (this.code !== 'NEW' && this.line.knows(this.code)) this.line.join(this.code, this.name());
    effect(() => {
      const code = this.line.welcome()?.code;
      if (code) this.location.replaceState(`/play/${code}`);
    });
    effect(() => saveSettings(this.settings()));
    // Another player, no player or another game: this arena is done with.
    effect(() => {
      const picked = this.picked();
      const state = this.line.lobby()?.state;
      untracked(() => {
        const game = this.game();
        if (game && (state === 'lobby' || !state || game.me.card.id !== picked)) this.stopArena();
      });
    });
    inject(DestroyRef).onDestroy(() => this.sounds.close());
  }

  protected join(): void {
    const name = this.name().trim();
    if (!name) return;
    this.names.keep(name);
    this.sounds.unlock();
    if (this.code !== 'NEW') this.line.join(this.code, name);
    else if (this.ticket) this.line.host(this.ticket, name);
  }

  protected pick(playerId: number): void {
    this.sounds.unlock();
    const slots = Object.entries(this.line.lobby()?.slots ?? {});
    const slot = slots.find(([, id]) => id === playerId)?.[0];
    if (slot) this.line.send({ t: 'pick', slot: slot === this.me()?.slot ? null : slot });
  }

  /** Gives the player back to the simulator and goes to the list of players. */
  protected letGo(): void {
    this.line.send({ t: 'pick', slot: null });
  }

  protected start(): void {
    this.sounds.unlock();
    this.line.send({ t: 'start' });
  }

  protected again(): void {
    this.line.send({ t: 'again' });
  }

  protected async copyLink(): Promise<void> {
    await this.document.defaultView?.navigator.clipboard?.writeText(this.link());
    this.copied.set(true);
  }

  protected ended(): void {
    const game = this.game();
    if (game) this.result.set(resultOf(game, this.joinedAt, this.sides()));
  }

  protected closeSettings(): void {
    this.showSettings.set(false);
    this.document.querySelector<HTMLElement>('app-drop-in-stage canvas')?.focus();
  }

  private hear(message: Extract<FromServer, { t: 'frame' | 'moves' }>): void {
    const game = this.game();
    if (message.t === 'moves') game?.place(message.players);
    else if (game && !game.over) game.receive(message.frame, message.ack);
    else if (!game) this.startArena(message.frame);
  }

  private startArena(frame: Parameters<DropInGame['receive']>[0]): void {
    const setup = this.line.welcome()?.setup;
    const playerId = this.picked();
    if (!setup || playerId === null) return;
    this.joinedAt = frame.tick * TICK_SECONDS;
    // The same for everybody: how fast they run and what they see.
    const { speed, cone, near, fog } = DEFAULT_SETTINGS;
    const fair = (): DropInSettings => ({ ...this.settings(), speed, cone, near, fog });
    this.game.set(
      new DropInGame(setup, cardsOf(setup.players), frame, playerId, fair, {
        send: (action, n) => this.line.post({ t: 'act', n, action }),
        at: (x, y, h) => this.line.post({ t: 'at', x, y, h }),
        sound: (kind, loudness, pan, seconds) => {
          if (this.settings().audio) this.sounds.play(kind, loudness, pan, seconds);
        },
      }),
    );
  }

  private stopArena(): void {
    this.sounds.stopFuse();
    this.game.set(null);
    this.result.set(null);
    this.showSettings.set(false);
  }
}
