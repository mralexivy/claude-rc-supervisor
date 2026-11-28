import React from "react";
import { AbsoluteFill, Sequence } from "remotion";
import { C, UI } from "./theme";
import { Install } from "./Install";
import { Outro } from "./Outro";
import { Problem } from "./Problem";
import { Protect } from "./Protect";
import { Background } from "./ui";

export const Demo: React.FC = () => (
  <AbsoluteFill style={{ fontFamily: UI, color: C.text }}>
    <Background />
    <Sequence name="Problem" from={0} durationInFrames={150}>
      <Problem total={150} />
    </Sequence>
    <Sequence name="Install" from={150} durationInFrames={210}>
      <Install total={210} />
    </Sequence>
    <Sequence name="Protect" from={360} durationInFrames={330}>
      <Protect total={330} />
    </Sequence>
    <Sequence name="Outro" from={690} durationInFrames={150}>
      <Outro />
    </Sequence>
  </AbsoluteFill>
);
