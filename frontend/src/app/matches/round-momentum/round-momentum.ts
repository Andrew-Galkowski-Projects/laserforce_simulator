import { DecimalPipe } from '@angular/common';
import { Component, ElementRef, computed, inject } from '@angular/core';
import { MatAnchor } from '@angular/material/button';
import { RouterLink } from '@angular/router';
import { forkJoin, map } from 'rxjs';
import { Side } from '../../api/rounds.models';
import { RoundsService } from '../../api/rounds.service';
import { ChartTheme, DrawnOverlay, LineChart, LineSeries } from '../../shared/line-chart';
import { readToken, resolveColor } from '../../shared/read-token';
import { TICKS_PER_SECOND } from '../shared/clock';
import { RecordNotFound } from '../shared/record-not-found';
import { endedPlayback } from '../shared/round-end';
import { loadRouteRecord } from '../shared/route-record';
import { sideTag } from '../shared/side-tag';
import { momentum, momentumMarks, sideScores } from './momentum';

const GLYPHS = { nuke: '☢', elimination: '✕' } as const;

/**
 * `/rounds/:id/momentum` (HX-05): which team was outscoring the other through the Round, with
 * the Nukes and Eliminations that swung it, over both teams' running scores.
 */
@Component({
  selector: 'app-round-momentum',
  imports: [DecimalPipe, LineChart, MatAnchor, RecordNotFound, RouterLink],
  templateUrl: './round-momentum.html',
  styleUrl: './round-momentum.scss',
})
export class RoundMomentum {
  private readonly rounds = inject(RoundsService);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly load = loadRouteRecord('Round', (id) =>
    forkJoin({
      round: this.rounds.get(id),
      timeline: this.rounds.timeline(id),
      playback: this.rounds.playback(id),
    }).pipe(map((rec) => ({ ...rec, playback: endedPlayback(rec.round, rec.playback) }))),
  );

  protected readonly maxSec = computed(
    () => (this.load.record()?.playback.duration_ticks ?? 0) / TICKS_PER_SECOND,
  );
  protected readonly hasBonus = computed(() => {
    const board = this.load.record()?.round.scoreboard;
    return !!board && board.red.elim_bonus + board.blue.elim_bonus > 0;
  });

  /** The tokens as concrete colours, read when the Round loads (ADR-0045). */
  protected readonly palette = computed(() => {
    this.load.record();
    const color = (css: string): string => resolveColor(css, this.host);
    const soft = (side: Side): string =>
      color(`color-mix(in srgb, ${readToken(`--lf-side-${side}`)} 45%, transparent)`);
    const text = color(readToken('--lf-text-muted'));
    const theme: ChartTheme = {
      text,
      grid: color(readToken('--lf-border')),
      cap: text,
      font: readToken('--lf-font-body'),
    };
    return {
      theme,
      red: color(readToken('--lf-side-red')),
      blue: color(readToken('--lf-side-blue')),
      softRed: soft('red'),
      softBlue: soft('blue'),
    };
  });

  protected readonly momentumLine = computed<LineSeries[]>(() => {
    const rec = this.load.record();
    if (!rec) return [];
    const { theme, softRed, softBlue } = this.palette();
    return [
      {
        label: `${rec.round.team_red_name} (R) lead`,
        color: theme.text,
        points: momentum(rec.timeline, rec.playback).map((p) => ({ sec: p.sec, value: p.lead })),
        fill: { above: softRed, below: softBlue },
        smooth: true,
      },
    ];
  });

  protected readonly scoreLines = computed<LineSeries[]>(() => {
    const rec = this.load.record();
    if (!rec) return [];
    const palette = this.palette();
    const scores = sideScores(rec.timeline, rec.playback);
    const line = (side: Side, name: string): LineSeries => ({
      label: `${name} (${sideTag(side)})`,
      color: palette[side],
      points: scores.map((p) => ({ sec: p.sec, value: p[side] })),
    });
    return [line('red', rec.round.team_red_name), line('blue', rec.round.team_blue_name)];
  });

  protected readonly overlays = computed<DrawnOverlay[]>(() => {
    const rec = this.load.record();
    if (!rec) return [];
    const palette = this.palette();
    return momentumMarks(rec.timeline).map((m) => ({
      sec: m.sec,
      label: `${GLYPHS[m.kind]} ${m.name}`,
      color: palette[m.side],
    }));
  });
}
