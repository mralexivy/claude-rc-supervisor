import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame } from "remotion";
import { C, MONO, UI } from "./theme";

export const Background: React.FC = () => (
  <AbsoluteFill
    style={{
      background: `linear-gradient(135deg, ${C.bg0} 0%, ${C.bg1} 100%)`,
      fontFamily: UI,
      color: C.text,
    }}
  >
    <AbsoluteFill
      style={{
        background:
          "radial-gradient(900px 500px at 85% 0%, rgba(139,92,246,0.22), transparent 70%)",
      }}
    />
  </AbsoluteFill>
);

// Fades and lifts its children in, `start` frames after the scene begins.
export const Reveal: React.FC<{
  start: number;
  duration?: number;
  children: React.ReactNode;
  style?: React.CSSProperties;
}> = ({ start, duration = 14, children, style }) => {
  const frame = useCurrentFrame();
  return (
    <div
      style={{
        ...style,
        opacity: interpolate(frame, [start, start + duration], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        }),
        translate: interpolate(frame, [start, start + duration], ["0px 18px", "0px 0px"], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: Easing.bezier(0.16, 1, 0.3, 1),
        }),
      }}
    >
      {children}
    </div>
  );
};

// Fades the whole scene out over its last frames.
export const SceneFade: React.FC<{ total: number; children: React.ReactNode }> = ({
  total,
  children,
}) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [total - 10, total], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return <AbsoluteFill style={{ opacity }}>{children}</AbsoluteFill>;
};

export const Typed: React.FC<{ text: string; start: number; cps?: number }> = ({
  text,
  start,
  cps = 38,
}) => {
  const frame = useCurrentFrame();
  const n = Math.max(0, Math.floor(((frame - start) / 30) * cps));
  const shown = text.slice(0, n);
  const typing = frame >= start && n < text.length;
  return (
    <span>
      {shown}
      {typing ? <span style={{ color: C.cyan }}>▌</span> : null}
    </span>
  );
};

export const Chip: React.FC<{ color: string; children: React.ReactNode }> = ({
  color,
  children,
}) => (
  <span
    style={{
      display: "inline-block",
      padding: "6px 16px",
      borderRadius: 999,
      border: `1.5px solid ${color}`,
      color,
      fontSize: 24,
      fontWeight: 600,
      whiteSpace: "nowrap",
    }}
  >
    {children}
  </span>
);

export const TerminalWindow: React.FC<{
  title: string;
  children: React.ReactNode;
  style?: React.CSSProperties;
}> = ({ title, children, style }) => (
  <div
    style={{
      background: C.panel,
      border: `1.5px solid ${C.line}`,
      borderRadius: 16,
      overflow: "hidden",
      boxShadow: "0 24px 60px rgba(0,0,0,0.45)",
      ...style,
    }}
  >
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 10,
        padding: "14px 20px",
        borderBottom: `1.5px solid ${C.line}`,
      }}
    >
      {["#ff5f57", "#febc2e", "#28c840"].map((c) => (
        <span key={c} style={{ width: 14, height: 14, borderRadius: 7, background: c }} />
      ))}
      <span style={{ marginLeft: 12, color: C.muted, fontSize: 20, fontFamily: MONO }}>
        {title}
      </span>
    </div>
    <div style={{ padding: "22px 28px", fontFamily: MONO, fontSize: 28, lineHeight: 1.55 }}>
      {children}
    </div>
  </div>
);
