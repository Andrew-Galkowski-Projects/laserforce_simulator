import { DatePipe } from '@angular/common';
import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';
import { NEW_FEATURES, NewFeature } from './new-features';

/** `/help/whats-new`: what was added to the app, a section per day, newest first. */
@Component({
  imports: [DatePipe, RouterLink],
  selector: 'app-whats-new',
  styleUrl: './whats-new.scss',
  templateUrl: './whats-new.html',
})
export class WhatsNew {
  protected readonly days = byDate(NEW_FEATURES);
}

/** The features in runs of the same date, keeping their order. */
function byDate(features: readonly NewFeature[]): { date: string; features: NewFeature[] }[] {
  const days: { date: string; features: NewFeature[] }[] = [];
  for (const feature of features) {
    const last = days.at(-1);
    if (last?.date === feature.date) last.features.push(feature);
    else days.push({ date: feature.date, features: [feature] });
  }
  return days;
}
