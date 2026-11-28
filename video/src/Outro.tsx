import React from "react";
import { C, MONO } from "./theme";
import { Chip, Reveal } from "./ui";

export const Outro: React.FC = () => (
  <>
    <Reveal start={4} style={{ position: "absolute", left: 0, right: 0, top: 130, textAlign: "center" }}>
      <div
        style={{
          fontSize: 96,
          fontWeight: 800,
          background: `linear-gradient(90deg, ${C.violet}, ${C.cyan})`,
          WebkitBackgroundClip: "text",
          color: "transparent",
          display: "inline-block",
        }}
      >
        claude-rc-supervisor
      </div>
    </Reveal>
    <Reveal start={22} style={{ position: "absolute", left: 0, right: 0, top: 262, textAlign: "center" }}>
      <div style={{ fontSize: 38, color: C.text }}>Keep every Claude Remote Control server attached.</div>
    </Reveal>
    <Reveal start={44} style={{ position: "absolute", left: 0, right: 0, top: 350, textAlign: "center" }}>
      <div
        style={{
          display: "inline-block",
          padding: "18px 34px",
          borderRadius: 14,
          background: C.panel,
          border: `1.5px solid ${C.line}`,
          fontFamily: MONO,
          fontSize: 32,
        }}
      >
        <span style={{ color: C.green }}>$ </span>brew install mralexivy/tap/claude-rc-supervisor
      </div>
    </Reveal>
    <Reveal start={64} style={{ position: "absolute", left: 0, right: 0, top: 470, textAlign: "center" }}>
      <div style={{ display: "flex", gap: 16, justifyContent: "center" }}>
        <Chip color={C.cyan}>macOS</Chip>
        <Chip color={C.green}>MIT</Chip>
        <Chip color={C.muted}>unofficial · not affiliated with Anthropic</Chip>
      </div>
    </Reveal>
    <Reveal start={84} style={{ position: "absolute", left: 0, right: 0, bottom: 56, textAlign: "center" }}>
      <div style={{ fontSize: 28, color: C.muted, fontFamily: MONO }}>
        github.com/mralexivy/claude-rc-supervisor
      </div>
    </Reveal>
  </>
);
