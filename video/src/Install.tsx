import React from "react";
import { C } from "./theme";
import { Reveal, SceneFade, TerminalWindow, Typed } from "./ui";

const Step: React.FC<{
  n: number;
  start: number;
  cmd: string;
  out: string[];
}> = ({ n, start, cmd, out }) => (
  <div style={{ display: "flex", gap: 20, marginBottom: 14 }}>
    <Reveal start={start}>
      <span
        style={{
          display: "inline-flex",
          width: 38,
          height: 38,
          borderRadius: 19,
          background: C.cyan,
          color: C.bg0,
          fontWeight: 800,
          fontSize: 24,
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        {n}
      </span>
    </Reveal>
    <div>
      <div>
        <span style={{ color: C.green }}>$ </span>
        <Typed text={cmd} start={start} />
      </div>
      {out.map((line, i) => (
        <Reveal key={line} start={start + 40 + i * 6} duration={8}>
          <div style={{ color: C.muted, fontSize: 24 }}>{line}</div>
        </Reveal>
      ))}
    </div>
  </div>
);

export const Install: React.FC<{ total: number }> = ({ total }) => (
  <SceneFade total={total}>
    <div style={{ position: "absolute", left: 72, top: 56 }}>
      <Reveal start={0}>
        <div style={{ fontSize: 60, fontWeight: 800 }}>
          Install in <span style={{ color: C.cyan }}>three commands</span>
        </div>
      </Reveal>
    </div>
    <Reveal start={8} style={{ position: "absolute", left: 72, right: 72, top: 160 }}>
      <TerminalWindow title="zsh">
        <Step
          n={1}
          start={14}
          cmd="brew install mralexivy/tap/claude-rc-supervisor"
          out={["🍺 claude-rc-supervisor 0.2.0"]}
        />
        <Step
          n={2}
          start={84}
          cmd="claude-rc-supervisor install"
          out={["Supervisor installed and running.", "Added the shim to PATH (zsh + bash)."]}
        />
        <Step
          n={3}
          start={140}
          cmd={'claude rc --chrome --name "Reelstrip"'}
          out={["Your usual command. Nothing else changes."]}
        />
      </TerminalWindow>
    </Reveal>
  </SceneFade>
);
