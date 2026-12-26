import { useId, type PointerEvent } from "react";

// A decorative, non-encoded matrix. Three finder marks leave the center for the data pattern.
const modules = Array.from({ length: 21 * 21 }, (_, n) => {
  const x = n % 21,
    y = Math.floor(n / 21);
  if ((x < 8 && (y < 8 || y > 12)) || (x > 12 && y < 8)) return null;
  if ((n * 137 + x * y * 89 + (y % 3) * 101) % 241 > 123) return null;
  return <rect key={n} x={x * 8} y={y * 8} width="7.3" height="7.3" rx="1.3" />;
});

const traces = [
  "M-12 115H58L109 143H173",
  "M25 205H77L126 178H204",
  "M-10 239H63L137 199H160",
  "M24 256H71L106 237H170L232 203",
  "M59 285H116L171 255H229",
  "M112 72L161 99V131",
];

function tilt(event: PointerEvent<HTMLDivElement>) {
  if (event.pointerType !== "mouse") return;
  const node = event.currentTarget;
  const box = node.getBoundingClientRect();
  node.style.setProperty("--turn", ((event.clientX - box.left) / box.width - 0.5) * 16 + "deg");
  node.style.setProperty("--tip", (0.5 - (event.clientY - box.top) / box.height) * 12 + "deg");
}

export function ScannerArt() {
  const id = useId().replaceAll(":", "");
  const ref = (name: string) => "#" + id + name;
  const fill = (name: string) => "url(" + ref(name) + ")";
  return (
    <div
      aria-hidden
      className="scanner-art"
      onPointerMove={tilt}
      onPointerLeave={(event) => {
        event.currentTarget.style.removeProperty("--turn");
        event.currentTarget.style.removeProperty("--tip");
      }}
    >
      <svg viewBox="0 0 550 350" fill="none" className="w-full overflow-visible">
        <defs>
          <linearGradient id={id + "face"} x1="0" y1="1" x2=".95" y2="0">
            <stop stopColor="#05679e" />
            <stop offset=".25" stopColor="#093c70" />
            <stop offset=".54" stopColor="#0c2550" />
            <stop offset=".86" stopColor="#134f8b" />
            <stop offset="1" stopColor="#30c7f0" />
          </linearGradient>
          <linearGradient id={id + "edge"}>
            <stop stopColor="#32bdff" />
            <stop offset=".03" stopColor="#1667d6" />
            <stop offset=".15" stopColor="#093783" />
            <stop offset=".4" stopColor="#227ee5" />
            <stop offset=".48" stopColor="#3ad3ff" />
            <stop offset=".5" stopColor="#bbfaff" />
            <stop offset=".53" stopColor="#128bed" />
            <stop offset=".7" stopColor="#0e3d9d" />
            <stop offset=".92" stopColor="#122456" />
            <stop offset="1" stopColor="#39c7ff" />
          </linearGradient>
          <linearGradient id={id + "glass"} x1=".06" y1="0" x2=".65" y2="1">
            <stop stopColor="#096cc9" stopOpacity=".4" />
            <stop offset=".62" stopColor="#0664d8" stopOpacity=".08" />
            <stop offset="1" stopColor="#0678ff" stopOpacity=".4" />
          </linearGradient>
          <linearGradient id={id + "ink"} gradientTransform="rotate(38 .5 .5)">
            <stop stopColor="#50cdff" />
            <stop offset=".43" stopColor="#f4ffff" />
            <stop offset="1" stopColor="#61dcff" />
          </linearGradient>
          <linearGradient id={id + "beam"}>
            <stop stopColor="#2292fe" stopOpacity="0" />
            <stop offset=".25" stopColor="#40efff" />
            <stop offset=".45" stopColor="white" />
            <stop offset=".75" stopColor="#40efff" />
            <stop offset="1" stopColor="#2292fe" stopOpacity="0" />
          </linearGradient>
          <radialGradient id={id + "glow"}>
            <stop stopColor="#087fff" stopOpacity=".74" />
            <stop offset="1" stopColor="#0068ff" stopOpacity="0" />
          </radialGradient>
          <filter id={id + "blur"} x="-55%" y="-200%" width="210%" height="500%">
            <feGaussianBlur stdDeviation="5" />
          </filter>
          <pattern id={id + "grid"} width="56" height="30" patternUnits="userSpaceOnUse">
            <path d="m0 0 56 30m-56 0L56 0" stroke="#4198fa" strokeOpacity=".25" strokeWidth=".7" />
          </pattern>
          <radialGradient id={id + "fade"}>
            <stop offset=".35" stopColor="white" />
            <stop offset="1" stopColor="black" />
          </radialGradient>
          <mask id={id + "soft"}>
            <ellipse cx="275" cy="198" rx="320" ry="159" fill={fill("fade")} />
          </mask>
          <rect
            id={id + "tile"}
            width="204"
            height="204"
            rx="16"
            transform="matrix(.87 .48 -.87 .48 275 12)"
          />
          <g id={id + "code"}>
            {modules}
            {[
              [0, 0],
              [112, 0],
              [0, 112],
            ].map(([x, y], i) => (
              <g key={i} transform={`translate(${x} ${y})`}>
                <path
                  fillRule="evenodd"
                  d="M6 0h44q6 0 6 6v44q0 6-6 6H6q-6 0-6-6V6q0-6 6-6M11 9q-2 0-2 2v34q0 2 2 2h34q2 0 2-2V11q0-2-2-2Z"
                />
                <rect x="17" y="17" width="22" height="22" rx="3" />
              </g>
            ))}
          </g>
        </defs>
        <ellipse cx="275" cy="189" rx="310" ry="153" fill={fill("glow")} opacity=".42" />
        <g mask={fill("soft")}>
          <rect x="-60" y="28" width="670" height="330" fill={fill("grid")} />
          {[false, true].map((right) => (
            <g key={String(right)} transform={right ? "translate(550 0) scale(-1 1)" : undefined}>
              {traces.map((d, i) => (
                <path key={i} d={d} stroke="#2292f9" strokeOpacity=".76" strokeWidth="1.2" />
              ))}
              <path d={traces[2]} className="trace" stroke="#6dedff" strokeWidth="2" />
              {[
                [58, 115],
                [77, 205],
                [106, 237],
                [171, 255],
                [112, 72],
              ].map(([x, y], i) => (
                <circle key={i} cx={x} cy={y} r="3" fill="#72efff" stroke="#0b86fa" />
              ))}
            </g>
          ))}
        </g>
        <g className="projection">
          {[100, 94, 88, 82].map((y, i) => (
            <use
              key={y}
              href={ref("tile")}
              y={y}
              fill={fill("glass")}
              stroke="#278eff"
              strokeOpacity={i === 3 ? 0.95 : 0.4}
            />
          ))}
          <use href={ref("tile")} y="84" stroke="#1687ff" strokeWidth="6" filter={fill("blur")} />
          <use href={ref("tile")} y="80" stroke={fill("edge")} strokeWidth="2" />
          <use href={ref("tile")} y="48" stroke="#219fff" fill={fill("glass")} strokeWidth="1.4" />
          <use
            href={ref("tile")}
            y="43"
            stroke="#69caff"
            strokeOpacity=".64"
            fill={fill("glass")}
          />
          <path
            d="M105 117v76m340-76v76M275 207v68M143 152v66m264-66v66"
            stroke="#37cfff"
            strokeDasharray="3 4"
            opacity=".65"
          />
          <ellipse cx="275" cy="181" rx="213" ry="100" fill={fill("glow")} />
          <g className="floating">
            <use href={ref("tile")} y="12" stroke="#12e1ff" strokeWidth="6" filter={fill("blur")} />
            {Array.from({ length: 12 }, (_, i) => (
              <use
                key={i}
                href={ref("tile")}
                y={12 - i}
                fill={fill("edge")}
                stroke={i === 0 ? "#79faff" : "none"}
              />
            ))}
            <use href={ref("tile")} fill={fill("face")} stroke="#87f3ff" strokeWidth="2" />
            <g transform="matrix(.87 .48 -.87 .48 275 12)">
              <rect
                x="6"
                y="6"
                width="192"
                height="192"
                rx="12"
                stroke="#7adfff"
                strokeOpacity=".55"
              />
              <use href={ref("code")} x="18" y="20.6" fill="#0686df" />
              <use href={ref("code")} x="18" y="18" fill={fill("ink")} />
              <path
                d="M-9 17V0q0-9 9-9h17m170 0h17q9 0 9 9v17M-9 187v17q0 9 9 9h17m170 0h17q9 0 9-9v-17"
                stroke="#69e7ff"
                strokeWidth="3.5"
                strokeLinecap="round"
              />
            </g>
            <g className="laser">
              <rect
                x="40"
                y="99"
                width="470"
                height="16"
                fill={fill("beam")}
                filter={fill("blur")}
                opacity=".85"
              />
              <rect x="30" y="106" width="490" height="2.4" fill={fill("beam")} />
            </g>
          </g>
        </g>
        {Array.from({ length: 34 }, (_, i) => (
          <rect
            key={i}
            x={i % 2 ? 50 + ((i * 59) % 117) : 380 + ((i * 79) % 137)}
            y={28 + ((i * 107) % 225)}
            width={(i % 4) + 1}
            height={(i % 4) + 1}
            rx=".8"
            fill={i % 3 ? "#428bff" : "#72ecff"}
            className="spark"
            style={{ animationDelay: -i * 0.4 + "s" }}
          />
        ))}
      </svg>
    </div>
  );
}
