import {
  Component,
  DestroyRef,
  ElementRef,
  effect,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { EMPTY, catchError, switchMap } from 'rxjs';
import { CellKey } from '../../../api/maps.models';
import { MapsService } from '../../../api/maps.service';
import { heatCells, heatColour } from '../../../maps/heatmap/heat-cells';
import { apiMessage } from '../../../shared/api-message';
import { readToken } from '../../../shared/read-token';

/** Fills each hot Cell of `occupancy` at its intensity's colour and alpha, over a cleared canvas. */
function paintHeat(
  ctx: CanvasRenderingContext2D,
  occupancy: Record<CellKey, number>,
  zone: number | null,
): void {
  const { width, height } = ctx.canvas;
  ctx.clearRect(0, 0, width, height);
  if (!zone) return;
  const low = readToken('--lf-map-heat-low');
  const high = readToken('--lf-map-heat-high');
  for (const { cell, t, alpha } of heatCells(occupancy)) {
    const [r, c] = cell;
    ctx.globalAlpha = alpha;
    ctx.fillStyle = heatColour(t, low, high);
    ctx.fillRect(c * zone, r * zone, zone, zone);
  }
  ctx.globalAlpha = 1;
}

/**
 * `app-arena-heat`: an arena's processed image (fetched as a Blob by `arenaMap.id`) with a
 * **Cell occupancy** painted over it. The canvas is redrawn by an effect at the image's natural
 * size, and CSS scales both together to the content width. Used by the Movement heatmap screen
 * and the Round player page.
 */
@Component({
  selector: 'app-arena-heat',
  template: `
    @if (imageUrl(); as src) {
      <div class="stage">
        <img
          #image
          class="image"
          [src]="src"
          [alt]="'Arena map ' + arenaMap().name"
          (load)="loaded.set(true)"
          (error)="imageFailed()"
        />
        <canvas #canvas class="canvas" aria-hidden="true"></canvas>
      </div>
    } @else {
      <p class="loading" role="status">Loading the map…</p>
    }
  `,
  styles: `
    :host {
      display: block;
    }

    .stage {
      position: relative;
      max-width: 100%;
      width: fit-content;
    }

    .image {
      display: block;
      max-width: 100%;
      height: auto;
    }

    .canvas {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      pointer-events: none;
    }

    .loading {
      margin: 0;
      color: var(--lf-text-muted);
    }
  `,
})
export class ArenaHeat {
  private readonly maps = inject(MapsService);

  readonly arenaMap = input.required<{ id: number; name: string }>();
  /** A Cell's size in image pixels; `null` paints nothing over the map. */
  readonly zoneSize = input.required<number | null>();
  readonly occupancy = input.required<Record<CellKey, number>>();
  /** The image could not be fetched or decoded: the message to show. */
  readonly failed = output<string>();

  /** The arena image's object URL, once fetched. */
  protected readonly imageUrl = signal<string | null>(null);
  /** The `<img>` has loaded, so its natural size is known. */
  protected readonly loaded = signal(false);

  private readonly image = viewChild<ElementRef<HTMLImageElement>>('image');
  private readonly canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas');

  constructor() {
    toObservable(this.arenaMap)
      .pipe(
        switchMap((map) => {
          this.revokeImage();
          this.loaded.set(false);
          return this.maps.processedImage(map.id).pipe(
            catchError((error: unknown) => {
              this.failed.emit(apiMessage(error, 'Could not load the heatmap.'));
              return EMPTY;
            }),
          );
        }),
        takeUntilDestroyed(),
      )
      .subscribe((blob) => this.imageUrl.set(URL.createObjectURL(blob)));

    effect(() => {
      const occupancy = this.occupancy();
      const zone = this.zoneSize();
      const img = this.image()?.nativeElement;
      const canvas = this.canvas()?.nativeElement;
      if (!this.loaded() || !img || !canvas || !img.naturalWidth) return;
      if (canvas.width !== img.naturalWidth || canvas.height !== img.naturalHeight) {
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
      }
      const ctx = canvas.getContext('2d');
      if (ctx) paintHeat(ctx, occupancy, zone);
    });

    inject(DestroyRef).onDestroy(() => this.revokeImage());
  }

  /** An image that will not decode fails like a failed fetch. */
  protected imageFailed(): void {
    this.revokeImage();
    this.failed.emit('Could not load the map image.');
  }

  private revokeImage(): void {
    const src = this.imageUrl();
    if (src) {
      URL.revokeObjectURL(src);
      this.imageUrl.set(null);
    }
  }
}
