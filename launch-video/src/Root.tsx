import React from "react";
import { Composition } from "remotion";
import { AxiaraLaunch } from "./AxiaraLaunch";
import { FPS, HEIGHT, TOTAL_FRAMES, WIDTH } from "./theme";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="AxiaraLaunch"
      component={AxiaraLaunch}
      durationInFrames={TOTAL_FRAMES}
      fps={FPS}
      width={WIDTH}
      height={HEIGHT}
      defaultProps={{ withAudio: true }}
    />
  );
};
