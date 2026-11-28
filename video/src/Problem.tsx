import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { C } from "./theme";
import { Reveal, SceneFade } from "./ui";

const causes = [
  "You close the Terminal window",
  "Wi-Fi is out for 10 minutes",
  "The server crashes or updates",
  "It comes back on a new environment",
];

const Phone: React.FC = () => {
  const frame = useCurrentFrame();
  const pulse = interpolate(Math.sin(frame / 6), [-1, 1], [0.75, 1]);
  return (
    <div
      style={{
        width: 300,
        height: 520,
        borderRadius: 44,
        border: `3px solid ${C.line}`,
        background: C.panel,
        padding: "34px 22px",
        boxShadow: "0 24px 60px rgba(0,0,0,0.5)",
      }}
    >
      <div style={{ fontSize: 26, fontWeight: 700 }}>Reelstrip</div>
      <div style={{ fontSize: 20, color: C.muted, marginTop: 4 }}>MacBook</div>
      <div
        style={{
          marginTop: 28,
          padding: "16px 18px",
          borderRadius: 16,
          background: "rgba(248,113,113,0.14)",
          border: `1.5px solid ${C.red}`,
          color: C.red,
          fontSize: 25,
          fontWeight: 700,
          opacity: pulse,
        }}
      >
        Can’t reach MacBook
      </div>
      <div style={{ marginTop: 22, fontSize: 21, color: C.muted, lineHeight: 1.4 }}>
        Your message is waiting. Nothing answers.
      </div>
    </div>
  );
};

export const Problem: React.FC<{ total: number }> = ({ total }) => (
  <SceneFade total={total}>
    <div style={{ position: "absolute", left: 72, top: 96, width: 700 }}>
      <Reveal start={4}>
        <div style={{ fontSize: 68, fontWeight: 800, lineHeight: 1.08 }}>
          Remote Control drops.
          <br />
          <span style={{ color: C.red }}>Your phone loses your Mac.</span>
        </div>
      </Reveal>
      <div style={{ marginTop: 44, display: "grid", gap: 14 }}>
        {causes.map((c, i) => (
          <Reveal key={c} start={36 + i * 16}>
            <div style={{ fontSize: 32, color: C.text, display: "flex", gap: 16 }}>
              <span style={{ color: C.amber }}>●</span>
              {c}
            </div>
          </Reveal>
        ))}
      </div>
    </div>
    <Reveal start={20} style={{ position: "absolute", right: 96, top: 100 }}>
      <Phone />
    </Reveal>
  </SceneFade>
);
