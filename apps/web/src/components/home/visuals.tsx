// Illustrative homepage visuals. These are drawn SVG stand-ins for real generated
// photography — swap <Look /> for <img src=...> once sample shoots are generated.

export type Apparel = {
  name: string;
  kind: "jacket" | "jersey" | "sweat" | "tee" | "track" | "leather" | "shirt";
  color: string;
  trim: string;
  pants: string;
};

export const ApparelS: Apparel[] = [
  { name: "Vintage denim trucker", kind: "jacket", color: "#5b7fa6", trim: "#3f5d80", pants: "#2b2b2b" },
  { name: "90s football jersey", kind: "jersey", color: "#2f6b4f", trim: "#f2f1ef", pants: "#e9e4da" },
  { name: "College sweatshirt", kind: "sweat", color: "#7a2f3a", trim: "#efe6d8", pants: "#4c6a8c" },
  { name: "Retro track jacket", kind: "track", color: "#1f2b4a", trim: "#ffffff", pants: "#cfc8bb" },
  { name: "Leather racer", kind: "leather", color: "#2a1f1b", trim: "#4a3a33", pants: "#6d86a3" },
  { name: "Workwear chore coat", kind: "shirt", color: "#b0813f", trim: "#8a6330", pants: "#3a3a36" },
  { name: "Graphic band tee", kind: "tee", color: "#232323", trim: "#d9c9a3", pants: "#5d7a9c" },
  { name: "Y2K baby tee", kind: "tee", color: "#c9b6d8", trim: "#7a5b8f", pants: "#8fa8c4" },
];

const SKIN = ["#e8c6a8", "#c99a74", "#8d5d3d", "#f1d5bd", "#a87452", "#5e3b28"];
const HAIR = ["#2a1d15", "#6b4a2b", "#111111", "#c9a26b", "#3b2a20", "#1a1a1a"];
const BG = ["var(--visual-soft-blue)", "var(--visual-ice-blue)", "var(--visual-powder-blue)"];

function Top({ g }: { g: Apparel }) {
  const sleeve = g.kind === "tee" || g.kind === "jersey" ? 26 : 70;
  return (
    <g>
      {/* sleeves */}
      <path d={`M60 78 L38 ${78 + sleeve} L50 ${82 + sleeve} L66 100 Z`} fill={g.color} />
      <path d={`M140 78 L162 ${78 + sleeve} L150 ${82 + sleeve} L134 100 Z`} fill={g.color} />
      {/* body */}
      <path d="M60 76 Q100 66 140 76 L138 156 Q100 162 62 156 Z" fill={g.color} />
      {g.kind === "jacket" && (
        <g stroke={g.trim} strokeWidth="2" fill="none">
          <path d="M100 74 L100 156" />
          <path d="M66 104 L94 104 M106 104 L134 104" />
          <path d="M62 146 L138 146" />
        </g>
      )}
      {g.kind === "track" && (
        <g stroke={g.trim} strokeWidth="2.5">
          <path d="M100 72 L100 158" />
          <path d="M44 100 L58 82 M48 104 L62 86 M156 100 L142 82 M152 104 L138 86" />
        </g>
      )}
      {g.kind === "jersey" && (
        <g fill={g.trim}>
          <rect x="62" y="96" width="76" height="6" />
          <rect x="62" y="108" width="76" height="3" />
          <text x="100" y="140" fontSize="18" textAnchor="middle" fontFamily="Arial" fontWeight="700">9</text>
        </g>
      )}
      {g.kind === "sweat" && (
        <g fill={g.trim}>
          <text x="100" y="118" fontSize="13" textAnchor="middle" fontFamily="Georgia" fontWeight="700">VARSITY</text>
          <rect x="62" y="150" width="76" height="6" opacity=".5" />
        </g>
      )}
      {g.kind === "tee" && <circle cx="100" cy="112" r="16" fill={g.trim} />}
      {g.kind === "leather" && (
        <g stroke={g.trim} strokeWidth="2" fill="none">
          <path d="M80 74 L110 156" />
          <path d="M80 74 L66 92 M120 74 L134 92" />
        </g>
      )}
      {g.kind === "shirt" && (
        <g fill={g.trim}>
          <rect x="70" y="108" width="20" height="16" />
          <rect x="110" y="108" width="20" height="16" />
          <rect x="99" y="74" width="2" height="82" />
        </g>
      )}
    </g>
  );
}

/** A full-body "model wearing Apparel" illustration. */
export function Look({
  g,
  i = 0,
  className = "",
  pose = 0,
}: {
  g: Apparel;
  i?: number;
  className?: string;
  pose?: number;
}) {
  const skin = SKIN[i % SKIN.length];
  const hair = HAIR[(i * 5 + 1) % HAIR.length];
  const bg = BG[i % BG.length];
  const lean = [0, -4, 4][pose % 3];
  return (
    <svg viewBox="0 0 200 260" className={className} preserveAspectRatio="xMidYMid slice" role="img" aria-label={`Illustrative on-model look: ${g.name}`}>
      <rect width="200" height="260" fill={bg} />
      <ellipse cx="100" cy="252" rx="46" ry="5" fill="#000" opacity=".07" />
      <g transform={`rotate(${lean} 100 150)`}>
        {/* legs */}
        <path d="M66 154 L72 250 L94 250 L100 172 L106 250 L128 250 L134 154 Z" fill={g.pants} />
        <rect x="70" y="246" width="26" height="8" rx="3" fill="#1b1b1b" />
        <rect x="104" y="246" width="26" height="8" rx="3" fill="#1b1b1b" />
        {/* neck + head */}
        <rect x="93" y="56" width="14" height="18" fill={skin} />
        <ellipse cx="100" cy="42" rx="17" ry="20" fill={skin} />
        <path d={i % 2 ? "M82 40 Q84 16 100 18 Q118 16 119 40 Q114 28 100 28 Q88 28 82 40Z" : "M82 42 Q80 14 100 18 Q122 14 118 60 L114 40 Q100 26 86 40 L84 64Z"} fill={hair} />
        {/* hands */}
        <circle cx={g.kind === "tee" || g.kind === "jersey" ? 46 : 44} cy={g.kind === "tee" || g.kind === "jersey" ? 112 : 154} r="6" fill={skin} />
        <circle cx={g.kind === "tee" || g.kind === "jersey" ? 154 : 156} cy={g.kind === "tee" || g.kind === "jersey" ? 112 : 154} r="6" fill={skin} />
        <Top g={g} />
      </g>
    </svg>
  );
}

/** A Apparel laid flat (the input "Apparel photo"). */
export function Flat({ g, className = "", style }: { g: Apparel; className?: string; style?: React.CSSProperties }) {
  return (
    <svg viewBox="0 0 200 200" className={className} style={style} role="img" aria-label={`Apparel photo: ${g.name}`}>
      <rect width="200" height="200" fill="var(--visual-ice-blue)" />
      <g transform="translate(0 -18)">
        <Top g={g} />
      </g>
    </svg>
  );
}
