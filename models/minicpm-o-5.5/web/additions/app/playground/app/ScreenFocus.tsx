import { useRef, useState, type PointerEvent } from 'react';
import { Scan } from 'lucide-react';
import { screenRegions, regionPixels, type Region } from '../shared/media/screen-region';
import type { VideoSize } from '../shared/media/video-slices';

const initial = { x: 0.25, y: 0.25, w: 0.5, h: 0.5 };
const limit = (n: number, max = 1) => Math.max(0, Math.min(n, max));
function point(e: PointerEvent<HTMLDivElement>) {
  const b = e.currentTarget.getBoundingClientRect();
  return { x: limit((e.clientX - b.left) / b.width), y: limit((e.clientY - b.top) / b.height) };
}

export function ScreenFocus({ stream, size }: { stream: MediaStream; size: VideoSize }) {
  const modal = useRef<HTMLDialogElement>(null);
  const preview = useRef<HTMLVideoElement>(null);
  const start = useRef<{ x: number; y: number } | null>(null);
  const [active, setActive] = useState(() => screenRegions.get(stream));
  const [draft, setDraft] = useState<Region>(active || initial);
  const px = regionPixels(draft, size.width, size.height);
  const valid = px.w >= 48 && px.h >= 32 && px.w <= px.h * 12 && px.h <= px.w * 12;
  function apply(region?: Region) {
    if (region) screenRegions.set(stream, region);
    else screenRegions.delete(stream);
    setActive(region);
    modal.current?.close();
  }
  function drag(e: PointerEvent<HTMLDivElement>) {
    const a = start.current;
    if (!a || !e.isPrimary) return;
    const b = point(e);
    setDraft({
      x: Math.min(a.x, b.x),
      y: Math.min(a.y, b.y),
      w: Math.abs(a.x - b.x),
      h: Math.abs(a.y - b.y),
    });
  }
  return (
    <>
      {active && (
        <svg
          className="screen-boundary"
          aria-hidden="true"
          viewBox={`0 0 ${size.width} ${size.height}`}
        >
          <path
            fill="#06132688"
            fillRule="evenodd"
            d={`M0 0h${size.width}v${size.height}H0Z M${active.x * size.width} ${active.y * size.height}h${active.w * size.width}v${active.h * size.height}h-${active.w * size.width}Z`}
          />
          <rect
            x={active.x * size.width}
            y={active.y * size.height}
            width={active.w * size.width}
            height={active.h * size.height}
            fill="none"
            vectorEffect="non-scaling-stroke"
            stroke="#7ef3d9"
            strokeWidth="2"
          />
        </svg>
      )}
      <div className="screen-focus">
        <button
          onClick={() => {
            setDraft(active || initial);
            preview.current!.srcObject = stream;
            modal.current!.showModal();
          }}
        >
          <Scan size={16} />
          {active ? '重选区域' : '框选精读'}
        </button>
        {active && <button onClick={() => apply()}>恢复全屏</button>}
      </div>
      <dialog
        ref={modal}
        className="screen-picker"
        aria-label="框选精读"
        onClose={() => {
          start.current = null;
          if (preview.current) preview.current.srcObject = null;
        }}
      >
        <div className="picker-help">拖动框选文字，确认后只发送框内的实时画面</div>
        <div
          className="picker-map"
          tabIndex={0}
          aria-label="方向键移动选区，按住 Shift 调整大小"
          style={{
            width: 'min(86vw, ' + (68 * size.width) / size.height + 'vh)',
            aspectRatio: size.width + '/' + size.height,
          }}
          onKeyDown={(e) => {
            if (!e.key.startsWith('Arrow')) return;
            e.preventDefault();
            e.stopPropagation();
            const dx = e.key === 'ArrowRight' ? 0.01 : e.key === 'ArrowLeft' ? -0.01 : 0;
            const dy = e.key === 'ArrowDown' ? 0.01 : e.key === 'ArrowUp' ? -0.01 : 0;
            setDraft((r) =>
              e.shiftKey
                ? { ...r, w: limit(r.w + dx, 1 - r.x), h: limit(r.h + dy, 1 - r.y) }
                : { ...r, x: limit(r.x + dx, 1 - r.w), y: limit(r.y + dy, 1 - r.h) },
            );
          }}
          onPointerDown={(e) => {
            if (!e.isPrimary || e.button !== 0) return;
            start.current = point(e);
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onPointerMove={drag}
          onPointerUp={(e) => {
            if (e.isPrimary) {
              drag(e);
              start.current = null;
            }
          }}
          onLostPointerCapture={() => {
            start.current = null;
          }}
        >
          <video playsInline muted autoPlay ref={preview} />
          <span
            style={{
              left: draft.x * 100 + '%',
              top: draft.y * 100 + '%',
              width: draft.w * 100 + '%',
              height: draft.h * 100 + '%',
            }}
          />
        </div>
        <footer>
          <span>{valid ? px.w + ' × ' + px.h + ' · PNG' : '请扩大选区，留出上下文'}</span>
          <button onClick={() => modal.current?.close()}>取消</button>
          <button disabled={!valid} onClick={() => apply(draft)}>
            开始精读
          </button>
        </footer>
      </dialog>
    </>
  );
}
