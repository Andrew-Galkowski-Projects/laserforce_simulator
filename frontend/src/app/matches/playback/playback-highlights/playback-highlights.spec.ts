import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Highlight } from '../../../api/rounds.models';
import { highlight } from '../../testing/timeline-fixtures';
import { PlaybackHighlights } from './playback-highlights';

const NUKE = highlight({
  kind: 'nuke_detonation',
  tick: 450,
  team: 'red',
  actor: 'Ace',
  target: null,
  points: 500,
  label: 'Ace nuke detonates',
});

describe('PlaybackHighlights', () => {
  let fixture: ComponentFixture<PlaybackHighlights>;

  async function show(highlights: Highlight[], cursor = 0): Promise<void> {
    fixture = TestBed.createComponent(PlaybackHighlights);
    fixture.componentRef.setInput('highlights', highlights);
    fixture.componentRef.setInput('duration', 1800);
    fixture.componentRef.setInput('cursor', cursor);
    await fixture.whenStable();
  }
  const el = (): HTMLElement => fixture.nativeElement as HTMLElement;
  const pips = (): HTMLButtonElement[] => [...el().querySelectorAll<HTMLButtonElement>('.ph-pip')];
  const text = (node: Element | null): string =>
    node?.textContent?.replace(/\s+/g, ' ').trim() ?? '';

  it('draws one named pip per Highlight, at its tick and in its kind’s colour', async () => {
    await show([highlight(), NUKE]);
    expect(pips().map((p) => p.getAttribute('aria-label'))).toEqual([
      '02:00 Bolt eliminated Ace',
      '03:45 Ace nuke detonates',
    ]);
    expect(pips()[1].style.left).toBe('25%');
    expect(pips()[1].style.getPropertyValue('--ph-kind')).toBe('var(--lf-ev-nuke)');
  });

  it('asks to seek to the clicked Highlight', async () => {
    await show([highlight(), NUKE]);
    const seeks: number[] = [];
    fixture.componentInstance.picked.subscribe((tick) => seeks.push(tick));
    pips()[1].click();
    expect(seeks).toEqual([450]);
  });

  it('marks and names the Highlight being played', async () => {
    await show([highlight(), NUKE], 455);
    expect(pips().map((p) => p.getAttribute('aria-current'))).toEqual([null, 'true']);
    expect(text(el().querySelector('.ph-now'))).toBe('Ace nuke detonates');
    fixture.componentRef.setInput('cursor', 600);
    await fixture.whenStable();
    expect(pips().map((p) => p.getAttribute('aria-current'))).toEqual([null, null]);
    expect(text(el().querySelector('.ph-now'))).toBe('');
  });

  it('keys each kind on the timeline once', async () => {
    await show([highlight(), NUKE, { ...NUKE, tick: 900 }]);
    expect([...el().querySelectorAll('.ph-key li')].map(text)).toEqual(['First Elim', 'Nuke']);
  });

  it('draws nothing on a Round with no Highlights', async () => {
    await show([]);
    expect(el().children.length).toBe(0);
  });
});
