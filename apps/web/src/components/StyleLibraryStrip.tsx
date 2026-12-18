/* eslint-disable @next/next/no-img-element */

/** Read-only preview of the ShowPic style library (backend/app/ai/style_library). No selection: the worker
 * picks the library photo for each image. Thumbnails live in public/images/style-library (600 px WebP). */
const LOOKS: [string, string][] = [
  ["garage", "Garage, back view"],
  ["car_windscreen", "Through the windscreen"],
  ["red_studio", "Red studio"],
  ["fence", "Fence, low angle"],
  ["bar_flash", "Bar, flash"],
  ["street_overhead", "Street from above"],
  ["ledge_seated", "Seated on a ledge"],
  ["street_walk", "Street walk, film"],
  ["car_golden", "Golden hour"],
  ["sofa_flash", "Sofa, flash"],
  ["court_fisheye", "Court, fisheye"],
];

export function StyleLibraryStrip({ className = "" }: { className?: string }) {
  return (
    <div className={className}>
      <span className="mb-1.5 block text-xs font-medium uppercase tracking-wide text-ink-mute">Our look</span>
      <ul className="flex gap-2 overflow-x-auto pb-1" aria-label="ShowPic editorial library">
        {LOOKS.map(([id, label]) => (
          <li key={id} className="h-20 w-16 shrink-0 overflow-hidden rounded-md border border-line">
            <img
              src={`/images/style-library/${id}.webp`}
              alt={label}
              title={label}
              loading="lazy"
              className="h-full w-full object-cover"
            />
          </li>
        ))}
      </ul>
    </div>
  );
}
