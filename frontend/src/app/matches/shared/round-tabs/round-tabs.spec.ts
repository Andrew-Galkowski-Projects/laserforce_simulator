import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { RoundTabs } from './round-tabs';

@Component({ imports: [RoundTabs], template: '<app-round-tabs [roundId]="9" />' })
class Page {}

describe('RoundTabs', () => {
  async function open(url: string): Promise<HTMLAnchorElement[]> {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([
          { path: 'rounds/9', component: Page },
          { path: 'rounds/9/:view', component: Page },
        ]),
      ],
    });
    const harness = await RouterTestingHarness.create(url);
    await harness.fixture.whenStable();
    return [...harness.routeNativeElement!.querySelectorAll('a')];
  }
  const active = (tabs: HTMLAnchorElement[]): (string | undefined)[] =>
    tabs
      .filter((a) => a.getAttribute('aria-selected') === 'true')
      .map((a) => a.textContent?.trim());

  it('links every view of the Round', async () => {
    const tabs = await open('/rounds/9');
    expect(tabs.map((a) => a.getAttribute('href'))).toEqual([
      '/rounds/9',
      '/rounds/9/events',
      '/rounds/9/playback',
      '/rounds/9/charts',
      '/rounds/9/momentum',
      '/rounds/9/missile-log',
      '/rounds/9/heatmap',
    ]);
  });

  it.each([
    ['/rounds/9', 'Scoreboard'],
    ['/rounds/9/charts', 'Charts'],
    ['/rounds/9/playback?t=120', 'Playback'],
  ])('marks only the open view on %s', async (url, label) => {
    expect(active(await open(url))).toEqual([label]);
  });
});
